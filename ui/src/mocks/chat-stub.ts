// stand-in for `harness chat --events` in a browser tab (no sidecar): the same events and commands as docs/UI_EVENTS.md section 7,
// scripted by what the message says. never loaded inside the app. imports only types, so scripts/chat.test.ts runs it in node.
//   "вопрос" or "?"   the agent asks a question and waits for the answer
//   "сжать"           a compaction: the plaque asks for the summary model first
//   "задач"           a longer run: todo list, a background job, a checkpoint, a memory note, colored command output
//   "агент"           two or three sub-agents in parallel (agent_run), one of them fails
//   anything else     a short answer with a file excerpt, and the memory chip

import type { ChatCore, ChatCoreOptions } from "../lib/chatProtocol";
import type { StreamEvent } from "../lib/events";
import type { ContextReportData, RunMode } from "../lib/uiTypes";

// 0 in tests: no waiting
let pace = 1;
export const setPace = (p: number): void => void (pace = p);

const FILES = ["src/harness/cli.py", "src/harness/tools/loop.py", "src/harness/tools/store.py", "docs/CONTEXT.md", "README.md", "ui/src/Root.svelte", "tests/test_tools_loop.py"];

// what a model answer with markdown looks like, used by the "markdown" prompt
const MARKDOWN_DEMO = [
  "## Что поменял",
  "",
  "Починил подсчёт контекста, теперь **резерв** вычитается из окна до порога, а не после. Подробности в [docs/CONTEXT.md](docs/CONTEXT.md), формат описан на [spec.commonmark.org](https://spec.commonmark.org).",
  "",
  "1. `tools/context.py`: порог от `window - reserve`",
  "2. `tools/compact.py`: резюме не режет пару вызов и результат",
  "   - вложенный пункт с *курсивом*",
  "",
  "- [x] тесты ядра",
  "- [ ] живой прогон на модели",
  "",
  "```python",
  "def threshold(window: int, reserve: int) -> int:",
  "    # порог считается от окна без резерва",
  "    return max(0, window - reserve) * 3 // 4",
  "```",
  "",
  "| модель | окно | порог |",
  "|---|---:|---:|",
  "| deepseek-v4.1-flash-1017 | 128 000 | 90 000 |",
  "| gemini-3.5-flash-lite | 1 000 000 | 744 000 |",
  "",
  "> сырой html не исполняется: <script>alert(1)</script>",
].join("\n");
const ESC = "\u001b";
const WINDOW = 128000;

export function startChatMock(options: ChatCoreOptions): ChatCore {
  let seq = 0;
  let stopped = false;
  let closed = false;
  let mode: RunMode = options.mode;
  let used = 4200;
  let spent = 0;
  const waiters = new Map<string, (value: unknown) => void>();
  const ev = (type: string, fields: Record<string, unknown> = {}): StreamEvent => ({ v: 1, seq: ++seq, ts: new Date().toISOString(), type, ...fields });
  const emit = (type: string, fields?: Record<string, unknown>) => {
    if (!closed) options.onEvent(ev(type, fields));
  };
  const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms * pace));
  const wait = (key: string) => new Promise<unknown>((resolve) => waiters.set(key, resolve));
  const settle = (key: string, value: unknown) => {
    const resolve = waiters.get(key);
    waiters.delete(key);
    resolve?.(value);
  };

  const report = (): ContextReportData => ({
    window: WINDOW, used_estimate: used, measured_last_request: Math.round(used * 0.97), free: Math.max(0, WINDOW - used - 16000), reserve: 16000, compact_at: WINDOW - 16000,
    deferred_mcp_tokens: 469200,
    segments: [
      { name: "system prompt", tokens: 900, detail: "" },
      { name: "tools", tokens: 5100, detail: "31 tools" },
      { name: "mcp tools", tokens: 420, detail: "3 tools" },
      { name: "skills", tokens: 310, detail: "4 listed" },
      { name: "memory", tokens: 180, detail: "3 entries" },
      { name: "messages", tokens: Math.max(0, used - 6910), detail: "12 messages" },
    ],
    usage: { chat: { input: 24300 + spent * 3, output: 1500 + spent, calls: 8 }, compaction: { input: 1600, output: 935, calls: 2 } },
  });

  let call = 0;
  // agentId set: the call belongs to a sub-agent, as the core tags it
  async function tool(name: string, args: string, result: string[], ms = 350, ok = true, agentId?: string) {
    const id = `call${++call}`;
    const tag = agentId ? { agent_id: agentId } : {};
    emit("tool_call_started", { call_id: id, server: "builtin", tool: name, args, ...tag });
    await sleep(ms);
    emit("tool_call_finished", { call_id: id, server: "builtin", tool: name, ok, fallback: false, error: ok ? "" : "ошибка", result, duration_ms: ms, ...tag });
  }

  // one sub-agent: started, a few calls of its own, finished; the parent's agent_run row comes first as the core emits it
  async function agent(id: string, description: string, kind: "explore" | "general", steps: [string, string, string[]][], fail = "") {
    const parentCall = `call${++call}`;
    emit("tool_call_started", { call_id: parentCall, server: "builtin", tool: "agent_run", args: JSON.stringify({ description, kind }) });
    emit("agent_started", { agent_id: id, description, kind, model: "isocode-auto" });
    const started = Date.now();
    for (const [name, args, result] of steps) {
      if (stopped) break;
      await tool(name, args, result, 450, true, id);
    }
    const seconds = Math.round((Date.now() - started) / 100) / 10;
    emit("usage", { input: 1800, output: 240, model: "isocode-auto", kind: "agent", window: WINDOW, used, agent_id: id });
    emit("agent_finished", {
      agent_id: id, ok: !fail, summary: fail ? "" : `Готово: ${description.toLowerCase()}`, tool_calls: steps.length, tokens: 2040, tokens_in: 1800, tokens_out: 240, seconds, error: fail,
    });
    emit("tool_call_finished", { call_id: parentCall, server: "builtin", tool: "agent_run", ok: !fail, fallback: false, error: fail, result: [], duration_ms: Math.round(seconds * 1000) });
  }

  async function turn(text: string) {
    stopped = false;
    const started = Date.now();
    emit("turn_started", { text });
    const lower = text.toLowerCase();
    await sleep(500);
    try {
      if (lower.includes("markdown") || lower.includes("разметк")) {
        // a rich answer, text_delta carries a whole block (docs/UI_EVENTS.md section 7), see lib/markdown.ts
        emit("text_delta", { text: MARKDOWN_DEMO, final: true });
      } else if (lower.includes("сжать") || lower.includes("compact")) {
        emit("text_delta", { text: "Сожму историю: старые сообщения превратятся в краткое резюме.", final: false });
        emit("compact_choice_requested", { provider: "isocode", current: "isocode-auto", models: ["isocode-auto", "qwen3.8-flash", "deepseek-v4.1-flash", "gemini-3.8-flash"] });
        const choice = (await wait("compact_choice")) as { model: string | null };
        await sleep(900);
        const before = used;
        used = Math.round(used * 0.32);
        emit("compaction", { auto: false, before, after: used, model: `isocode/${choice.model ?? "isocode-auto"}` });
        emit("text_delta", { text: "Готово, контекст сжат.", final: true });
      } else if (lower.includes("агент") || lower.includes("agent")) {
        emit("text_delta", { text: "Запускаю три независимые разведки параллельно.", final: false });
        await Promise.all([
          agent("a1", "Где считается контекст", "explore", [
            ["grep", '{"pattern": "compact_at"}', ["src/harness/tools/context.py:28:7e1  def compact_at(self)"]],
            ["read_file", '{"path": "src/harness/tools/context.py"}', ["context.py (113 lines)"]],
          ]),
          agent("a2", "Тесты чата", "explore", [["glob", '{"pattern": "tests/test_tools_*.py"}', ["tests/test_tools_loop.py", "tests/test_tools_events.py"]]]),
          agent("a3", "Проверить конфиг", "general", [["read_file", '{"path": "config.yaml"}', ["нет файла"]]], "step limit reached (20) without a final answer"),
        ]);
        emit("text_delta", { text: "Две разведки вернули отчёты, третья упёрлась в лимит шагов. По отчётам: порог считается в `tools/context.py`.", final: true });
      } else if (lower.includes("вопрос") || lower.includes("?")) {
        emit("text_delta", { text: "Прежде чем менять код, уточню один момент.", final: false });
        emit("ask_requested", {
          id: "q1",
          questions: [{ id: "db", prompt: "Какую базу использовать для сессий?", options: [
            { value: "sqlite", label: "SQLite", description: "один файл, без отдельного сервера" },
            { value: "postgres", label: "PostgreSQL", description: "нужен сервер, зато параллельная запись" },
          ], allow_other: true }],
        });
        const answers = (await wait("ask:q1")) as Record<string, string> | null;
        await tool("read_file", '{"path": "src/harness/db.py"}', ["db.py (82 lines)", "1:a3f  \"\"\"sqlite bootstrap\"\"\""]);
        emit("text_delta", { text: answers ? `Беру «${answers["db"] ?? "свой вариант"}», вношу изменения.` : "Вы пропустили вопрос, выберу сам: SQLite.", final: true });
      } else if (lower.includes("задач")) {
        emit("memory_used", { entries: [
          { id: "p1", scope: "project", source: "user_said", text: "Тесты запускаются командой pytest -q", quote: "тесты гоняем через pytest -q" },
          { id: "g1", scope: "global", source: "inferred", text: "Предпочитает короткие ответы", quote: "" },
        ] });
        emit("todo", { items: [{ content: "Найти, где считается контекст", status: "in_progress" }, { content: "Поправить порог compact", status: "pending" }, { content: "Прогнать тесты", status: "pending" }] });
        await tool("grep", '{"pattern": "compact_at"}', ["src/harness/tools/context.py:28:7e1  def compact_at(self)"]);
        emit("checkpoint_saved", { checkpoint: "cp3", files: 12 });
        emit("todo", { items: [{ content: "Найти, где считается контекст", status: "completed" }, { content: "Поправить порог compact", status: "in_progress" }, { content: "Прогнать тесты", status: "pending" }] });
        await tool("edit_file", '{"path": "src/harness/tools/context.py"}', ["edited src/harness/tools/context.py"]);
        emit("job_started", { job: "job1", ref: "out#4", cmd: "pytest -q tests/test_tools_loop.py" });
        for (const line of ["..........", `${ESC}[32m17 passed${ESC}[0m in 0.21s`]) {
          await sleep(500);
          emit("job_output", { job: "job1", text: line + "\n" });
        }
        emit("job_finished", { job: "job1", code: 0, killed: false, seconds: 2 });
        emit("snippet", { kind: "terminal", title: "Тесты после правки", source: "out#4", sha: "", numbers: [1, 2], lines: ["..........", `${ESC}[32m17 passed${ESC}[0m in 0.21s`], truncated: false });
        emit("memory_saved", { id: "p2", scope: "project", source: "inferred", text: "Порог compact считается в tools/context.py", quote: "", chat: "" });
        emit("todo", { items: [{ content: "Найти, где считается контекст", status: "completed" }, { content: "Поправить порог compact", status: "completed" }, { content: "Прогнать тесты", status: "completed" }] });
        emit("text_delta", { text: "Порог compact теперь считается от окна минус резерв. Тесты проходят.", final: true });
      } else {
        emit("memory_used", { entries: [{ id: "p1", scope: "project", source: "user_said", text: "Тесты запускаются командой pytest -q", quote: "тесты гоняем через pytest -q" }] });
        await tool("read_file", '{"path": "src/harness/tools/store.py", "lines": "1-40"}', ["store.py (180 lines)"]);
        await tool("grep", '{"pattern": "def stub"}', ["src/harness/tools/store.py:112:b80  def stub(self, ref: str) -> str:"]);
        emit("snippet", {
          kind: "file:excerpt", title: "Заглушка вывода", source: "src/harness/tools/store.py", sha: "9f2c", truncated: false,
          numbers: [112, 113, 114, 115], lines: ["    def stub(self, ref: str) -> str:", "        # what the model keeps in context instead of the output", "        entry = self.get(ref)", "        cmd = entry.cmd"],
        });
        emit("text_delta", { text: "Заглушка вывода собирается в `OutputStore.stub`: модель видит команду, код возврата и размер, а сам вывод лежит в хранилище.", final: true });
      }
    } catch {
      // a stop frees every wait with an empty answer, the turn ends below
    }
    spent += 320;
    used += 1900;
    emit("usage", { input: used, output: 320, model: "isocode-auto", kind: "chat", window: WINDOW, used });
    emit("turn_finished", { status: stopped ? "stopped" : "ok", error: "", seconds: Math.round((Date.now() - started) / 100) / 10, tokens_in: used, tokens_out: 320, model: "isocode-auto" });
    emit("context", { report: report() });
  }

  const slash = () => emit("slash", { items: [
    { kind: "skill", name: "skill:review", description: "Проверить изменения: риски, тесты, секреты", tokens: 240, disabled: false },
    { kind: "skill", name: "skill:answer-style", description: "Как оформлять итоговый ответ", tokens: 90, disabled: false },
    { kind: "command", name: "fix", description: "Найти и починить баг по описанию" },
    { kind: "builtin", name: "context", description: "show what fills the context window" },
    { kind: "builtin", name: "compact", description: "summarize the older messages" },
    { kind: "builtin", name: "compact-model", description: "choose the model that writes the summary" },
    { kind: "builtin", name: "skills", description: "list the skills" },
  ] });

  const boot = (async () => {
    await sleep(250);
    emit("chat_started", { chat: "chat:3a91c0de", mode, tools: "native", provider: options.provider || "isocode", model: options.model || "isocode-auto", window: WINDOW, history: true, mcp: 1, skills: 2 });
    slash();
    emit("context", { report: report() });
  })();
  void boot;

  return {
    send: (text) => void turn(text),
    answer: (id, answers) => settle(`ask:${id}`, answers),
    compact: () => void turn("сжать историю"),
    compactChoice: (_provider, model) => settle("compact_choice", { model }),
    context: () => emit("context", { report: report() }),
    slash,
    files: (query) => {
      const q = query.toLowerCase();
      emit("files", { query, items: FILES.filter((f) => f.toLowerCase().includes(q)).slice(0, 8).map((path) => ({ path, kind: "file", bytes: 2000 + path.length * 91 })) });
    },
    stop: () => {
      stopped = true;
      for (const key of [...waiters.keys()]) settle(key, null);
    },
    setMode: (next) => {
      mode = next;
      emit("mode_changed", { mode });
    },
    async close() {
      closed = true;
    },
    finished: Promise.resolve(),
  };
}
