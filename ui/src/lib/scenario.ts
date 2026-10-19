// scripted demo run of one task, used until the chat is wired to the sidecar event stream.
// it drives the same blocks the real stream will produce, so the visuals can be judged now.

import type { MarkState } from "../components/ui/AgentMark.svelte";
import type { Block, ChoiceBlock, DiffBlock, PlanBlock, StepState, TermLine, TerminalBlock, TextBlock, ThinkingBlock, VerdictBlock } from "./chat";

export interface ScenarioApi {
  user(text: string): void;
  agent(): void;
  add<T extends Block>(block: T): T;
  mark(state: MarkState, phase: number): void;
  finish(): void;
  sleep(ms: number): Promise<void>;
  cancelled(): boolean;
  pick(block: ChoiceBlock): Promise<string>;
  confirmMerge(block: VerdictBlock): Promise<void>;
  merged(): void;
  tokens(input: number, output: number): void;
}

let seq = 0;
const id = (p: string) => `${p}-${++seq}`;

const ms = (n: number) => n;

function setStep(plan: PlanBlock, index: number, state: StepState) {
  const step = plan.steps[index];
  if (step) step.state = state;
}

async function typeText(api: ScenarioApi, text: string, speed = 38) {
  const block = api.add<TextBlock>({ id: id("t"), kind: "text", text: "", streaming: true });
  for (const word of text.split(" ")) {
    if (api.cancelled()) return;
    block.text += (block.text ? " " : "") + word;
    api.tokens(0, 3);
    await api.sleep(speed + Math.random() * 30);
  }
  block.streaming = false;
}

async function think(api: ScenarioApi, lines: string[]) {
  const block = api.add<ThinkingBlock>({ id: id("k"), kind: "thinking", lines: [], active: true, seconds: 0 });
  const started = performance.now();
  for (const line of lines) {
    if (api.cancelled()) return;
    await api.sleep(ms(850));
    block.lines.push(line);
    api.tokens(60, 140);
    block.seconds = Math.round((performance.now() - started) / 1000);
  }
  await api.sleep(ms(500));
  block.seconds = Math.max(1, Math.round((performance.now() - started) / 1000));
  block.active = false;
}

async function run(api: ScenarioApi, command: string, cwd: string, output: TermLine[], exitCode: number, delay = 220) {
  const block = api.add<TerminalBlock>({ id: id("x"), kind: "terminal", command, lines: [], status: "running", seconds: 0, exitCode: null, cwd });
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

export async function runScenario(api: ScenarioApi): Promise<void> {
  api.user("Добавь обновление access-токена в auth и покрой тестами");
  api.tokens(1380, 0);
  api.agent();

  api.mark("thinking", 0);
  await think(api, [
    "Ищу, где сейчас проверяется срок жизни токена.",
    "В `auth/session.py` проверка идёт до refresh — отсюда гонка при параллельных запросах.",
    "Не хватает решения про истёкший refresh-токен. Спрошу один раз.",
  ]);
  if (api.cancelled()) return;
  await typeText(api, "Прежде чем менять код, уточню один момент.");

  const choice = api.add<ChoiceBlock>({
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

  api.mark("thinking", 1);
  await typeText(api, `Принято: ${label}. Составляю план и открываю изолированную ветку.`);

  const plan = api.add<PlanBlock>({
    id: id("p"),
    kind: "plan",
    steps: [
      { text: "Изучить auth/session.py и точки вызова", state: "active" },
      { text: "Вынести refresh в одну атомарную функцию", state: "pending" },
      { text: "Написать тесты на гонку и истёкший refresh", state: "pending" },
      { text: "Прогнать набор в песочнице", state: "pending" },
    ],
  });

  api.mark("reading", 1);
  await run(api, 'rg -n "refresh|expires_at" src/auth', "/work/task-014", [
    { kind: "dim", text: "src/auth/session.py" },
    { kind: "out", text: "41:    if token.expires_at < now():" },
    { kind: "out", text: "42:        token = self.refresh(token)" },
    { kind: "dim", text: "src/auth/client.py" },
    { kind: "out", text: "88:    resp = self._send(req, token)" },
    { kind: "out", text: "89:    if resp.status == 401: self.refresh(token)" },
    { kind: "dim", text: "найдено 4 совпадения в 3 файлах" },
  ], 0);
  if (api.cancelled()) return;
  setStep(plan, 0, "done");
  setStep(plan, 1, "active");

  api.mark("running", 1);
  await run(api, "git worktree add task/014-token-refresh", "/work", [
    { kind: "dim", text: "Preparing worktree (new branch 'task/014-token-refresh')" },
    { kind: "ok", text: "HEAD is now at f4583be feat: connect dashboard to task state" },
  ], 0, 320);
  await typeText(api, "Переписываю `refresh` под один захват блокировки и добавляю тесты.");
  setStep(plan, 1, "done");
  setStep(plan, 2, "active");
  if (api.cancelled()) return;

  await run(api, "pytest tests/auth -q", "/work/task-014", [
    { kind: "dim", text: "collected 9 items" },
    { kind: "out", text: "tests/auth/test_session.py ......." },
    { kind: "err", text: "tests/auth/test_refresh.py .F" },
    { kind: "err", text: "FAILED test_refresh.py::test_concurrent_refresh" },
    { kind: "err", text: "  AssertionError: refresh called 2 times, expected 1" },
    { kind: "warn", text: "1 failed, 8 passed in 1.84s" },
  ], 1, 260);
  if (api.cancelled()) return;

  api.mark("thinking", 1);
  await typeText(api, "Один тест падает: вторая корутина не видит обновлённый токен. Проверяю токен повторно уже внутри блокировки.");
  api.mark("running", 1);
  await run(api, "pytest tests/auth -q", "/work/task-014", [
    { kind: "dim", text: "collected 9 items" },
    { kind: "out", text: "tests/auth/test_session.py ......." },
    { kind: "out", text: "tests/auth/test_refresh.py .." },
    { kind: "ok", text: "9 passed in 1.62s" },
  ], 0, 240);
  if (api.cancelled()) return;
  setStep(plan, 2, "done");
  setStep(plan, 3, "done");

  api.add<DiffBlock>({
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
  await api.sleep(700);

  api.mark("reviewing", 2);
  await typeText(api, "Передаю изменения ревьюеру.");
  const verdict = api.add<VerdictBlock>({
    id: id("v"),
    kind: "verdict",
    verdict: "pending",
    merge: "idle",
    checks: [
      { label: "Тесты", detail: "9 из 9", state: "pending" },
      { label: "Поиск секретов", detail: "0 находок", state: "pending" },
      { label: "Границы ветки", detail: "только src/auth, tests/auth", state: "pending" },
      { label: "Семантический обзор", detail: "риск гонок снят", state: "pending" },
    ],
  });
  for (const check of verdict.checks) {
    if (api.cancelled()) return;
    check.state = "running";
    await api.sleep(ms(950));
    check.state = "ok";
  }
  await api.sleep(300);
  verdict.verdict = "approved";
  api.mark("waiting", 2);

  await api.confirmMerge(verdict);
  if (api.cancelled()) return;
  api.mark("merging", 3);
  verdict.merge = "merging";
  await api.sleep(2600);
  verdict.merge = "merged";
  api.merged();
  api.mark("done", 4);
  api.finish();
}
