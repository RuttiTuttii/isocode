// scripted demo run, used until the chat is wired to the orchestrator event stream (docs/UI_EVENTS.md).
// it plays the real shape of a run: the orchestrator talks to the user, creates a task, delegates to a worker
// and a reviewer, the worker calls MCP tools, recovers from a malformed model answer and from a failing test.

import type { MarkState } from "./marks";
import type {
  Block,
  ChoiceBlock,
  DelegationBlock,
  DiffBlock,
  McpBlock,
  PlanBlock,
  RepairBlock,
  StepState,
  TaskBlock,
  TermLine,
  TerminalBlock,
  TextBlock,
  ThinkingBlock,
  VerdictBlock,
} from "./chat";

export interface ScenarioApi {
  user(text: string): void;
  agent(): void;
  // the live agent turn's top-level block list
  list(): Block[];
  mark(state: MarkState, phase: number): void;
  finish(): void;
  sleep(ms: number): Promise<void>;
  cancelled(): boolean;
  pick(block: ChoiceBlock): Promise<string>;
  confirmMerge(block: VerdictBlock): Promise<void>;
  tokens(input: number, output: number): void;
}

let seq = 0;
const id = (p: string) => `${p}-${++seq}`;

// push into a (reactive) list and get the reactive proxy back so later mutations render
function put<T extends Block>(list: Block[], block: T): T {
  list.push(block);
  return list[list.length - 1] as T;
}

function setStep(plan: PlanBlock, index: number, state: StepState) {
  const step = plan.steps[index];
  if (step) step.state = state;
}

async function typeText(api: ScenarioApi, list: Block[], text: string, speed = 38) {
  const block = put<TextBlock>(list, { id: id("t"), kind: "text", text: "", streaming: true });
  for (const word of text.split(" ")) {
    if (api.cancelled()) return;
    block.text += (block.text ? " " : "") + word;
    api.tokens(0, 3);
    await api.sleep(speed + Math.random() * 30);
  }
  block.streaming = false;
}

async function think(api: ScenarioApi, list: Block[], lines: string[]) {
  const block = put<ThinkingBlock>(list, { id: id("k"), kind: "thinking", lines: [], active: true, seconds: 0 });
  const started = performance.now();
  for (const line of lines) {
    if (api.cancelled()) return;
    await api.sleep(850);
    block.lines.push(line);
    api.tokens(60, 140);
    block.seconds = Math.round((performance.now() - started) / 1000);
  }
  await api.sleep(450);
  block.seconds = Math.max(1, Math.round((performance.now() - started) / 1000));
  block.active = false;
}

async function run(api: ScenarioApi, list: Block[], command: string, cwd: string, output: TermLine[], exitCode: number, delay = 220) {
  const block = put<TerminalBlock>(list, { id: id("x"), kind: "terminal", command, lines: [], status: "running", seconds: 0, exitCode: null, cwd });
  const started = performance.now();
  for (const line of output) {
    if (api.cancelled()) return block;
    await api.sleep(delay + Math.random() * 160);
    block.lines.push(line);
    api.tokens(45, 0);
    block.seconds = (performance.now() - started) / 1000;
  }
  await api.sleep(300);
  block.seconds = (performance.now() - started) / 1000;
  block.exitCode = exitCode;
  block.status = exitCode === 0 ? "ok" : "error";
  return block;
}

async function mcp(api: ScenarioApi, list: Block[], server: string, tool: string, args: string, result: string[], ms = 1500) {
  const block = put<McpBlock>(list, { id: id("m"), kind: "mcp", server, tool, args, status: "calling", seconds: 0, result: [] });
  const started = performance.now();
  await api.sleep(ms);
  block.result = result;
  block.seconds = (performance.now() - started) / 1000;
  block.status = "ok";
  api.tokens(380, 40);
  return block;
}

function delegate(list: Block[], agent: DelegationBlock["agent"], title: string, brief: string): DelegationBlock {
  return put<DelegationBlock>(list, {
    id: id("d"),
    kind: "delegation",
    agent,
    title,
    brief,
    state: "thinking",
    status: "running",
    startedAt: performance.now(),
    seconds: 0,
    notes: [],
    blocks: [],
  });
}

function closeDelegation(d: DelegationBlock) {
  d.seconds = Math.max(1, Math.round((performance.now() - d.startedAt) / 1000));
  d.state = "done";
  d.status = "done";
}

export async function runScenario(api: ScenarioApi): Promise<void> {
  api.user("Добавь обновление access-токена в auth и покрой тестами");
  api.tokens(1380, 0);
  api.agent();
  const root = api.list();

  // 1. the orchestrator reads the request and decides it needs one clarification
  api.mark("thinking", 0);
  await think(api, root, [
    "Задача затрагивает auth и тесты, нужна отдельная ветка и исполнитель.",
    "Не хватает решения про истёкший refresh-токен. Спрошу один раз.",
  ]);
  if (api.cancelled()) return;
  await typeText(api, root, "Прежде чем создавать задачу, уточню один момент.");

  const choice = put<ChoiceBlock>(root, {
    id: id("c"),
    kind: "choice",
    question: "Что делать, если refresh-токен тоже истёк?",
    step: 1,
    total: 3,
    picked: null,
    options: [
      { id: "logout", label: "Завершить сессию", hint: "очистить токены и вернуть пользователя на экран входа" },
      { id: "retry", label: "Повторить запрос один раз", hint: "после повторной аутентификации, без потери данных формы" },
      { id: "prompt", label: "Показать диалог входа", hint: "не прерывая текущий экран" },
    ],
  });
  api.mark("waiting", 0);
  api.tokens(220, 90);
  const picked = await api.pick(choice);
  if (api.cancelled()) return;
  const label = choice.options.find((o) => o.id === picked)?.label.toLowerCase() ?? "";

  // 2. the orchestrator creates the task and delegates
  api.mark("thinking", 1);
  await typeText(api, root, `Принято: ${label}. Создаю задачу и передаю исполнителю.`);
  const task = put<TaskBlock>(root, { id: id("tk"), kind: "task", taskId: "014", title: "Обновление токена в auth", branch: "task/014-token-refresh", phase: 1 });
  api.mark("idle", 1);
  await api.sleep(700);

  const worker = delegate(root, "worker", "Исполнитель", "Реализовать атомарный refresh и покрыть тестами");
  const wl = worker.blocks;
  await think(api, wl, ["Сначала посмотрю, кто вызывает refresh.", "План: найти вызовы, переписать под блокировку, добавить тесты."]);
  if (api.cancelled()) return;

  const plan = put<PlanBlock>(wl, {
    id: id("p"),
    kind: "plan",
    steps: [
      { text: "Изучить auth/session.py и точки вызова", state: "active" },
      { text: "Вынести refresh в одну атомарную функцию", state: "pending" },
      { text: "Написать тесты на гонку и истёкший refresh", state: "pending" },
      { text: "Прогнать набор в песочнице", state: "pending" },
    ],
  });

  worker.state = "calling";
  await mcp(api, wl, "graphify", "query_graph", "callers of Session.refresh", ["Session.refresh  ←  client._send (auth/client.py:89)", "Session.refresh  ←  Session.ensure_token (auth/session.py:42)", "2 вызова, 3 файла в области влияния"]);
  if (api.cancelled()) return;

  worker.state = "reading";
  await run(api, wl, 'rg -n "refresh|expires_at" src/auth', "/work/task-014", [
    { kind: "dim", text: "src/auth/session.py" },
    { kind: "out", text: "41:    if token.expires_at < now():" },
    { kind: "out", text: "42:        token = self.refresh(token)" },
    { kind: "dim", text: "src/auth/client.py" },
    { kind: "out", text: "89:    if resp.status == 401: self.refresh(token)" },
  ], 0);
  if (api.cancelled()) return;
  setStep(plan, 0, "done");
  setStep(plan, 1, "active");

  // 3. the model answers with broken JSON: recoverable, the harness asks it to fix the format
  worker.state = "thinking";
  const repair = put<RepairBlock>(wl, { id: id("r"), kind: "repair", reason: "invalid json", detail: "Expecting ',' delimiter: line 9 column 3", attempt: 2, max: 3, status: "fixing" });
  api.tokens(900, 600);
  await api.sleep(2300);
  if (api.cancelled()) return;
  repair.status = "fixed";
  await api.sleep(700);

  worker.state = "running";
  await run(api, wl, "git worktree add task/014-token-refresh", "/work", [
    { kind: "dim", text: "Preparing worktree (new branch 'task/014-token-refresh')" },
    { kind: "ok", text: "HEAD is now at f4583be feat: connect dashboard to task state" },
  ], 0, 320);
  await typeText(api, wl, "Переписываю `refresh` под один захват блокировки и добавляю тесты.");
  setStep(plan, 1, "done");
  setStep(plan, 2, "active");
  if (api.cancelled()) return;

  await run(api, wl, "pytest tests/auth -q", "/work/task-014", [
    { kind: "dim", text: "collected 9 items" },
    { kind: "out", text: "tests/auth/test_session.py ......." },
    { kind: "err", text: "tests/auth/test_refresh.py .F" },
    { kind: "err", text: "FAILED test_refresh.py::test_concurrent_refresh" },
    { kind: "err", text: "  AssertionError: refresh called 2 times, expected 1" },
    { kind: "warn", text: "1 failed, 8 passed in 1.84s" },
  ], 1, 260);
  if (api.cancelled()) return;

  worker.state = "thinking";
  await typeText(api, wl, "Один тест падает: вторая корутина не видит обновлённый токен. Проверяю токен повторно уже внутри блокировки.");
  worker.state = "running";
  await run(api, wl, "pytest tests/auth -q", "/work/task-014", [
    { kind: "dim", text: "collected 9 items" },
    { kind: "out", text: "tests/auth/test_session.py ......." },
    { kind: "out", text: "tests/auth/test_refresh.py .." },
    { kind: "ok", text: "9 passed in 1.62s" },
  ], 0, 240);
  if (api.cancelled()) return;
  setStep(plan, 2, "done");
  setStep(plan, 3, "done");

  put<DiffBlock>(wl, {
    id: id("d"),
    kind: "diff",
    branch: "task/014-token-refresh",
    files: [
      {
        path: "src/auth/session.py",
        add: 18,
        del: 6,
        lines: [
          { kind: "ctx", text: "    async def ensure_token(self):" },
          { kind: "del", text: "        if token.expires_at < now():" },
          { kind: "del", text: "            token = self.refresh(token)" },
          { kind: "add", text: "        async with self._lock:" },
          { kind: "add", text: "            token = self._current" },
          { kind: "add", text: "            if token.expires_at < now():" },
          { kind: "add", text: "                token = await self._refresh_once(token)" },
          { kind: "ctx", text: "        return token" },
        ],
      },
      {
        path: "tests/auth/test_refresh.py",
        add: 34,
        del: 0,
        lines: [
          { kind: "add", text: "async def test_concurrent_refresh(session):" },
          { kind: "add", text: "    await asyncio.gather(*[session.ensure_token() for _ in range(8)])" },
          { kind: "add", text: "    assert session.refresh_calls == 1" },
        ],
      },
    ],
  });
  await api.sleep(600);
  closeDelegation(worker);
  task.phase = 2;

  // 4. review
  api.mark("thinking", 2);
  await typeText(api, root, "Исполнитель закончил: 9 тестов из 9. Передаю ревьюеру.");
  api.mark("idle", 2);
  const reviewer = delegate(root, "reviewer", "Ревьюер", "Проверить ветку task/014 против main");
  reviewer.state = "calling";
  await mcp(api, reviewer.blocks, "graphify", "diff_graph", "main..task/014-token-refresh", ["новых зависимостей: 0", "изменённые узлы: Session.ensure_token, Session._refresh_once", "циклов не появилось"], 1700);
  if (api.cancelled()) return;
  reviewer.state = "reviewing";
  await api.sleep(1800);
  closeDelegation(reviewer);

  const verdict = put<VerdictBlock>(root, {
    id: id("v"),
    kind: "verdict",
    verdict: "pending",
    merge: "idle",
    checks: [
      { label: "Тесты", detail: "9 из 9", state: "pending" },
      { label: "Поиск секретов", detail: "0 находок", state: "pending" },
      { label: "Границы ветки", detail: "только src/auth, tests/auth", state: "pending" },
      { label: "Граф зависимостей", detail: "циклов нет", state: "pending" },
    ],
  });
  api.mark("reviewing", 2);
  for (const check of verdict.checks) {
    if (api.cancelled()) return;
    check.state = "running";
    await api.sleep(750);
    check.state = "ok";
  }
  await api.sleep(250);
  verdict.verdict = "approved";
  api.mark("waiting", 2);

  // 5. the human decides
  await api.confirmMerge(verdict);
  if (api.cancelled()) return;
  api.mark("merging", 3);
  verdict.merge = "merging";
  task.phase = 3;
  await api.sleep(2600);
  verdict.merge = "merged";
  task.phase = 4;
  api.mark("done", 4);
  await typeText(api, root, "Ветка слита в `main`, песочница удалена. Задача 014 закрыта.");
  api.finish();
}
