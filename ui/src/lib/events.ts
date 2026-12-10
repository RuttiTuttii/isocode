// turns the core's NDJSON event stream (`harness stream --json`, docs/UI_EVENTS.md section 2) into chat blocks.
// pure logic, no svelte: the host decides how turns, marks and counters are stored, so the same reducer
// drives the workspace, the browser replay and the node tests (npm run test:events).

import type {
  Block,
  ChoiceBlock,
  DelegationBlock,
  DiffFile,
  DiffLineKind,
  LineKind,
  McpBlock,
  RepairBlock,
  TaskBlock,
  TerminalBlock,
  TextBlock,
  ThinkingBlock,
  TurnMeta,
  VerdictBlock,
} from "./chat";
import type { MarkState } from "./marks";

export const STREAM_VERSION = 1;

export interface StreamEvent {
  v: number;
  seq: number;
  ts: string | null;
  type: string;
  // which delegation the event belongs to, null for the orchestrator's own flow
  delegation?: string | null;
  [field: string]: unknown;
}

export type ParsedLine =
  | { kind: "event"; event: StreamEvent }
  | { kind: "failure"; error: string }
  | { kind: "skip" };

// one stdout line from the sidecar. a failure envelope ({"ok": false}) and noise never throw
export function parseStreamLine(raw: string): ParsedLine {
  const text = raw.trim();
  if (!text) return { kind: "skip" };
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return { kind: "skip" };
  }
  if (typeof data !== "object" || data === null || Array.isArray(data)) return { kind: "skip" };
  const obj = data as Record<string, unknown>;
  if (obj["ok"] === false && typeof obj["error"] === "string") return { kind: "failure", error: obj["error"] };
  if (obj["v"] !== STREAM_VERSION || typeof obj["type"] !== "string" || typeof obj["seq"] !== "number") return { kind: "skip" };
  return { kind: "event", event: obj as StreamEvent };
}

// process output arrives in arbitrary chunks, lines are only complete at a newline
export function lineBuffer(onLine: (line: string) => void) {
  let rest = "";
  return {
    push(chunk: string) {
      const parts = (rest + chunk).split("\n");
      rest = parts.pop() ?? "";
      for (const part of parts) onLine(part);
    },
    flush() {
      if (rest.trim()) onLine(rest);
      rest = "";
    },
  };
}

export interface ChatHost {
  // is there an agent turn still open for blocks
  live(): boolean;
  // open a new agent turn
  agent(): void;
  // top-level block list of the open turn
  list(): Block[];
  mark(state: MarkState): void;
  usage(input: number, output: number, used?: number, weighted?: number, multiplier?: number): void;
  // close the open turn; meta comes from the core when it sent turn_finished
  finish(meta?: Partial<TurnMeta>): void;
  now(): number;
  // a sidecar's circuit breaker changed (sidebar list)
  sidecar?(name: string, ok: boolean, note: string): void;
}

const phaseIndex: Record<string, number> = { clarify: 0, sandbox: 1, review: 2, merge: 3, merged: 4 };

const agentTitles: Record<DelegationBlock["agent"], string> = { worker: "Исполнитель", reviewer: "Ревьюер", clarifier: "Уточнитель" };

// verdict card rows, ids come from the reviewer (reviewer/engine.py)
const checkLabels: Record<string, string> = {
  tests: "Тесты",
  secrets: "Поиск секретов",
  scope: "Границы ветки",
  graph: "Граф зависимостей",
  llm: "Аудит модели",
};

// the reviewer sends short english details; the passing ones read better in the ui's language
function checkDetail(id: string, detail: string): string {
  const count = /^(\d+) (hits|cycles|files)$/.exec(detail);
  if (id === "secrets" && count) return `${count[1]} находок`;
  if (id === "graph" && detail === "no cycles") return "циклов нет";
  if (id === "graph" && count) return `циклов: ${count[1]}`;
  if (id === "scope" && count) return `файлов: ${count[1]}`;
  if (id === "tests" && detail === "latest worker run OK") return "последний запуск успешен";
  return detail;
}

const repairReasons: Record<string, string> = {
  invalid_json: "invalid json",
  policy: "policy",
  verify: "verification failed",
  provider: "provider error",
  undeclared_changes: "undeclared changes",
};

const markStateIds: MarkState[] = ["idle", "thinking", "reading", "running", "reviewing", "calling", "merging", "waiting", "done", "error"];
const lineKinds: LineKind[] = ["out", "dim", "ok", "err", "warn", "info"];

const asString = (value: unknown, fallback = ""): string => (typeof value === "string" ? value : fallback);
const asNumber = (value: unknown, fallback = 0): number => (typeof value === "number" && Number.isFinite(value) ? value : fallback);
const asArray = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);
const asMarkState = (value: unknown): MarkState | null => (markStateIds.includes(value as MarkState) ? (value as MarkState) : null);

// push into a (reactive) list and get the reactive proxy back so later mutations render
function put<T extends Block>(list: Block[], block: T): T {
  list.push(block);
  return list[list.length - 1] as T;
}

function diffFiles(raw: unknown): DiffFile[] {
  return asArray(raw).flatMap((entry) => {
    if (typeof entry !== "object" || entry === null) return [];
    const file = entry as Record<string, unknown>;
    const lines = asArray(file["lines"]).flatMap((line): DiffFile["lines"] => {
      if (typeof line !== "object" || line === null) return [];
      const row = line as Record<string, unknown>;
      const kind = row["kind"];
      return kind === "add" || kind === "del" || kind === "ctx" ? [{ kind: kind as DiffLineKind, text: asString(row["text"]) }] : [];
    });
    return [{ path: asString(file["path"], "?"), add: asNumber(file["add"]), del: asNumber(file["del"]), lines }];
  });
}

export interface EventReducer {
  apply(event: StreamEvent): void;
  // the core could not run at all (no worktree, binary missing): show it as a real error
  fail(message: string): void;
  verdict(): VerdictBlock | null;
}

export function createReducer(host: ChatHost): EventReducer {
  let seq = 0;
  const nextId = (prefix: string) => `${prefix}e${++seq}`;
  const delegations = new Map<string, DelegationBlock>();
  const terminals = new Map<string, TerminalBlock>();
  const calls = new Map<string, McpBlock>();
  // the repair note that is still waiting for the next attempt, per delegation
  const repairs = new Map<string, RepairBlock>();
  let task: TaskBlock | null = null;
  let verdict: VerdictBlock | null = null;

  const scopeOf = (event: StreamEvent) => event.delegation ?? "root";
  const listFor = (event: StreamEvent): Block[] => {
    const owner = event.delegation ? delegations.get(event.delegation) : undefined;
    return owner ? owner.blocks : host.list();
  };

  function settleRepair(scope: string, status: "fixed" | "failed") {
    const open = repairs.get(scope);
    if (open && open.status === "fixing") open.status = status;
    repairs.delete(scope);
  }

  function verdictBlock(): VerdictBlock {
    if (!verdict) verdict = put<VerdictBlock>(host.list(), { id: nextId("v"), kind: "verdict", verdict: "pending", checks: [], merge: "idle" });
    return verdict;
  }

  function applyOne(event: StreamEvent) {
    switch (event.type) {
      case "task_created": {
        const taskId = asString(event["task_id"]);
        if (task && task.taskId === taskId) return; // every stream invocation opens with it
        task = put<TaskBlock>(host.list(), {
          id: nextId("tk"),
          kind: "task",
          taskId,
          title: asString(event["title"], taskId),
          branch: asString(event["branch"]),
          phase: 0,
        });
        host.mark("idle");
        return;
      }
      case "task_phase": {
        const phase = asString(event["phase"]);
        const index = phaseIndex[phase];
        if (task && index !== undefined) task.phase = index;
        if (phase === "merged") {
          if (verdict) verdict.merge = "merged";
          host.mark("done");
        } else if (phase === "sandbox" && asString(event["reason"]) === "changes_requested") {
          const notes = asArray(event["critique"]).map((note) => asString(note)).filter(Boolean);
          if (verdict) verdict.verdict = "pending";
          if (notes.length) put<TextBlock>(host.list(), { id: nextId("t"), kind: "text", text: `Рецензент вернул ветку на доработку: ${notes.join("; ")}`, streaming: false });
          host.mark("idle");
        } else {
          host.mark("idle");
        }
        return;
      }
      case "delegation_started": {
        const key = asString(event.delegation);
        const agent = event["agent"] === "reviewer" ? "reviewer" : event["agent"] === "clarifier" ? "clarifier" : "worker";
        delegations.set(
          key,
          put<DelegationBlock>(host.list(), {
            id: nextId("d"),
            kind: "delegation",
            agent,
            title: agentTitles[agent],
            brief: asString(event["brief"]),
            state: "thinking",
            status: "running",
            startedAt: host.now(),
            seconds: 0,
            notes: [],
            blocks: [],
          }) as DelegationBlock,
        );
        return;
      }
      case "delegation_state": {
        const target = delegations.get(asString(event.delegation));
        const state = asMarkState(event["state"]);
        if (!target || !state) return;
        target.state = state;
        if (state === "done" || state === "error") {
          settleRepair(scopeOf(event), state === "done" ? "fixed" : "failed");
          target.status = state === "done" ? "done" : "stopped";
          const real = asNumber(event["duration_ms"]) / 1000;
          target.seconds = Math.max(1, Math.round(real || (host.now() - target.startedAt) / 1000));
        }
        return;
      }
      case "thinking_delta": {
        const list = listFor(event);
        let block = [...list].reverse().find((b): b is ThinkingBlock => b.kind === "thinking" && b.active);
        if (!block) block = put<ThinkingBlock>(list, { id: nextId("k"), kind: "thinking", lines: [], active: true, seconds: 0 });
        const [first = "", ...more] = asString(event["text"]).split("\n");
        if (block.lines.length) block.lines[block.lines.length - 1] += first;
        else block.lines.push(first);
        for (const line of more) block.lines.push(line);
        host.mark("thinking");
        return;
      }
      case "text_delta": {
        const list = listFor(event);
        const last = list[list.length - 1];
        const block = last && last.kind === "text" && last.streaming ? last : put<TextBlock>(list, { id: nextId("t"), kind: "text", text: "", streaming: true });
        block.text += asString(event["text"]);
        host.mark("thinking");
        return;
      }
      case "tool_call_started": {
        const call = put<McpBlock>(listFor(event), {
          id: nextId("m"),
          kind: "mcp",
          server: asString(event["server"]),
          tool: asString(event["tool"]),
          args: asString(event["args"]),
          status: "calling",
          seconds: 0,
          result: [],
        });
        calls.set(asString(event["call_id"]), call);
        return;
      }
      case "tool_call_finished": {
        const call = calls.get(asString(event["call_id"]));
        if (!call) return;
        const lines = asArray(event["result"]).map((line) => asString(line));
        call.seconds = asNumber(event["duration_ms"]) / 1000;
        call.status = event["ok"] === false ? "error" : event["fallback"] === true ? "fallback" : "ok";
        call.result = event["ok"] === false ? [asString(event["error"], "ошибка вызова"), ...lines] : lines;
        if (call.status === "fallback") call.fallback = "встроенный анализатор";
        calls.delete(asString(event["call_id"]));
        return;
      }
      case "breaker_opened": {
        const server = asString(event["server"]);
        host.sidecar?.(server, false, event["fallback"] === true ? "разомкнут · fallback" : "разомкнут");
        return;
      }
      case "command_started": {
        settleRepair(scopeOf(event), "fixed"); // a new attempt got as far as running something
        terminals.set(
          asString(event["command_id"]),
          put<TerminalBlock>(listFor(event), {
            id: nextId("x"),
            kind: "terminal",
            command: asString(event["command"]),
            lines: [],
            status: "running",
            seconds: 0,
            exitCode: null,
            cwd: asString(event["cwd"]),
          }),
        );
        return;
      }
      case "command_output": {
        const term = terminals.get(asString(event["command_id"]));
        if (!term) return;
        const kind = lineKinds.find((k) => k === event["kind"]) ?? "out";
        term.lines.push({ kind, text: asString(event["line"]) });
        return;
      }
      case "command_finished": {
        const term = terminals.get(asString(event["command_id"]));
        if (!term) return;
        const code = asNumber(event["exit_code"], 1);
        term.exitCode = code;
        term.status = code === 0 ? "ok" : "error";
        term.seconds = asNumber(event["duration_ms"]) / 1000;
        terminals.delete(asString(event["command_id"]));
        return;
      }
      case "attempt_failed": {
        const scope = scopeOf(event);
        settleRepair(scope, "fixed");
        const kind = asString(event["kind"]);
        repairs.set(
          scope,
          put<RepairBlock>(listFor(event), {
            id: nextId("r"),
            kind: "repair",
            reason: repairReasons[kind] ?? kind,
            cause: kind,
            detail: asString(event["detail"]),
            // the core reports the attempt that failed, the note shows the one that now runs
            attempt: Math.min(asNumber(event["max"], 3), asNumber(event["attempt"], 1) + 1),
            max: asNumber(event["max"], 3),
            status: "fixing",
          }),
        );
        return;
      }
      case "diff_ready": {
        put(listFor(event), { id: nextId("df"), kind: "diff", branch: asString(event["branch"]), files: diffFiles(event["files"]) });
        return;
      }
      case "review_check": {
        const card = verdictBlock();
        const label = checkLabels[asString(event["id"])] ?? asString(event["id"]);
        const ok = event["state"] === "ok";
        const raw = asString(event["detail"]);
        const detail = ok ? checkDetail(asString(event["id"]), raw) : `не пройдено: ${raw}`;
        const row = card.checks.find((c) => c.label === label);
        if (row) {
          row.state = ok ? "ok" : "pending";
          row.detail = detail;
        } else {
          card.checks.push({ label, detail, state: ok ? "ok" : "pending" });
        }
        host.mark("reviewing");
        return;
      }
      case "decision_requested": {
        if (event["kind"] === "merge") {
          verdictBlock().verdict = "approved";
        } else {
          const options = asArray(event["options"]).flatMap((option, index) => {
            if (typeof option !== "object" || option === null) return [];
            const row = option as Record<string, unknown>;
            return [{ id: asString(row["id"], String(index)), label: asString(row["label"]), hint: asString(row["hint"]) }];
          });
          put<ChoiceBlock>(host.list(), {
            id: nextId("c"),
            kind: "choice",
            question: asString(event["question"]),
            step: asNumber(event["step"], 1),
            total: asNumber(event["total"], 1),
            options,
            picked: null,
          });
        }
        host.mark("waiting");
        return;
      }
      case "usage": {
        host.usage(
          asNumber(event["input"]),
          asNumber(event["output"]),
          typeof event["used"] === "number" ? event["used"] : undefined,
          typeof event["weighted"] === "number" ? event["weighted"] : undefined,
          typeof event["multiplier"] === "number" ? event["multiplier"] : undefined,
        );
        return;
      }
      case "turn_finished": {
        repairs.clear();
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
        // a finished review keeps the waiting mark: the merge decision is still the human's
        const waiting = verdict !== null && verdict.verdict === "approved" && verdict.merge === "idle";
        host.mark(event["status"] === "error" ? "error" : waiting ? "waiting" : "idle");
        return;
      }
      default:
        // unknown types are newer than this ui, ignoring them keeps old builds working
        return;
    }
  }

  return {
    apply(event) {
      if (event.type === "turn_finished" && !host.live()) return;
      if (!host.live()) host.agent();
      applyOne(event);
    },
    fail(message) {
      if (!host.live()) host.agent();
      put<TextBlock>(host.list(), { id: nextId("t"), kind: "text", text: `Ядро не смогло выполнить запуск: ${message}`, streaming: false });
      host.mark("error");
      host.finish();
    },
    verdict: () => verdict,
  };
}
