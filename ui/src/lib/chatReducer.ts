// turns the events of `harness chat --events` (docs/UI_EVENTS.md, section 7) into chat blocks. pure logic like events.ts, the host decides
// how turns, marks and counters are stored, so the workspace, the browser mock and the node tests drive the same reducer.
// the host is the ChatHost of events.ts plus optional hooks for what is not a block: the palette, the context report, the plaque.

import type { ChatHost, StreamEvent } from "./events";
import type {
  AgentBlock, Block, FileBlock, JobBlock, McpBlock, MemoryChipBlock, NoticeBlock, ScriptBlock, SnippetBlock, TextBlock, ToolCallBlock,
  TurnMeta,
} from "./chat";
import type { ContextReportData, FilePreview, MentionItem, RunMode, SlashItem } from "./uiTypes";

export interface ChatStarted {
  chat: string;
  mode: RunMode;
  tools: "native" | "text";
  provider: string;
  model: string;
  window: number;
  history: boolean;
  mcp: number;
  skills: number;
  // code mode is on in the core (older cores do not say: false)
  codeMode: boolean;
}

export interface CompactChoiceRequest {
  provider: string;
  current: string;
  models: string[];
}

export interface ChatReducerHost extends ChatHost {
  started?(info: ChatStarted): void;
  slash?(items: SlashItem[]): void;
  files?(query: string, items: MentionItem[]): void;
  context?(report: ContextReportData): void;
  compactChoice?(request: CompactChoiceRequest): void;
  mode?(mode: RunMode): void;
  // the core switched code mode, on false with a reason it refused to switch it on
  codeMode?(on: boolean, reason: string): void;
  // the core started the turn of a message: its user turn id, null when no sent message waits for it
  turnStarted?(userId: string | null): void;
  // a file of an @ mention joined the message whose turn runs now (null when no sent message is known)
  attached?(userId: string | null, path: string): void;
}

export interface ChatReducer {
  apply(event: StreamEvent): void;
  // the core could not start or died: shown as an error note in the open turn
  fail(message: string): void;
  // the person answering (or skipping) a question form: it folds into its summary
  answered(id: string, answers: Record<string, string> | null): void;
  // a message the ui is about to send: true when it waits behind a running turn or the messages before it
  sent(userId: string): boolean;
}

const asString = (value: unknown, fallback = ""): string => (typeof value === "string" ? value : fallback);
const asNumber = (value: unknown, fallback = 0): number => (typeof value === "number" && Number.isFinite(value) ? value : fallback);
const asArray = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const asRecord = (value: unknown): Record<string, unknown> => (typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {});

export const JOB_LINES = 200;
// marks the pending run_script call in the calls map, it has no row of its own
const SCRIPT_CALL = Symbol("run_script");
const READING = new Set(["read_file", "grep", "glob", "list_dir", "git_status", "git_diff", "git_log", "read_output", "chat_search", "chat_open", "recall", "skill_load", "web_search", "web_fetch", "todo_read"]);

// a push that returns the reactive proxy, so later mutations of the block render (same trick as events.ts)
function put<T extends Block>(list: Block[], block: T): T {
  list.push(block);
  return list[list.length - 1] as T;
}

// the core shortens the arguments to 200 characters, so the json may be cut: the names are taken from it either way
export function mcpTarget(args: string): { server: string; tool: string } | null {
  try {
    const parsed = asRecord(JSON.parse(args));
    const server = asString(parsed["server"]);
    const tool = asString(parsed["tool"]);
    if (server && tool) return { server, tool };
  } catch {
    // fall through to the pattern
  }
  const server = /"server"\s*:\s*"([^"]+)"/.exec(args)?.[1];
  const tool = /"tool"\s*:\s*"([^"]+)"/.exec(args)?.[1];
  return server && tool ? { server, tool } : null;
}

// only the image types the core previews are accepted as a data url, anything else in that field is dropped
const IMAGE_URL = /^data:image\/(png|jpeg|gif|webp);base64,[A-Za-z0-9+/=]+$/;
export function filePreview(raw: unknown): FilePreview | null {
  const p = asRecord(raw);
  if (p["kind"] === "image") {
    const url = asString(p["url"]);
    return IMAGE_URL.test(url) ? { kind: "image", url } : null;
  }
  if (p["kind"] === "text") return { kind: "text", lines: asArray(p["lines"]).map((l) => asString(l)), truncated: p["truncated"] === true };
  return null;
}

export function createChatReducer(host: ChatReducerHost): ChatReducer {
  let seq = 0;
  const nextId = (prefix: string) => `${prefix}c${++seq}`;
  const calls = new Map<string, ToolCallBlock | McpBlock | typeof SCRIPT_CALL>();
  const jobs = new Map<string, JobBlock>();
  // the unfinished last line of each job: output chunks may end in the middle of a line
  const partial = new Map<string, string>();
  let todo: Extract<Block, { kind: "todo" }> | null = null;
  // sub-agents of the open turn by agent_id: their own text and tool calls nest inside the block
  const agents = new Map<string, AgentBlock>();
  // scripts of the open turn by script_id: their tool calls nest inside the block
  const scripts = new Map<string, ScriptBlock>();
  // the script block that the parent's run_script call belongs to, and whether its block has appeared yet
  let lastScript: ScriptBlock | null = null;
  let scriptPending = false;
  // messages sent to the core that have not started yet, in order, and whether the core is inside a turn
  const pending: string[] = [];
  let turnOpen = false;
  let userId: string | null = null;

  function open(): Block[] {
    if (!host.live()) host.agent();
    return host.list();
  }

  // where an event goes: into its sub-agent's or script's block when it carries an agent_id or script_id, else into the turn
  function target(event: StreamEvent): Block[] {
    const agent = agents.get(asString(event["agent_id"]));
    if (agent) return agent.blocks;
    const script = scripts.get(asString(event["script_id"]));
    return script ? script.blocks : open();
  }

  const note = (level: NoticeBlock["level"], text: string) => void put<NoticeBlock>(open(), { id: nextId("n"), kind: "notice", level, text });

  function memoryChip(kind: "used" | "saved", entries: unknown[]) {
    const rows = entries.map((raw) => {
      const e = asRecord(raw);
      return {
        id: asString(e["id"]), scope: e["scope"] === "global" ? ("global" as const) : ("project" as const),
        source: e["source"] === "user_said" ? ("user_said" as const) : ("inferred" as const),
        text: asString(e["text"]), quote: asString(e["quote"]),
      };
    });
    if (rows.length) {
      const id = nextId("mem");
      put<MemoryChipBlock>(open(), { id, kind: "memory", data: { id, kind, entries: rows } });
    }
  }

  function jobText(job: string, text: string) {
    const block = jobs.get(job);
    if (!block) return;
    const joined = (partial.get(job) ?? "") + text;
    const pieces = joined.split("\n");
    partial.set(job, pieces.pop() ?? "");
    block.lines.push(...pieces);
    if (block.lines.length > JOB_LINES) block.lines.splice(0, block.lines.length - JOB_LINES);
  }

  function apply(event: StreamEvent) {
    switch (event.type) {
      case "chat_started":
        host.started?.({
          chat: asString(event["chat"]), mode: event["mode"] === "direct" ? "direct" : "strict", tools: event["tools"] === "text" ? "text" : "native",
          provider: asString(event["provider"]), model: asString(event["model"]), window: asNumber(event["window"]), history: event["history"] === true,
          mcp: asNumber(event["mcp"]), skills: asNumber(event["skills"]), codeMode: event["code_mode"] === true,
        });
        return;
      case "code_mode_changed":
        host.codeMode?.(event["on"] === true, asString(event["reason"]));
        return;
      case "slash":
        host.slash?.(asArray(event["items"]).map((raw): SlashItem => {
          const i = asRecord(raw);
          const kind = i["kind"] === "skill" || i["kind"] === "command" ? i["kind"] : "builtin";
          return { kind, name: asString(i["name"]), description: asString(i["description"]), tokens: typeof i["tokens"] === "number" ? i["tokens"] : undefined, disabled: i["disabled"] === true };
        }));
        return;
      case "files":
        host.files?.(asString(event["query"]), asArray(event["items"]).map((raw): MentionItem => {
          const i = asRecord(raw);
          return { path: asString(i["path"]), kind: i["kind"] === "dir" ? "dir" : "file", bytes: asNumber(i["bytes"]) };
        }));
        return;
      case "context":
        host.context?.(event["report"] as ContextReportData);
        return;
      case "compact_choice_requested":
        host.compactChoice?.({ provider: asString(event["provider"]), current: asString(event["current"]), models: asArray(event["models"]).map((m) => asString(m)) });
        host.mark("waiting");
        return;
      case "mode_changed":
        host.mode?.(event["mode"] === "direct" ? "direct" : "strict");
        return;
      case "turn_started":
        // the core runs the queued messages in the order they came in
        turnOpen = true;
        userId = pending.shift() ?? null;
        host.turnStarted?.(userId);
        if (!host.live()) host.agent();
        todo = null;
        agents.clear();
        scripts.clear();
        lastScript = null;
        scriptPending = false;
        host.mark("thinking");
        return;
      case "text_delta": {
        const text = asString(event["text"]);
        if (text) put<TextBlock>(target(event), { id: nextId("t"), kind: "text", text, streaming: false });
        host.mark("thinking");
        return;
      }
      case "memory_used":
        memoryChip("used", asArray(event["entries"]));
        return;
      case "memory_saved":
        memoryChip("saved", [event]);
        return;
      case "attached":
        host.attached?.(userId, asString(event["path"]));
        return;
      case "skill_loaded":
        put(open(), { id: nextId("sk"), kind: "skill", name: asString(event["name"]) });
        return;
      case "tool_call_started": {
        const args = asString(event["args"]);
        const tool = asString(event["tool"]);
        // the parent's own agent_run call is shown by its agent block, a second row would repeat it
        if (tool === "agent_run" && !agents.has(asString(event["agent_id"]))) {
          host.mark("running");
          return;
        }
        // the same for run_script: its block (script_started) shows the code, the calls and the result
        if (tool === "run_script") {
          scriptPending = true;
          lastScript = null;
          calls.set(asString(event["call_id"]), SCRIPT_CALL);
          host.mark("running");
          return;
        }
        const mcp = tool === "mcp_call" ? mcpTarget(args) : null;
        const list = target(event);
        const block = mcp
          ? put<McpBlock>(list, { id: nextId("m"), kind: "mcp", server: mcp.server, tool: mcp.tool, args, status: "calling", seconds: 0, result: [] })
          : put<ToolCallBlock>(list, { id: nextId("tc"), kind: "toolcall", tool, args, status: "running", seconds: 0, result: [] });
        calls.set(asString(event["call_id"]), block);
        host.mark(mcp ? "calling" : READING.has(tool) ? "reading" : "running");
        return;
      }
      case "tool_call_finished": {
        const id = asString(event["call_id"]);
        const block = calls.get(id);
        if (!block) return;
        calls.delete(id);
        const result = asArray(event["result"]).map((l) => asString(l));
        if (block === SCRIPT_CALL) {
          // the call that started a script: its output is the result line of the script block; no block means
          // the script never started (a refusal), then the error is a note
          if (lastScript) lastScript.result = result;
          else if (scriptPending && event["ok"] === false) note("error", asString(event["error"], "скрипт не запустился"));
          scriptPending = false;
          host.mark("thinking");
          return;
        }
        const seconds = asNumber(event["duration_ms"]) / 1000;
        const failed = event["ok"] === false;
        block.seconds = seconds;
        if (block.kind === "mcp") {
          block.status = failed ? "error" : event["fallback"] === true ? "fallback" : "ok";
          block.result = failed ? [asString(event["error"], "ошибка вызова"), ...result] : result;
        } else {
          block.status = failed ? "error" : "ok";
          block.result = result;
          if (failed) block.error = asString(event["error"], "ошибка вызова");
        }
        host.mark("thinking");
        return;
      }
      case "agent_started": {
        const agentId = asString(event["agent_id"]);
        agents.set(agentId, put<AgentBlock>(open(), {
          id: nextId("ag"), kind: "agent", agentId, description: asString(event["description"], "Субагент"),
          agentKind: event["kind"] === "explore" ? "explore" : "general", model: asString(event["model"]), status: "running",
          startedAt: host.now(), seconds: 0, toolCalls: 0, tokens: 0, summary: "", error: "", blocks: [],
        }));
        host.mark("running");
        return;
      }
      case "agent_finished": {
        const agentId = asString(event["agent_id"]);
        const block = agents.get(agentId);
        if (!block) return;
        agents.delete(agentId);
        block.status = event["ok"] === false ? "error" : "done";
        block.seconds = asNumber(event["seconds"]);
        block.toolCalls = asNumber(event["tool_calls"]);
        block.tokens = asNumber(event["tokens"]);
        block.summary = asString(event["summary"]);
        block.error = asString(event["error"]);
        host.mark("thinking");
        return;
      }
      case "script_started": {
        const scriptId = asString(event["script_id"]);
        scriptPending = false;
        lastScript = put<ScriptBlock>(open(), {
          id: nextId("sc"), kind: "script", scriptId, code: asString(event["code"]), status: "running", startedAt: host.now(),
          seconds: 0, toolCalls: 0, result: [], summary: "", error: "", blocks: [],
        });
        scripts.set(scriptId, lastScript);
        host.mark("running");
        return;
      }
      case "script_finished": {
        const block = scripts.get(asString(event["script_id"]));
        if (!block) return;
        scripts.delete(asString(event["script_id"]));
        block.status = event["ok"] === false ? "error" : "done";
        block.seconds = asNumber(event["seconds"]);
        block.toolCalls = asNumber(event["tool_calls"]);
        block.summary = asString(event["summary"]);
        block.error = asString(event["error"]);
        host.mark("thinking");
        return;
      }
      case "snippet": {
        const id = nextId("sn");
        const kinds = ["terminal", "file:new", "file:excerpt", "diff", "output"] as const;
        const kind = kinds.find((k) => k === event["kind"]) ?? "output";
        const lines = asArray(event["lines"]).map((l) => asString(l));
        const numbers = asArray(event["numbers"]).map((n) => asNumber(n));
        put<SnippetBlock>(open(), {
          id, kind: "snippet",
          data: {
            id, kind, title: asString(event["title"]) || asString(event["source"]), source: asString(event["source"]),
            numbers: numbers.length === lines.length ? numbers : lines.map((_, i) => i + 1), lines, truncated: event["truncated"] === true,
          },
        });
        return;
      }
      case "file_shared": {
        const path = asString(event["path"]);
        if (!path) return;
        const id = nextId("fl");
        put<FileBlock>(open(), {
          id, kind: "file",
          data: {
            id, path, name: asString(event["name"]) || path.split("/").pop() || path, bytes: asNumber(event["bytes"]), mime: asString(event["mime"], "application/octet-stream"),
            sha256: asString(event["sha256"]), note: asString(event["note"]), preview: filePreview(event["preview"]),
          },
        });
        return;
      }
      case "todo": {
        const items = asArray(event["items"]).map((raw) => {
          const i = asRecord(raw);
          const status = i["status"] === "completed" || i["status"] === "in_progress" ? i["status"] : "pending";
          return { content: asString(i["content"]), status } as { content: string; status: "pending" | "in_progress" | "completed" };
        });
        if (todo) todo.items = items;
        else todo = put(open(), { id: nextId("td"), kind: "todo", items });
        return;
      }
      case "ask_requested": {
        const questions = asArray(event["questions"]).map((raw) => {
          const q = asRecord(raw);
          return {
            id: asString(q["id"]), prompt: asString(q["prompt"]), allow_other: q["allow_other"] !== false,
            options: asArray(q["options"]).map((o) => {
              const opt = asRecord(o);
              return { value: asString(opt["value"]), label: asString(opt["label"]), description: asString(opt["description"]) || undefined };
            }),
          };
        });
        put(open(), { id: asString(event["id"]), kind: "ask", questions });
        host.mark("waiting");
        return;
      }
      case "checkpoint_saved":
        put(open(), { id: nextId("cp"), kind: "checkpoint", checkpoint: asString(event["checkpoint"]), files: asNumber(event["files"]), state: "saved" });
        return;
      case "checkpoint_restored":
        put(open(), { id: nextId("cp"), kind: "checkpoint", checkpoint: asString(event["checkpoint"]), files: asNumber(event["files"]), state: "restored" });
        return;
      case "compaction":
        put(open(), {
          id: nextId("co"), kind: "compaction", auto: event["auto"] === true, state: "done",
          before: asNumber(event["before"]), after: asNumber(event["after"]), model: asString(event["model"]),
        });
        return;
      case "compaction_failed":
        put(open(), { id: nextId("co"), kind: "compaction", auto: true, state: "failed", before: 0, after: 0, model: "", error: asString(event["error"]) });
        return;
      case "job_started": {
        const job = asString(event["job"]);
        jobs.set(job, put<JobBlock>(open(), { id: nextId("j"), kind: "job", job, cmd: asString(event["cmd"]), state: "running", seconds: 0, lines: [] }));
        partial.set(job, "");
        return;
      }
      case "job_output":
        jobText(asString(event["job"]), asString(event["text"]));
        return;
      case "job_finished": {
        const job = asString(event["job"]);
        const block = jobs.get(job);
        if (!block) return;
        const rest = partial.get(job);
        if (rest) block.lines.push(rest);
        block.state = event["killed"] === true ? "killed" : "exit";
        block.code = asNumber(event["code"]);
        block.seconds = asNumber(event["seconds"]);
        jobs.delete(job);
        partial.delete(job);
        return;
      }
      case "notice": {
        const level = event["level"] === "error" || event["level"] === "warn" ? event["level"] : "info";
        note(level, asString(event["message"]));
        return;
      }
      case "history_failed":
        note("warn", `Чат не сохраняется: ${asString(event["error"])}`);
        return;
      case "usage": {
        const used = event["kind"] !== "compaction" && event["kind"] !== "agent" && typeof event["used"] === "number" && event["used"] > 0 ? event["used"] : undefined;
        host.usage(
          asNumber(event["input"]),
          asNumber(event["output"]),
          used,
          typeof event["weighted"] === "number" ? event["weighted"] : undefined,
          typeof event["multiplier"] === "number" ? event["multiplier"] : undefined,
        );
        return;
      }
      case "turn_finished": {
        const status = asString(event["status"], "ok");
        if (status === "error" && asString(event["error"])) note("error", asString(event["error"]));
        if (status === "stopped") note("info", "Остановлено");
        const finishMeta: Partial<TurnMeta> = {
          seconds: asNumber(event["seconds"]),
          tokensIn: asNumber(event["tokens_in"]),
          tokensOut: asNumber(event["tokens_out"]),
          model: asString(event["model"]),
        };
        if (typeof event["tokens_weighted"] === "number" && Number.isFinite(event["tokens_weighted"])) {
          finishMeta.tokensWeighted = event["tokens_weighted"];
        }
        host.finish(finishMeta);
        host.mark(status === "error" ? "error" : "idle");
        // a script cut off by a stop or a crash must not keep spinning
        for (const block of scripts.values()) {
          block.status = "error";
          block.error = block.error || "прервано";
        }
        calls.clear();
        agents.clear();
        scripts.clear();
        return;
      }
      default:
        // unknown types are newer than this ui, ignoring them keeps old builds working
        return;
    }
  }

  return {
    apply(event) {
      if (event.type === "turn_finished") turnOpen = false;
      if (event.type === "turn_finished" && !host.live()) return;
      apply(event);
    },
    sent(id) {
      const waits = turnOpen || pending.length > 0;
      pending.push(id);
      return waits;
    },
    fail(message) {
      // the process is gone, nothing that waited in its queue will start
      pending.length = 0;
      turnOpen = false;
      note("error", `Ядро не смогло выполнить запуск: ${message}`);
      host.mark("error");
      host.finish();
    },
    answered(id, answers) {
      const block = host.list().find((b) => b.kind === "ask" && b.id === id);
      if (block && block.kind === "ask") block.answered = answers ? { answers } : { skipped: true };
    },
  };
}
