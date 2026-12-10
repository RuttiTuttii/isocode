// the free-chat reducer and its browser mock: `npm run test:events` (node strips the types)
import assert from "node:assert/strict";
import { test } from "node:test";
import type { Block, TurnMeta } from "../src/lib/chat.ts";
import { args } from "../src/lib/coreWire.ts";
import { chatArgs } from "../src/lib/chatProtocol.ts";
import { JOB_LINES, createChatReducer, mcpTarget, type ChatReducerHost, type ChatStarted, type CompactChoiceRequest } from "../src/lib/chatReducer.ts";
import type { StreamEvent } from "../src/lib/events.ts";
import type { MarkState } from "../src/lib/marks.ts";
import { toolIcon } from "../src/components/kit/icons.ts";
import { escapeStopsTurn } from "../src/lib/escape.ts";
import { answerMarkdown, lastUserText } from "../src/lib/turnActions.ts";
import { setPace, startChatMock } from "../src/mocks/chat-stub.ts";
import type { ContextReportData, MentionItem, SlashItem } from "../src/lib/uiTypes.ts";

setPace(0);

function setup() {
  const turns: { blocks: Block[]; live: boolean; meta?: Partial<TurnMeta> }[] = [];
  const marks: MarkState[] = [];
  const usage: number[][] = [];
  const started: (string | null)[] = [];
  const attachments: [string | null, string][] = [];
  const seen: { started?: ChatStarted; slash?: SlashItem[]; files?: [string, MentionItem[]]; context?: ContextReportData; choice?: CompactChoiceRequest; mode?: string; codeMode?: [boolean, string] } = {};
  const host: ChatReducerHost = {
    live: () => turns.at(-1)?.live === true,
    agent: () => void turns.push({ blocks: [], live: true }),
    list: () => turns.at(-1)!.blocks,
    mark: (state) => void marks.push(state),
    usage: (i, o, used) => void usage.push([i, o, used ?? -1]),
    finish: (meta) => {
      const turn = turns.at(-1)!;
      turn.live = false;
      turn.meta = meta;
    },
    now: () => 0,
    started: (info) => (seen.started = info),
    slash: (items) => (seen.slash = items),
    files: (query, items) => (seen.files = [query, items]),
    context: (report) => (seen.context = report),
    compactChoice: (request) => (seen.choice = request),
    mode: (mode) => (seen.mode = mode),
    codeMode: (on, reason) => (seen.codeMode = [on, reason]),
    turnStarted: (id) => void started.push(id),
    attached: (id, path) => void attachments.push([id, path]),
  };
  let n = 0;
  const event = (type: string, fields: Record<string, unknown> = {}): StreamEvent => ({ v: 1, seq: ++n, ts: null, type, ...fields });
  const reducer = createChatReducer(host);
  return { turns, marks, usage, seen, started, attachments, reducer, event, blocks: () => turns.at(-1)!.blocks };
}

const kinds = (blocks: Block[]) => blocks.map((b) => b.kind);

test("a plain turn: text, usage, the footer and the mark", () => {
  const { reducer, event, turns, marks, usage } = setup();
  reducer.apply(event("turn_started", { text: "hi" }));
  reducer.apply(event("text_delta", { text: "hello", final: true }));
  reducer.apply(event("usage", { input: 1200, output: 30, model: "m", kind: "chat", window: 128000, used: 1180 }));
  reducer.apply(event("turn_finished", { status: "ok", error: "", seconds: 1.5, tokens_in: 1200, tokens_out: 30, model: "m" }));
  assert.deepEqual(kinds(turns[0].blocks), ["text"]);
  assert.equal((turns[0].blocks[0] as { text: string }).text, "hello");
  assert.deepEqual(usage, [[1200, 30, 1180]]);
  assert.deepEqual(turns[0].meta, { seconds: 1.5, tokensIn: 1200, tokensOut: 30, model: "m" });
  assert.equal(marks.at(-1), "idle");
  assert.equal(turns[0].live, false);
});

test("compaction usage does not move the context ring", () => {
  const { reducer, event, usage } = setup();
  reducer.apply(event("turn_started"));
  reducer.apply(event("usage", { input: 900, output: 80, kind: "compaction", used: 777 }));
  assert.deepEqual(usage, [[900, 80, -1]]);
});

test("a tool call becomes a row, and mcp_call becomes the mcp block with the real names", () => {
  const { reducer, event, blocks, marks } = setup();
  reducer.apply(event("turn_started"));
  reducer.apply(event("tool_call_started", { call_id: "a", server: "builtin", tool: "read_file", args: '{"path": "a.py"}' }));
  reducer.apply(event("tool_call_finished", { call_id: "a", ok: true, fallback: false, error: "", result: ["a.py (3 lines)"], duration_ms: 420 }));
  reducer.apply(event("tool_call_started", { call_id: "b", server: "builtin", tool: "mcp_call", args: '{"server": "rea", "tool": "list_procedures", "args": {"query": "main"}}' }));
  reducer.apply(event("tool_call_finished", { call_id: "b", ok: false, fallback: false, error: "mcp rea.list_procedures failed: down", result: [], duration_ms: 90 }));
  assert.deepEqual(kinds(blocks()), ["toolcall", "mcp"]);
  const row = blocks()[0] as Extract<Block, { kind: "toolcall" }>;
  assert.deepEqual([row.tool, row.status, row.seconds, row.result], ["read_file", "ok", 0.42, ["a.py (3 lines)"]]);
  const mcp = blocks()[1] as Extract<Block, { kind: "mcp" }>;
  assert.deepEqual([mcp.server, mcp.tool, mcp.status], ["rea", "list_procedures", "error"]);
  assert.match(mcp.result[0], /failed: down/);
  assert.ok(marks.includes("reading") && marks.includes("calling"));
});

test("a failed builtin call keeps its error text", () => {
  const { reducer, event, blocks } = setup();
  reducer.apply(event("turn_started"));
  reducer.apply(event("tool_call_started", { call_id: "x", tool: "edit_file", args: "{}" }));
  reducer.apply(event("tool_call_finished", { call_id: "x", ok: false, error: "old text not found", result: [], duration_ms: 5 }));
  const row = blocks()[0] as Extract<Block, { kind: "toolcall" }>;
  assert.deepEqual([row.status, row.error], ["error", "old text not found"]);
});

test("mcpTarget reads names from a cut json", () => {
  assert.deepEqual(mcpTarget('{"server": "rea", "tool": "x", "args": {}}'), { server: "rea", tool: "x" });
  assert.deepEqual(mcpTarget('{"server": "rea", "tool": "list_procedures", "args": {"query": "very long que'), { server: "rea", tool: "list_procedures" });
  assert.equal(mcpTarget("{}"), null);
  assert.equal(mcpTarget("garbage"), null);
});

test("a snippet keeps its kind, lines and numbers, and repairs mismatched numbers", () => {
  const { reducer, event, blocks } = setup();
  reducer.apply(event("turn_started"));
  reducer.apply(event("snippet", { kind: "file:excerpt", title: "Фрагмент", source: "a.py", sha: "abc", numbers: [4, 5], lines: ["x", "y"], truncated: false }));
  reducer.apply(event("snippet", { kind: "nonsense", title: "", source: "out#2", numbers: [1], lines: ["a", "b", "c"], truncated: true }));
  const [one, two] = blocks() as Extract<Block, { kind: "snippet" }>[];
  assert.deepEqual([one.data.kind, one.data.title, one.data.numbers, one.data.lines], ["file:excerpt", "Фрагмент", [4, 5], ["x", "y"]]);
  assert.deepEqual([two.data.kind, two.data.title, two.data.numbers, two.data.truncated], ["output", "out#2", [1, 2, 3], true]);
});

test("file_shared becomes a file card, images keep only safe data urls", () => {
  const { reducer, event, blocks } = setup();
  reducer.apply(event("turn_started"));
  const url = "data:image/png;base64,iVBORw0KGgo=";
  reducer.apply(event("file_shared", { path: "out/a.png", name: "a.png", bytes: 12, mime: "image/png", sha256: "abc123", note: "график", preview: { kind: "image", url } }));
  reducer.apply(event("file_shared", { path: "out/r.md", name: "r.md", bytes: 3, mime: "text/markdown", sha256: "d", note: "", preview: { kind: "text", lines: ["# a", "b"], truncated: true } }));
  reducer.apply(event("file_shared", { path: "x.svg", bytes: 1, mime: "image/svg+xml", preview: { kind: "image", url: "data:image/svg+xml;base64,PHN2Zz4=" } }));
  reducer.apply(event("file_shared", { path: "a.zip", name: "a.zip", mime: "application/zip", preview: null }));
  reducer.apply(event("file_shared", { name: "no path" }));
  const files = blocks() as Extract<Block, { kind: "file" }>[];
  assert.equal(files.length, 4, "an event without a path is dropped");
  assert.deepEqual([files[0].data.path, files[0].data.name, files[0].data.bytes, files[0].data.note, files[0].data.preview], ["out/a.png", "a.png", 12, "график", { kind: "image", url }]);
  assert.deepEqual(files[1].data.preview, { kind: "text", lines: ["# a", "b"], truncated: true });
  assert.equal(files[2].data.name, "x.svg", "the name falls back to the path");
  assert.equal(files[2].data.preview, null, "an svg or other non-listed data url is not previewed");
  assert.equal(files[3].data.preview, null);
});

test("the file action arguments keep the path after --", () => {
  assert.deepEqual(args.filesAct("reveal", "/p", "-odd.txt"), ["files", "reveal", "--root", "/p", "--json", "--", "-odd.txt"]);
});

test("mock: a file request gives file cards", async () => {
  const { core, until, turns, blocks } = run();
  core.send("отдай файл с отчётом");
  await until(() => turns.length > 0 && !turns[0].live);
  const cards = blocks().filter((b) => b.kind === "file") as Extract<Block, { kind: "file" }>[];
  assert.deepEqual(cards.map((c) => c.data.preview?.kind ?? null), ["text", "image", null]);
  await core.close();
});

test("the todo list is one block per turn, updated in place", () => {
  const { reducer, event, blocks } = setup();
  reducer.apply(event("turn_started"));
  reducer.apply(event("todo", { items: [{ content: "a", status: "in_progress" }, { content: "b", status: "pending" }] }));
  reducer.apply(event("todo", { items: [{ content: "a", status: "completed" }, { content: "b", status: "in_progress" }, { content: "c", status: "weird" }] }));
  assert.equal(blocks().length, 1);
  const todo = blocks()[0] as Extract<Block, { kind: "todo" }>;
  assert.deepEqual(todo.items.map((i) => i.status), ["completed", "in_progress", "pending"]);
  reducer.apply(event("turn_finished", { status: "ok" }));
  reducer.apply(event("turn_started"));
  reducer.apply(event("todo", { items: [{ content: "z", status: "pending" }] }));
  assert.equal(blocks().length, 1, "the next turn starts a new list");
});

test("a question form waits, then folds into its answers or a skip", () => {
  const { reducer, event, blocks, marks } = setup();
  reducer.apply(event("turn_started"));
  reducer.apply(event("ask_requested", { id: "q1", questions: [{ id: "db", prompt: "Какую базу?", options: [{ value: "pg", label: "PostgreSQL", description: "сервер" }, { value: "sq", label: "SQLite" }] }] }));
  const ask = blocks()[0] as Extract<Block, { kind: "ask" }>;
  assert.equal(ask.id, "q1");
  assert.deepEqual([ask.questions[0].options.length, ask.questions[0].options[1].description, ask.answered], [2, undefined, undefined]);
  assert.equal(marks.at(-1), "waiting");
  reducer.answered("q1", { db: "pg" });
  assert.deepEqual((blocks()[0] as typeof ask).answered, { answers: { db: "pg" } });
  reducer.apply(event("ask_requested", { id: "q2", questions: [] }));
  reducer.answered("q2", null);
  assert.deepEqual((blocks()[1] as typeof ask).answered, { skipped: true });
  reducer.answered("nope", null);
});

test("memory chips keep the source of every entry", () => {
  const { reducer, event, blocks } = setup();
  reducer.apply(event("turn_started"));
  reducer.apply(event("memory_used", { entries: [
    { id: "p1", scope: "project", source: "user_said", text: "pytest -q", quote: "через pytest -q" },
    { id: "g1", scope: "global", source: "inferred", text: "коротко", quote: "" },
  ] }));
  reducer.apply(event("memory_saved", { id: "p2", scope: "project", source: "inferred", text: "x", quote: "", chat: "" }));
  reducer.apply(event("memory_used", { entries: [] }));
  const [used, saved] = blocks() as Extract<Block, { kind: "memory" }>[];
  assert.equal(blocks().length, 2);
  assert.deepEqual([used.data.kind, used.data.entries.map((e) => [e.scope, e.source])], ["used", [["project", "user_said"], ["global", "inferred"]]]);
  assert.deepEqual([saved.data.kind, saved.data.entries[0].id], ["saved", "p2"]);
});

test("skill, checkpoint and compaction notes", () => {
  const { reducer, event, blocks } = setup();
  reducer.apply(event("turn_started"));
  reducer.apply(event("skill_loaded", { name: "reviewer" }));
  reducer.apply(event("checkpoint_saved", { checkpoint: "cp3", files: 12 }));
  reducer.apply(event("checkpoint_restored", { checkpoint: "cp3", files: 12, removed: 1, safety: "cp4" }));
  reducer.apply(event("compaction", { auto: true, before: 43000, after: 12000, model: "p/m" }));
  reducer.apply(event("compaction_failed", { error: "model down" }));
  assert.deepEqual(kinds(blocks()), ["skill", "checkpoint", "checkpoint", "compaction", "compaction"]);
  const [, saved, restored, done, failed] = blocks() as [unknown, Extract<Block, { kind: "checkpoint" }>, Extract<Block, { kind: "checkpoint" }>, Extract<Block, { kind: "compaction" }>, Extract<Block, { kind: "compaction" }>];
  assert.deepEqual([saved.state, restored.state, done.before, done.after, failed.state, failed.error], ["saved", "restored", 43000, 12000, "failed", "model down"]);
});

test("a background job collects lines, keeps a half line until it ends, and caps the tail", () => {
  const { reducer, event, blocks } = setup();
  reducer.apply(event("turn_started"));
  reducer.apply(event("job_started", { job: "job1", ref: "out#3", cmd: "npm run dev" }));
  reducer.apply(event("job_output", { job: "job1", text: "boot\nlisten" }));
  reducer.apply(event("job_output", { job: "job1", text: "ing on 8080\n" }));
  reducer.apply(event("job_output", { job: "nope", text: "ignored\n" }));
  const job = blocks()[0] as Extract<Block, { kind: "job" }>;
  assert.deepEqual([job.state, job.lines], ["running", ["boot", "listening on 8080"]]);
  reducer.apply(event("job_output", { job: "job1", text: Array.from({ length: JOB_LINES + 50 }, (_, i) => `l${i}`).join("\n") + "\nlast" }));
  assert.equal(job.lines.length, JOB_LINES);
  assert.equal(job.lines.at(-1), `l${JOB_LINES + 49}`);
  reducer.apply(event("job_finished", { job: "job1", code: 143, killed: true, seconds: 31 }));
  assert.deepEqual([job.state, job.code, job.seconds, job.lines.at(-1)], ["killed", 143, 31, "last"]);
});

test("notices and the three ways a turn can end", () => {
  const { reducer, event, blocks, marks, turns } = setup();
  reducer.apply(event("turn_started"));
  reducer.apply(event("notice", { level: "warn", message: "nothing to compact" }));
  reducer.apply(event("history_failed", { error: "disk full" }));
  reducer.apply(event("turn_finished", { status: "error", error: "model down", seconds: 1, tokens_in: 1, tokens_out: 0, model: "m" }));
  assert.deepEqual(blocks().map((b) => (b as { level?: string }).level), ["warn", "warn", "error"]);
  assert.equal(marks.at(-1), "error");
  reducer.apply(event("turn_started"));
  reducer.apply(event("turn_finished", { status: "stopped" }));
  assert.equal((turns[1].blocks[0] as { text: string }).text, "Остановлено");
  assert.equal(marks.at(-1), "idle");
});

test("a turn_finished without an open turn changes nothing, unknown events are ignored", () => {
  const { reducer, event, turns } = setup();
  reducer.apply(event("turn_finished", { status: "ok" }));
  reducer.apply(event("brand_new_event", { x: 1 }));
  assert.equal(turns.length, 0);
});

test("fail opens a turn with an error note", () => {
  const { reducer, turns, marks } = setup();
  reducer.fail("no config");
  assert.equal(turns.length, 1);
  assert.equal(turns[0].live, false);
  assert.match((turns[0].blocks[0] as { text: string }).text, /no config/);
  assert.equal(marks.at(-1), "error");
});

test("hooks get the session info, the palette, files, the report, the plaque request and the mode", () => {
  const { reducer, event, seen } = setup();
  reducer.apply(event("chat_started", { chat: "chat:1a2b3c4d", mode: "direct", tools: "text", provider: "p", model: "m", window: 9000, history: true, mcp: 2, skills: 3, code_mode: true }));
  reducer.apply(event("slash", { items: [{ kind: "skill", name: "skill:r", description: "d", tokens: 12, disabled: true }, { kind: "weird", name: "x", description: "" }] }));
  reducer.apply(event("files", { query: "ma", items: [{ path: "src/", kind: "dir", bytes: 0 }, { path: "a.py", kind: "file", bytes: 5 }] }));
  reducer.apply(event("context", { report: { window: 1, used_estimate: 2 } }));
  reducer.apply(event("compact_choice_requested", { provider: "p", current: "m", models: ["m", "n"] }));
  reducer.apply(event("mode_changed", { mode: "strict" }));
  reducer.apply(event("code_mode_changed", { on: false, reason: "code mode is not available on the wasi sandbox" }));
  assert.deepEqual(seen.codeMode, [false, "code mode is not available on the wasi sandbox"]);
  assert.deepEqual(seen.started, { chat: "chat:1a2b3c4d", mode: "direct", tools: "text", provider: "p", model: "m", window: 9000, history: true, mcp: 2, skills: 3, codeMode: true });
  assert.deepEqual(seen.slash?.map((i) => [i.kind, i.name, i.tokens, i.disabled]), [["skill", "skill:r", 12, true], ["builtin", "x", undefined, false]]);
  assert.deepEqual(seen.files, ["ma", [{ path: "src/", kind: "dir", bytes: 0 }, { path: "a.py", kind: "file", bytes: 5 }]]);
  assert.equal(seen.context?.window, 1);
  assert.deepEqual(seen.choice, { provider: "p", current: "m", models: ["m", "n"] });
  assert.equal(seen.mode, "strict");
});

test("sub-agents nest their own calls and text, parallel agents stay apart", () => {
  const { reducer, event, blocks, usage } = setup();
  reducer.apply(event("turn_started", { text: "go" }));
  // the parent's own agent_run rows are not drawn, the agent blocks stand for them
  reducer.apply(event("tool_call_started", { call_id: "p1", tool: "agent_run", args: "{}" }));
  reducer.apply(event("tool_call_started", { call_id: "p2", tool: "agent_run", args: "{}" }));
  reducer.apply(event("agent_started", { agent_id: "a1", description: "Find loop", kind: "explore", model: "m" }));
  reducer.apply(event("agent_started", { agent_id: "a2", description: "Fix bug", kind: "general", model: "m2" }));
  assert.deepEqual(kinds(blocks()), ["agent", "agent"]);
  const [first, second] = blocks() as Extract<Block, { kind: "agent" }>[];
  assert.deepEqual([first.agentId, first.agentKind, first.status, second.agentKind, second.model], ["a1", "explore", "running", "general", "m2"]);
  reducer.apply(event("tool_call_started", { call_id: "c1", tool: "grep", args: "{}", agent_id: "a1" }));
  reducer.apply(event("tool_call_started", { call_id: "c2", tool: "edit_file", args: "{}", agent_id: "a2" }));
  reducer.apply(event("tool_call_finished", { call_id: "c1", ok: true, error: "", result: ["hit"], duration_ms: 10, agent_id: "a1" }));
  reducer.apply(event("text_delta", { text: "thinking aloud", final: false, agent_id: "a2" }));
  assert.deepEqual([kinds(first.blocks), kinds(second.blocks)], [["toolcall"], ["toolcall", "text"]]);
  assert.equal((first.blocks[0] as { status: string }).status, "ok");
  assert.equal((second.blocks[0] as { status: string }).status, "running");
  reducer.apply(event("usage", { input: 100, output: 20, kind: "agent", used: 555, agent_id: "a1" }));
  assert.deepEqual(usage, [[100, 20, -1]]);
  reducer.apply(event("agent_finished", { agent_id: "a1", ok: true, summary: "found it", tool_calls: 1, tokens: 120, seconds: 2.5, error: "" }));
  reducer.apply(event("agent_finished", { agent_id: "a2", ok: false, summary: "", tool_calls: 1, tokens: 80, seconds: 1.2, error: "step limit reached" }));
  assert.deepEqual([first.status, first.summary, first.toolCalls, first.tokens, first.seconds], ["done", "found it", 1, 120, 2.5]);
  assert.deepEqual([second.status, second.error], ["error", "step limit reached"]);
  // the parent's calls finish without a row to update, and nothing else landed in the turn
  reducer.apply(event("tool_call_finished", { call_id: "p1", ok: true, error: "", result: [], duration_ms: 5 }));
  assert.deepEqual(kinds(blocks()), ["agent", "agent"]);
});

test("a stray event of an unknown agent lands in the turn instead of vanishing", () => {
  const { reducer, event, blocks } = setup();
  reducer.apply(event("turn_started"));
  reducer.apply(event("text_delta", { text: "late", final: false, agent_id: "ghost" }));
  reducer.apply(event("agent_finished", { agent_id: "ghost", ok: true }));
  assert.deepEqual(kinds(blocks()), ["text"]);
});

test("the mock plays parallel agents: one fails, usage is billed, calls nest", async () => {
  const events: StreamEvent[] = [];
  const core = startChatMock({ root: "/p", mode: "strict", onEvent: (e) => events.push(e), onFailure: () => undefined });
  await new Promise((r) => setTimeout(r, 5));
  core.send("запусти агентов");
  for (let i = 0; i < 200 && !events.some((e) => e.type === "turn_finished"); i++) await new Promise((r) => setTimeout(r, 5));
  const started = events.filter((e) => e.type === "agent_started");
  const finished = events.filter((e) => e.type === "agent_finished");
  assert.equal(started.length, 3);
  assert.deepEqual(finished.map((e) => e["ok"]).sort(), [false, true, true]);
  assert.ok(events.some((e) => e.type === "tool_call_started" && e["agent_id"] === "a1"));
  assert.ok(events.some((e) => e.type === "usage" && e["kind"] === "agent"));
  const { reducer, event, blocks } = setup();
  for (const e of events) reducer.apply(event(e.type, e as Record<string, unknown>));
  assert.deepEqual(kinds(blocks()).filter((k) => k === "agent").length, 3);
});

test("a script is one block: its calls nest, the parent's run_script row is not drawn, the printed lines are the result", () => {
  const { reducer, event, blocks } = setup();
  reducer.apply(event("turn_started", { text: "go" }));
  reducer.apply(event("tool_call_started", { call_id: "p1", tool: "run_script", args: "{}" }));
  reducer.apply(event("script_started", { script_id: "s1", code: "print(read_file('a'))", tools: 30, timeout_s: 120, max_calls: 200 }));
  assert.deepEqual(kinds(blocks()), ["script"]);
  const script = blocks()[0] as Extract<Block, { kind: "script" }>;
  assert.deepEqual([script.scriptId, script.status, script.code], ["s1", "running", "print(read_file('a'))"]);
  reducer.apply(event("tool_call_started", { call_id: "c1", tool: "read_file", args: "{}", script_id: "s1" }));
  reducer.apply(event("tool_call_started", { call_id: "c2", tool: "mcp_call", args: '{"server": "rea", "tool": "x"}', script_id: "s1" }));
  reducer.apply(event("tool_call_finished", { call_id: "c1", ok: true, error: "", result: ["a (1 lines)"], duration_ms: 12, script_id: "s1" }));
  reducer.apply(event("tool_call_finished", { call_id: "c2", ok: false, error: "boom", result: [], duration_ms: 3, script_id: "s1" }));
  assert.deepEqual(kinds(script.blocks), ["toolcall", "mcp"]);
  assert.equal((script.blocks[0] as { status: string }).status, "ok");
  assert.equal((script.blocks[1] as { status: string }).status, "error");
  reducer.apply(event("script_finished", { script_id: "s1", ok: true, tool_calls: 2, seconds: 1.5, error: "", summary: "done" }));
  reducer.apply(event("tool_call_finished", { call_id: "p1", ok: true, error: "", result: ["line one", "[script s1: 2 tool calls, 1.5 s]"], duration_ms: 1500 }));
  assert.deepEqual([script.status, script.toolCalls, script.seconds, script.summary], ["done", 2, 1.5, "done"]);
  assert.deepEqual(script.result, ["line one", "[script s1: 2 tool calls, 1.5 s]"]);
  assert.deepEqual(kinds(blocks()), ["script"]);
});

test("a script that never started shows its error as a note, a cut off one stops spinning", () => {
  const { reducer, event, blocks } = setup();
  reducer.apply(event("turn_started", { text: "go" }));
  reducer.apply(event("tool_call_started", { call_id: "p1", tool: "run_script", args: "{}" }));
  reducer.apply(event("tool_call_finished", { call_id: "p1", ok: false, error: "code mode is not available on the wasi sandbox", result: [], duration_ms: 1 }));
  assert.deepEqual(kinds(blocks()), ["notice"]);
  reducer.apply(event("tool_call_started", { call_id: "p2", tool: "run_script", args: "{}" }));
  reducer.apply(event("script_started", { script_id: "s2", code: "while True: pass", tools: 1 }));
  reducer.apply(event("turn_finished", { status: "stopped", error: "", seconds: 1, tokens_in: 0, tokens_out: 0, model: "m" }));
  const script = blocks().find((b) => b.kind === "script") as Extract<Block, { kind: "script" }>;
  assert.deepEqual([script.status, script.error], ["error", "прервано"]);
});

test("the mock plays a script and a code mode switch", async () => {
  const events: StreamEvent[] = [];
  const core = startChatMock({ root: "/p", mode: "strict", flags: { window: 0, autoCompact: true, history: true, maxAgents: 3, codeMode: true }, onEvent: (e) => events.push(e), onFailure: () => undefined });
  await new Promise((r) => setTimeout(r, 5));
  assert.equal(events.find((e) => e.type === "chat_started")?.["code_mode"], true);
  core.setCodeMode(false);
  assert.deepEqual(events.find((e) => e.type === "code_mode_changed"), { ...events.find((e) => e.type === "code_mode_changed")!, on: false, reason: "" });
  core.send("запусти скрипт");
  for (let i = 0; i < 200 && !events.some((e) => e.type === "turn_finished"); i++) await new Promise((r) => setTimeout(r, 5));
  assert.equal(events.filter((e) => e.type === "script_started").length, 1);
  assert.ok(events.filter((e) => e.type === "tool_call_started" && e["script_id"] === "s1").length >= 3);
  const { reducer, event, blocks } = setup();
  for (const e of events) reducer.apply(event(e.type, e as Record<string, unknown>));
  const script = blocks().find((b) => b.kind === "script") as Extract<Block, { kind: "script" }>;
  assert.equal(script.status, "done");
  assert.ok(script.result.length > 0 && script.blocks.length >= 3);
});

test("chatArgs puts values with dashes in the =form", () => {
  assert.deepEqual(chatArgs({ root: "/p", mode: "strict" }), ["chat", "--events", "--root", "/p", "--mode=strict", "--max-agents=3", "--code-mode=off"]);
  assert.deepEqual(chatArgs({ root: "/p", mode: "strict", flags: { window: 0, autoCompact: true, history: true, maxAgents: 3, codeMode: true } }), ["chat", "--events", "--root", "/p", "--mode=strict", "--max-agents=3", "--code-mode=on"]);
  assert.deepEqual(chatArgs({ root: "/p", mode: "direct", provider: "cvc", model: "-odd", multiplier: 0.19, effort: "high" }), [
    "chat", "--events", "--root", "/p", "--mode=direct", "--provider=cvc", "--model=-odd", "--multiplier=0.19", "--reasoning-effort=high", "--max-agents=3", "--code-mode=off",
  ]);
  assert.deepEqual(chatArgs({ root: "/p", mode: "strict", multiplier: 1 }), ["chat", "--events", "--root", "/p", "--mode=strict", "--max-agents=3", "--code-mode=off"]);
});

// the mock core against the reducer: what the browser preview shows is built from exactly this
function run() {
  const t = setup();
  const core = startChatMock({ root: "/p", mode: "strict", onEvent: (e) => t.reducer.apply(e), onFailure: (m) => t.reducer.fail(m) });
  const until = async (pred: () => boolean, ms = 4000) => {
    const end = Date.now() + ms;
    while (!pred()) {
      if (Date.now() > end) throw new Error("timed out");
      await new Promise((r) => setTimeout(r, 5));
    }
  };
  return { ...t, core, until };
}

test("mock: start announces the chat, the palette and the context", async () => {
  const { seen, until, core } = run();
  await until(() => !!seen.context && !!seen.slash && !!seen.started);
  assert.equal(seen.started?.mode, "strict");
  assert.ok(seen.slash!.some((i) => i.kind === "skill") && seen.slash!.some((i) => i.name === "compact"));
  assert.ok(seen.context!.segments.length >= 5);
  await core.close();
});

test("mock: a plain message gives memory, calls, a snippet and a text, then the report grows", async () => {
  const { core, until, turns, seen, usage } = run();
  await until(() => !!seen.context);
  const before = seen.context!.used_estimate;
  core.send("покажи заглушку вывода");
  await until(() => turns.length > 0 && !turns[0].live);
  assert.deepEqual([...new Set(turns[0].blocks.map((b) => b.kind))].sort(), ["memory", "snippet", "text", "toolcall"]);
  assert.ok(usage.length === 1);
  await until(() => seen.context!.used_estimate > before);
  await core.close();
});

test("mock: the question waits for an answer and then goes on", async () => {
  const { core, until, turns, blocks, reducer } = run();
  core.send("вопрос про базу");
  await until(() => turns.length > 0 && blocks().some((b) => b.kind === "ask"));
  assert.equal(turns[0].live, true);
  reducer.answered("q1", { db: "sqlite" });
  core.answer("q1", { db: "sqlite" });
  await until(() => !turns[0].live);
  const last = blocks().filter((b) => b.kind === "text").at(-1) as { text: string };
  assert.match(last.text, /sqlite/i);
  await core.close();
});

test("mock: a skipped question is handled", async () => {
  const { core, until, turns, blocks } = run();
  core.send("а вопрос?");
  await until(() => blocks?.().some((b) => b.kind === "ask"));
  core.answer("q1", null);
  await until(() => !turns[0].live);
  assert.match((blocks().filter((b) => b.kind === "text").at(-1) as { text: string }).text, /пропустили/);
  await core.close();
});

test("mock: compaction asks for the model first, then reports before and after", async () => {
  const { core, until, seen, blocks, turns } = run();
  await until(() => !!seen.context);
  core.send("сжать");
  await until(() => !!seen.choice);
  assert.equal(seen.choice!.current, "isocode-auto");
  core.compactChoice("isocode", "qwen3.8-flash");
  await until(() => turns.length > 0 && !turns[0].live);
  const note = blocks().find((b) => b.kind === "compaction") as Extract<Block, { kind: "compaction" }>;
  assert.ok(note.after < note.before);
  assert.equal(note.model, "isocode/qwen3.8-flash");
  await core.close();
});

test("mock: stop frees a waiting question and ends the turn as stopped", async () => {
  const { core, until, turns, blocks } = run();
  core.send("вопрос");
  await until(() => blocks().some((b) => b.kind === "ask"));
  core.stop();
  await until(() => !turns[0].live);
  assert.ok(blocks().some((b) => b.kind === "notice" && (b as { text: string }).text === "Остановлено"));
  await core.close();
});

test("mock: the long scenario shows todo, a job, a checkpoint, colors and a memory note", async () => {
  const { core, until, turns, blocks } = run();
  core.send("сделай задачу");
  await until(() => turns.length > 0 && !turns[0].live, 6000);
  const set = new Set(kinds(blocks()));
  for (const kind of ["todo", "job", "checkpoint", "snippet", "memory", "toolcall", "text"]) assert.ok(set.has(kind as Block["kind"]), kind);
  const job = blocks().find((b) => b.kind === "job") as Extract<Block, { kind: "job" }>;
  assert.deepEqual([job.state, job.code, job.lines.length], ["exit", 0, 2]);
  assert.ok(job.lines[1].includes("\u001b[32m"), "the escapes stay in the line, the component renders them");
  const todo = blocks().find((b) => b.kind === "todo") as Extract<Block, { kind: "todo" }>;
  assert.ok(todo.items.every((i) => i.status === "completed"));
  await core.close();
});

test("mock: files filter by the query and the mode can change", async () => {
  const { core, until, seen } = run();
  core.files("loop");
  await until(() => !!seen.files);
  assert.deepEqual(seen.files![1].map((i) => i.path), ["src/harness/tools/loop.py", "tests/test_tools_loop.py"]);
  core.setMode("direct");
  await until(() => seen.mode === "direct");
  await core.close();
});

test("new built-in tools get their own icon and the reading mark where they only read", () => {
  const icons: Record<string, string> = {
    read_file: "file", multi_edit: "pencil", edit_file: "pencil", apply_patch: "diff", move_path: "arrow-right",
    delete_path: "trash", web_search: "grep", web_fetch: "wrench", diagnostics: "bug", todo_read: "check", todo_write: "check", run: "terminal",
  };
  for (const [tool, icon] of Object.entries(icons)) assert.equal(toolIcon(tool), icon, tool);
  const { reducer, event, marks, blocks } = setup();
  for (const [tool, mark] of [["web_search", "reading"], ["todo_read", "reading"], ["diagnostics", "running"], ["apply_patch", "running"], ["multi_edit", "running"]]) {
    reducer.apply(event("tool_call_started", { call_id: tool, server: "builtin", tool, args: "{}" }));
    assert.equal(marks.at(-1), mark, tool);
  }
  assert.deepEqual(blocks().map((b) => (b.kind === "toolcall" ? b.tool : "")), ["web_search", "todo_read", "diagnostics", "apply_patch", "multi_edit"]);
});

test("esc stops only a running turn that no palette, popover or dialog took", () => {
  const base = { key: "Escape", running: true, handled: false, modalOpen: false, composing: false };
  assert.equal(escapeStopsTurn(base), true);
  assert.equal(escapeStopsTurn({ ...base, running: false }), false);
  assert.equal(escapeStopsTurn({ ...base, handled: true }), false);
  assert.equal(escapeStopsTurn({ ...base, modalOpen: true }), false);
  assert.equal(escapeStopsTurn({ ...base, composing: true }), false);
  assert.equal(escapeStopsTurn({ ...base, key: "Enter" }), false);
});

test("a message sent during a turn waits in the queue and starts when the turn before it ends", () => {
  const { reducer, event, started } = setup();
  assert.equal(reducer.sent("u1"), false);
  reducer.apply(event("turn_started", { text: "one" }));
  assert.equal(reducer.sent("u2"), true);
  assert.equal(reducer.sent("u3"), true);
  assert.deepEqual(started, ["u1"]);
  reducer.apply(event("turn_finished", { status: "ok" }));
  reducer.apply(event("turn_started", { text: "two" }));
  reducer.apply(event("turn_finished", { status: "ok" }));
  reducer.apply(event("turn_started", { text: "three" }));
  assert.deepEqual(started, ["u1", "u2", "u3"]);
  reducer.apply(event("turn_finished", { status: "ok" }));
  // nothing waits any more: the next message is not queued
  assert.equal(reducer.sent("u4"), false);
});

test("a stopped turn does not drop the message queued behind it", () => {
  const { reducer, event, started } = setup();
  reducer.sent("u1");
  reducer.apply(event("turn_started", { text: "one" }));
  reducer.apply(event("text_delta", { text: "partial", final: false }));
  assert.equal(reducer.sent("u2"), true);
  // the core ends the stopped turn and starts the queued message right after it
  reducer.apply(event("turn_finished", { status: "stopped" }));
  assert.equal(reducer.sent("u3"), true);
  reducer.apply(event("turn_started", { text: "two" }));
  assert.deepEqual(started, ["u1", "u2"]);
});

test("a dead core drops its queue: nothing waits for it any more", () => {
  const { reducer, event, started } = setup();
  reducer.sent("u1");
  reducer.apply(event("turn_started", { text: "one" }));
  reducer.sent("u2");
  reducer.fail("gone");
  assert.equal(reducer.sent("u3"), false);
  assert.deepEqual(started, ["u1"]);
});

test("mock: a message sent during a turn waits for it, like the core queue", async () => {
  const { core, until, turns } = run();
  core.send("первое");
  core.send("второе");
  // the second message has no turn yet: the core runs one turn at a time
  assert.equal(turns.length, 1);
  await until(() => turns.length === 2 && !turns[1].live, 8000);
  assert.equal(turns[0].live, false);
  await core.close();
});

test("the copy takes the text of the answer in order, the retry takes the last message of the person", () => {
  const blocks: Block[] = [
    { id: "t1", kind: "text", text: "первый **абзац**", streaming: false },
    { id: "n1", kind: "notice", level: "info", text: "служебное" },
    { id: "t2", kind: "text", text: "  второй\n", streaming: false },
  ];
  assert.equal(answerMarkdown(blocks), "первый **абзац**\n\nвторой");
  assert.equal(answerMarkdown([blocks[1]!]), "");
  const turns: Turn[] = [
    { id: "u1", role: "user", text: "первое" },
    { id: "a1", role: "agent", live: false, blocks },
    { id: "u2", role: "user", text: " второе " },
    { id: "a2", role: "agent", live: false, blocks: [] },
  ];
  assert.equal(lastUserText(turns), "второе");
  // a message with only files has no text to send again, and no message at all has nothing either
  assert.equal(lastUserText([{ id: "u", role: "user", text: "  " }]), null);
  assert.equal(lastUserText([{ id: "a", role: "agent", live: false, blocks: [] }]), null);
});

test("an attached file joins the message whose turn runs, also a queued one", () => {
  const { reducer, event, attachments } = setup();
  reducer.sent("u1");
  reducer.apply(event("turn_started", { text: "one" }));
  reducer.apply(event("attached", { path: "src/a.ts" }));
  reducer.sent("u2");
  reducer.apply(event("turn_finished", { status: "ok" }));
  reducer.apply(event("turn_started", { text: "two" }));
  reducer.apply(event("attached", { path: "docs/b.md" }));
  assert.deepEqual(attachments, [["u1", "src/a.ts"], ["u2", "docs/b.md"]]);
});

test("weighted usage and tokens_weighted reach host and turn meta", () => {
  const { turns, reducer, event } = setup();
  reducer.apply(event("turn_started", { text: "hi" }));
  reducer.apply(event("usage", { input: 100, output: 50, used: 100, weighted: 30, multiplier: 0.2 }));
  reducer.apply(event("turn_finished", { status: "ok", seconds: 1, tokens_in: 100, tokens_out: 50, tokens_weighted: 30, model: "m" }));
  assert.equal(turns[0]!.meta?.tokensWeighted, 30);
});
