// reducer tests on recorded core output: `npm run test:events` (node strips the types, no extra tooling)
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { createReducer, lineBuffer, parseStreamLine, type ChatHost, type StreamEvent } from "../src/lib/events.ts";
import type { Block, DelegationBlock, TurnMeta } from "../src/lib/chat.ts";
import type { MarkState } from "../src/lib/marks.ts";

function fixture(name: string): StreamEvent[] {
  const text = readFileSync(new URL(`../src/mocks/${name}.ndjson`, import.meta.url), "utf8");
  return text.split("\n").flatMap((line) => {
    const parsed = parseStreamLine(line);
    return parsed.kind === "event" ? [parsed.event] : [];
  });
}

function setup() {
  const turns: { blocks: Block[]; live: boolean; meta?: Partial<TurnMeta> }[] = [];
  const marks: MarkState[] = [];
  const usage: number[][] = [];
  const sidecars: [string, boolean, string][] = [];
  const host: ChatHost = {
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
    sidecar: (name, ok, note) => void sidecars.push([name, ok, note]),
  };
  return { turns, marks, usage, sidecars, reducer: createReducer(host) };
}

const kinds = (blocks: Block[]) => blocks.map((b) => b.kind);

test("parseStreamLine separates events, failures and noise", () => {
  assert.equal(parseStreamLine("").kind, "skip");
  assert.equal(parseStreamLine("not json").kind, "skip");
  assert.equal(parseStreamLine('{"v": 2, "seq": 1, "type": "x"}').kind, "skip");
  assert.deepEqual(parseStreamLine('{"ok": false, "error": "unknown task: x"}'), { kind: "failure", error: "unknown task: x" });
  assert.equal(parseStreamLine('{"v": 1, "seq": 1, "ts": null, "type": "usage"}').kind, "event");
});

test("lineBuffer joins chunks and flushes the tail", () => {
  const lines: string[] = [];
  const buffer = lineBuffer((l) => lines.push(l));
  buffer.push('{"a":');
  buffer.push("1}\n{\"b\":2}\npart");
  assert.deepEqual(lines, ['{"a":1}', '{"b":2}']);
  buffer.flush();
  assert.equal(lines.at(-1), "part");
});

test("real offline worker run + review becomes task, delegations, terminals, diff, verdict", () => {
  const { turns, marks, reducer } = setup();
  for (const event of fixture("stream-offline")) reducer.apply(event);

  // worker turn, then the reviewer's own turn
  assert.equal(turns.length, 2);
  assert.ok(turns.every((t) => !t.live));
  const first = turns[0]!.blocks;
  assert.deepEqual(kinds(first), ["task", "delegation", "delegation", "delegation"]);
  const task = first[0] as Extract<Block, { kind: "task" }>;
  assert.equal(task.phase, 2); // review started, taskcard strip moved on
  for (const block of first.slice(1) as DelegationBlock[]) {
    assert.equal(block.agent, "worker");
    assert.equal(block.status, "done");
    assert.deepEqual(kinds(block.blocks), ["terminal", "diff"]);
    const term = block.blocks[0] as Extract<Block, { kind: "terminal" }>;
    assert.equal(term.status, "ok");
    assert.equal(term.exitCode, 0);
  }
  assert.equal(turns[0]!.meta?.model, "offline");

  const second = turns[1]!.blocks;
  assert.deepEqual(kinds(second), ["delegation", "verdict"]);
  const reviewer = second[0] as DelegationBlock;
  assert.equal(reviewer.agent, "reviewer");
  assert.equal(reviewer.status, "done");
  assert.deepEqual(kinds(reviewer.blocks), ["mcp"]);
  const verdict = second[1] as Extract<Block, { kind: "verdict" }>;
  assert.deepEqual(verdict.checks.map((c) => [c.label, c.state]), [
    ["Поиск секретов", "ok"],
    ["Тесты", "ok"],
    ["Граф зависимостей", "ok"],
    ["Границы ветки", "ok"],
  ]);
  assert.equal(verdict.verdict, "approved");
  // the human still has to merge
  assert.equal(marks.at(-1), "waiting");
});

test("format error then failing test show as repair notes that settle", () => {
  const { turns, reducer, usage } = setup();
  for (const event of fixture("stream-recovery")) reducer.apply(event);

  const worker = turns[0]!.blocks[1] as DelegationBlock;
  assert.deepEqual(kinds(worker.blocks), ["repair", "terminal", "repair", "terminal", "diff"]);
  const [format, verify] = worker.blocks.filter((b) => b.kind === "repair") as Extract<Block, { kind: "repair" }>[];
  assert.equal(format!.cause, "invalid_json");
  assert.equal(format!.status, "fixed");
  assert.equal(verify!.cause, "verify");
  assert.equal(verify!.status, "fixed");
  assert.deepEqual([format!.attempt, verify!.attempt, verify!.max], [2, 3, 3]);
  const [bad, good] = worker.blocks.filter((b) => b.kind === "terminal") as Extract<Block, { kind: "terminal" }>[];
  assert.equal(bad!.status, "error");
  assert.equal(good!.status, "ok");
  assert.equal(usage.length, 3);
  const meta = turns[0]!.meta!;
  assert.deepEqual([meta.tokensIn, meta.tokensOut, meta.model], [5400, 720, "scripted"]);
});

test("exhausted attempts mark the repair failed and the turn as error", () => {
  const { turns, marks, reducer } = setup();
  const base = { v: 1, ts: null };
  const events: StreamEvent[] = [
    { ...base, seq: 1, type: "task_created", task_id: "t", title: "T", branch: "task/t" },
    { ...base, seq: 2, type: "delegation_started", delegation: "worker:a", agent: "worker", brief: "b" },
    { ...base, seq: 3, type: "attempt_failed", delegation: "worker:a", kind: "provider", detail: "timeout", attempt: 1, max: 3 },
    { ...base, seq: 4, type: "delegation_state", delegation: "worker:a", state: "error", error: "x" },
    { ...base, seq: 5, type: "turn_finished", status: "error", seconds: 1, tokens_in: 0, tokens_out: 0, model: "m" },
  ];
  for (const event of events) reducer.apply(event);
  const worker = turns[0]!.blocks[1] as DelegationBlock;
  assert.equal((worker.blocks[0] as Extract<Block, { kind: "repair" }>).status, "failed");
  assert.equal(worker.status, "stopped");
  assert.equal(worker.state, "error");
  assert.equal(marks.at(-1), "error");
});

test("mcp fallback and breaker, unknown events and a missing core", () => {
  const { turns, reducer, sidecars } = setup();
  const base = { v: 1, ts: null };
  const events: StreamEvent[] = [
    { ...base, seq: 1, type: "tool_call_started", call_id: "c", server: "ida", tool: "decompile", args: "{}" },
    { ...base, seq: 2, type: "tool_call_finished", call_id: "c", ok: true, fallback: true, result: ["builtin"], duration_ms: 1500 },
    { ...base, seq: 3, type: "breaker_opened", server: "ida", fallback: true, reason: "socket closed" },
    { ...base, seq: 4, type: "from_the_future", whatever: 1 },
  ];
  for (const event of events) reducer.apply(event);
  const call = turns[0]!.blocks[0] as Extract<Block, { kind: "mcp" }>;
  assert.equal(call.status, "fallback");
  assert.equal(call.seconds, 1.5);
  assert.deepEqual(call.result, ["builtin"]);
  assert.ok(call.fallback);
  assert.deepEqual(sidecars, [["ida", false, "разомкнут · fallback"]]);

  reducer.fail("no worktree");
  assert.match((turns.at(-1)!.blocks.at(-1) as Extract<Block, { kind: "text" }>).text, /no worktree/);
});

test("real deepseek run: three nodes, each with a terminal and a diff, usage counted", () => {
  const { turns, usage, reducer } = setup();
  for (const event of fixture("stream-model")) reducer.apply(event);
  assert.equal(turns.length, 1);
  const blocks = turns[0]!.blocks;
  assert.deepEqual(kinds(blocks), ["task", "delegation", "delegation", "delegation"]);
  for (const block of blocks.slice(1) as DelegationBlock[]) {
    assert.equal(block.status, "done");
    assert.deepEqual(kinds(block.blocks), ["terminal", "diff"]);
  }
  assert.equal(usage.length, 3);
  assert.equal(turns[0]!.meta?.model, "deepseek-v4.1-flash");
  assert.ok((turns[0]!.meta?.tokensIn ?? 0) > 0);
});
