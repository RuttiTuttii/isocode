<script lang="ts">
  // main screen. you talk to the orchestrator only; it creates tasks, delegates to subagents, calls MCP tools
  // and brings you the decisions. blocks come from the core's event stream (lib/events.ts, docs/UI_EVENTS.md);
  // the scripted scenario survives as a demo behind #/?demo
  import { onMount, tick } from "svelte";
  import { preferences } from "../lib/theme.svelte";
  import { runScenario, type ScenarioApi } from "../lib/scenario";
  import { createReducer, type ChatHost, type EventReducer } from "../lib/events";
  import { inTauri, readConfig, startRun, type CoreRun } from "../lib/live";
  import { runPrMerge } from "../lib/api";
  import type { AgentTurn, Block, ChoiceBlock, DelegationBlock, Inspectable, TaskBlock, Turn, TurnMeta, VerdictBlock } from "../lib/chat";
  import { markStates, type MarkState } from "../lib/marks";
  import { efforts, formatMultiplier, resolveOffline } from "../lib/models";
  import { modelStore } from "../lib/models.svelte";
  import AgentMark from "./ui/AgentMark.svelte";
  import MarkTile from "./ui/MarkTile.svelte";
  import Odometer from "./ui/Odometer.svelte";
  import StatusPill from "./ui/StatusPill.svelte";
  import BlockList from "./chat/BlockList.svelte";
  import Composer from "./chat/Composer.svelte";
  import CommandPalette from "./search/CommandPalette.svelte";
  import SearchIcon from "./search/Icon.svelte";
  import TaskFilters from "./search/TaskFilters.svelte";
  import SortMenu from "./search/SortMenu.svelte";
  import type { TaskSort } from "../lib/uiTypes";
  import TaskList from "./search/TaskList.svelte";
  import { activeCount, emptyFilters, filterTasks, sortTasks, parseFilters, parseRecent, pushRecent, type Corpus, type Filters, type ItemRef, type SearchItem, type TaskEntry, type TaskStatus } from "../lib/search";
  import { corpusFromTurns, findBlock } from "../lib/searchCorpus";
  import { localSource, withDebug } from "../lib/searchSource";
  import UpdateBar from "./UpdateBar.svelte";
  import ProjectState from "./projects/ProjectState.svelte";
  import ProjectSwitcher from "./projects/ProjectSwitcher.svelte";
  import ProjectsLayer from "./projects/ProjectsLayer.svelte";
  import { projects, projectUi } from "../lib/projectStore.svelte";
  import { account } from "../lib/account.svelte";
  import { startChatCore, type ChatCore } from "../lib/chatCore";
  import { createChatReducer, type ChatReducer, type CompactChoiceRequest } from "../lib/chatReducer";
  import { chatPrefs } from "../lib/chatPrefs.svelte";
  import { actOnFile, type FileAction } from "../lib/filesApi";
  import type { ContextReportData, MentionItem, RunMode, SlashItem } from "../lib/uiTypes";
  import CompactPlaque from "./context/CompactPlaque.svelte";
  import TurnActions from "./chat/TurnActions.svelte";
  import Chip from "./kit/Chip.svelte";
  import { answerMarkdown, lastUserText } from "../lib/turnActions";
  import AttachChips from "./chat/composer/AttachChips.svelte";
  import { toSent, type Attached } from "../lib/attachments";
  import { escapeStopsTurn } from "../lib/escape";

  let turns = $state<Turn[]>([]);
  let mark = $state<MarkState>("idle");
  let running = $state(false);
  let selected = $state<Inspectable | null>(null);
  let scroller = $state<HTMLDivElement>();
  let content = $state<HTMLDivElement>();
  let atBottom = $state(true);
  let runId = 0;
  let uid = 0;
  let effort = $state(1);
  // real counters tick on every chunk, the shown ones catch up in batches so the wheels roll in calm steps
  let tokIn = 0;
  let tokOut = 0;
  let tokWeighted = 0;
  let shownIn = $state(0);
  let shownOut = $state(0);
  let shownWeighted = $state(0);
  let contextUsed = $state(24_000);
  let turnStart = { at: 0, tin: 0, tout: 0, tweighted: 0 };
  let pickResolve: ((id: string) => void) | null = null;
  let mergeResolve: (() => void) | null = null;

  const config = readConfig();
  // the lists and the choice of the model belong to the open project's config; the run below is started with that choice
  modelStore.use(config.root);
  if (config.root) void modelStore.ensure();
  // offline (template stubs) only when no provider is active, unless the address forces it
  const offlineNow = $derived(resolveOffline(config.offline, modelStore.hasActive === null ? null : modelStore.hasActive ? 1 : 0));
  const demo = config.mode === "demo";
  // chat needs a project whose folder exists; the scripted demo does not
  const usable = $derived(demo || (!!projects.current && projects.current.available));
  const projectName = $derived(projects.current?.name ?? "isocode");
  const projectBranch = $derived(projects.current?.branch || "main");
  // a browser tab has no sidecar: without ?replay the live source has nothing to talk to
  // no task in the address: the window is a free chat with the agent (harness chat --events), in a browser tab with a scripted stub
  const freeChat = !demo && config.mode === "live" && !config.task;
  const unavailable = false;
  let core: CoreRun | null = null;
  let reducer: EventReducer | null = null;

  const demoTasks = [
    { id: "task-014", title: "Обновление токена в auth", meta: "task/014-token-refresh" },
    { id: "task-013", title: "Экспорт журнала событий", meta: "слито · вчера" },
    { id: "task-012", title: "Лимит параллельных субагентов", meta: "слито · 2 дня назад" },
  ];

  // MCP sidecars behind circuit breakers (MANIFESTO): a broken tool never takes the core down
  let sidecars = $state([
    { name: "graphify", note: "замкнут", ok: true },
    { name: "gost-standardizer", note: "замкнут", ok: true },
    { name: "ida-pro-mcp", note: demo ? "разомкнут · fallback" : "замкнут", ok: !demo },
  ]);

  const currentAgent = (): AgentTurn => {
    const last = turns[turns.length - 1];
    if (!last || last.role !== "agent") throw new Error("no agent turn");
    return last;
  };

  // subagent rows derive from the live turn: a delegation says who works and what it is doing
  function delegations(blocks: Block[]): DelegationBlock[] {
    return blocks.filter((b): b is DelegationBlock => b.kind === "delegation");
  }
  const lastTurn = $derived(turns[turns.length - 1]);
  // the task card of this conversation, if the core has created one
  const taskBlock = $derived.by(() => {
    for (const turn of turns) {
      if (turn.role !== "agent") continue;
      const found = turn.blocks.find((b): b is TaskBlock => b.kind === "task");
      if (found) return found;
    }
    return undefined;
  });
  const tasks = $derived(
    demo ? demoTasks : taskBlock ? [{ id: taskBlock.taskId, title: taskBlock.title, meta: taskBlock.branch }] : []
  );
  const liveDelegations = $derived(lastTurn?.role === "agent" ? delegations(lastTurn.blocks) : []);
  const waitingOnYou = $derived(lastTurn?.role === "agent" && lastTurn.blocks.some((b) => b.kind === "choice" && b.picked === null));
  function agentState(agent: DelegationBlock["agent"]): MarkState {
    if (agent === "clarifier") return waitingOnYou ? "waiting" : "idle";
    const found = [...liveDelegations].reverse().find((d) => d.agent === agent);
    return found ? found.state : "idle";
  }
  const roster = $derived([
    { id: "orchestrator", name: "Оркестратор", state: mark },
    { id: "clarifier", name: "Уточнитель", state: agentState("clarifier") },
    { id: "worker", name: "Исполнитель", state: agentState("worker") },
    { id: "reviewer", name: "Ревьюер", state: agentState("reviewer") },
  ]);
  const stateLabel = (s: MarkState) => markStates.find((m) => m.id === s)?.label ?? s;

  // what the status pill shows: the working subagent if there is one, otherwise the orchestrator itself
  const activeDelegation = $derived([...liveDelegations].reverse().find((d) => d.status === "running"));
  const pillState = $derived<MarkState>(activeDelegation ? activeDelegation.state : mark);
  const pillDetail = $derived(activeDelegation ? (activeDelegation.agent === "worker" ? "исполнитель" : activeDelegation.agent === "reviewer" ? "ревьюер" : "уточнитель") : "");
  const merged = $derived(mark === "done");

  // the live turn already shows its status in the stream, so the header pill only appears when you are away from it
  const showPill = $derived(!atBottom || turns.length === 0);

  // a status stays on screen long enough to be read and for its animation to play, even when the real step was instant
  const DWELL = 900;
  let markAt = 0;
  let markTimer: ReturnType<typeof setTimeout> | undefined;
  function showMark(next: MarkState, immediate = false) {
    clearTimeout(markTimer);
    const apply = () => {
      mark = next;
      markAt = performance.now();
    };
    const wait = immediate ? 0 : Math.max(0, markAt + DWELL - performance.now());
    if (wait === 0) apply();
    else markTimer = setTimeout(apply, wait);
  }

  function addTokens(input: number, output: number, weighted?: number, multiplier?: number) {
    tokIn += input;
    tokOut += output;
    const raw = input + output;
    const weight = multiplier ?? modelStore.currentMultiplier ?? 1;
    tokWeighted += weighted ?? (raw > 0 ? Math.max(Math.ceil(raw * weight), 1) : 0);
    contextUsed += input + output;
  }

  function beginTurn() {
    turnStart = { at: performance.now(), tin: tokIn, tout: tokOut, tweighted: tokWeighted };
  }

  function endTurn(turn: AgentTurn) {
    turn.live = false;
    turn.meta = {
      seconds: Math.max(1, Math.round((performance.now() - turnStart.at) / 1000)),
      tokensIn: tokIn - turnStart.tin,
      tokensOut: tokOut - turnStart.tout,
      tokensWeighted: tokWeighted - turnStart.tweighted,
      model: offlineNow ? "офлайн-режим" : (modelStore.effective?.model ?? ""),
    };
  }

  // closes an agent turn: the core's own numbers beat the ui's stopwatch
  function finishTurn(turn: AgentTurn, meta?: Partial<TurnMeta>) {
    endTurn(turn);
    if (turn.meta && meta) {
      if (meta.seconds !== undefined) turn.meta.seconds = Math.max(1, Math.round(meta.seconds));
      if (meta.tokensIn !== undefined) turn.meta.tokensIn = meta.tokensIn;
      if (meta.tokensOut !== undefined) turn.meta.tokensOut = meta.tokensOut;
      if (meta.tokensWeighted !== undefined) turn.meta.tokensWeighted = meta.tokensWeighted;
      if (meta.model) turn.meta.model = meta.model === "offline" ? "офлайн-режим" : meta.model;
    }
  }

  function makeApi(myRun: number): ScenarioApi {
    return {
      user: (text) => {
        beginTurn();
        turns.push({ id: `u${++uid}`, role: "user", text });
      },
      agent: () => void turns.push({ id: `a${++uid}`, role: "agent", live: true, blocks: [] }),
      list: () => currentAgent().blocks,
      mark: (state) => showMark(state),
      finish: () => {
        endTurn(currentAgent());
        running = false;
      },
      tokens: addTokens,
      sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
      cancelled: () => myRun !== runId,
      pick: (block: ChoiceBlock) =>
        new Promise((resolve) => {
          pickResolve = (id) => {
            block.picked = id;
            resolve(id);
          };
        }),
      confirmMerge: (_block: VerdictBlock) =>
        new Promise((resolve) => {
          mergeResolve = () => resolve();
        }),
    };
  }

  // the reducer in lib/events.ts writes into the same turn list the scenario used
  function makeHost(): ChatHost {
    return {
      live: () => {
        const last = turns[turns.length - 1];
        return last?.role === "agent" && last.live;
      },
      agent: () => {
        beginTurn();
        turns.push({ id: `a${++uid}`, role: "agent", live: true, blocks: [] });
      },
      list: () => currentAgent().blocks,
      mark: (state) => showMark(state),
      usage: (input, output, used, weighted, multiplier) => {
        tokIn += input;
        tokOut += output;
        const raw = input + output;
        const weight = multiplier ?? modelStore.currentMultiplier ?? 1;
        tokWeighted += weighted ?? (raw > 0 ? Math.max(Math.ceil(raw * weight), 1) : 0);
        contextUsed = used ?? contextUsed + input + output;
      },
      finish: (meta?: Partial<TurnMeta>) => finishTurn(currentAgent(), meta),
      now: () => performance.now(),
      sidecar: (name, ok, note) => {
        const car = sidecars.find((c) => c.name === name || c.name.startsWith(name));
        if (car) {
          car.ok = ok;
          car.note = note;
        }
      },
    };
  }

  async function startLive(myRun: number) {
    const host = makeHost();
    reducer = createReducer(host);
    const sinks = { onEvent: (event: Parameters<EventReducer["apply"]>[0]) => myRun === runId && reducer?.apply(event), onFailure: (message: string) => myRun === runId && reducer?.fail(message) };
    // the choice of the picker reaches the core here; only the saved config is awaited, never the network lists
    const choice = await modelStore.runChoice();
    if (myRun !== runId) return;
    core = startRun({ ...config, offline: resolveOffline(config.offline, choice.activeCount), provider: choice.provider, model: choice.model }, sinks);
    await core.finished;
    if (myRun !== runId) return;
    core = null;
    running = false;
  }

  async function start() {
    runId += 1;
    core?.stop();
    core = null;
    reducer = null;
    chatTurn = null;
    turns = [];
    selected = null;
    showMark("idle", true);
    atBottom = true;
    tokIn = 0;
    tokOut = 0;
    tokWeighted = 0;
    contextUsed = 24_000;
    if (demo) {
      running = true;
      await runScenario(makeApi(runId));
    } else if (freeChat) {
      running = false;
      void chatCore?.close();
      chatCore = null;
      chatReducer = createChatReducer(chatHost());
      // started up front: the palettes and the ring need the core's answers before the first message
      void openChat();
    } else if (unavailable) {
      running = false;
      beginTurn();
      turns.push({ id: `a${++uid}`, role: "agent", live: true, blocks: [{ id: `t${++uid}`, kind: "text", text: !inTauri() ? "Ядро доступно только в настольном приложении. В браузере откройте `#/?replay=offline` для записи реального запуска или `#/?demo` для сценария." : "Задача не выбрана. Укажите её в адресе: `#/?task=<id>&root=<путь к проекту>`, задача должна пройти `harness clarify` и `harness gitbus checkout`.", streaming: false }] });
      endTurn(currentAgent());
      // a note about the app, not an answer of a model
      currentAgent().meta!.model = "";
    } else {
      running = true;
      await startLive(runId);
    }
  }

  async function liveMerge() {
    const card = reducer?.verdict();
    if (!card || card.merge !== "idle") return;
    card.merge = "merging";
    showMark("merging", true);
    if (config.mode === "live") {
      const result = await runPrMerge(config.root, config.task);
      if (!result.ok) {
        card.merge = "idle";
        showMark("waiting", true);
        turns.push({ id: `a${++uid}`, role: "agent", live: false, blocks: [{ id: `t${++uid}`, kind: "text", text: `Слияние не выполнено: ${result.error}`, streaming: false }] });
        return;
      }
    } else {
      await new Promise((resolve) => setTimeout(resolve, 1500));
    }
    reducer?.apply({ v: 1, seq: 0, ts: null, type: "task_phase", phase: "merged" });
  }

  function onmerge() {
    if (demo) mergeResolve?.();
    else void liveMerge();
  }

  // a clarifying question from the core waits for an answer; the answer path back into the core comes with the orchestrator
  function onpick(id: string) {
    if (demo) return pickResolve?.(id);
    const last = turns[turns.length - 1];
    const open = last?.role === "agent" ? last.blocks.find((b): b is ChoiceBlock => b.kind === "choice" && b.picked === null) : undefined;
    if (open) open.picked = id;
  }

  function stop() {
    runId += 1;
    core?.stop();
    chatCore?.stop();
    core = null;
    running = false;
    showMark("idle", true);
    // the open chat turn can sit before queued messages, so it is not always the last one
    const last = chatTurn ?? turns[turns.length - 1];
    chatTurn = null;
    if (last?.role === "agent") {
      endTurn(last);
      const walk = (blocks: Block[]) => {
        for (const block of blocks) {
          if (block.kind === "thinking") block.active = false;
          if (block.kind === "terminal" && block.status === "running") block.status = "error";
          if (block.kind === "text") block.streaming = false;
          if (block.kind === "mcp" && block.status === "calling") block.status = "error";
          if (block.kind === "repair" && block.status === "fixing") block.status = "failed";
          if (block.kind === "delegation") {
            if (block.status === "running") {
              block.status = "stopped";
              block.state = "idle";
              block.seconds = Math.round((performance.now() - block.startedAt) / 1000);
            }
            walk(block.blocks);
          }
        }
      };
      walk(last.blocks);
    }
  }

  // esc stops the running turn like the stop button; a palette or dialog that took the key keeps it
  // the last message of the person goes again as a new message, once the core is free
  const retryText = $derived(lastUserText(turns));
  function retry() {
    if (retryText && !running) void sendChat(retryText);
  }

  function onEscape(e: KeyboardEvent) {
    const modalOpen = !!document.querySelector("[aria-modal='true']");
    if (escapeStopsTurn({ key: e.key, running, handled: e.defaultPrevented, modalOpen, composing: e.isComposing })) stop();
  }

  // ---- free chat: one `harness chat --events` process per window, started on the first message
  let chatCore: ChatCore | null = null;
  let chatReducer: ChatReducer | null = null;
  // the agent turn the core is writing into now, null between turns
  let chatTurn: AgentTurn | null = null;
  let slashItems = $state<SlashItem[]>([]);
  let mentionItems = $state<MentionItem[]>([]);
  let report = $state<ContextReportData | null>(null);
  let compacting = $state(false);
  let plaque = $state<{ models: string[]; current: string; provider: string } | null>(null);
  let chatMode = $state<RunMode>(chatPrefs.value.mode);
  // what the core says about code mode: the indicator in the composer follows this, not the setting
  let codeModeOn = $state(chatPrefs.value.codeMode);

  function chatHost() {
    const base = makeHost();
    return {
      ...base,
      // the open agent turn is held apart from the list: a queued message can already sit after it
      live: () => chatTurn !== null,
      agent: () => {
        beginTurn();
        turns.push({ id: `a${++uid}`, role: "agent", live: true, blocks: [] });
        chatTurn = turns[turns.length - 1] as AgentTurn;
      },
      list: () => {
        if (!chatTurn) throw new Error("no agent turn");
        return chatTurn.blocks;
      },
      finish: (meta?: Partial<TurnMeta>) => {
        const turn = chatTurn;
        chatTurn = null;
        if (turn) finishTurn(turn, meta);
        running = false;
        showMark("idle", true);
        chatCore?.context();
      },
      // the core started the turn of a queued message: it no longer waits, and the core works again
      turnStarted: (userId: string | null) => {
        const user = turns.find((t) => t.id === userId);
        if (user?.role === "user") user.queued = false;
        running = true;
      },
      // a file named with @ in the message that started the running turn
      attached: (userId: string | null, path: string) => {
        const user = turns.find((t) => t.id === userId);
        if (user?.role === "user") user.files = [...(user.files ?? []), path];
      },
      started: (info: { mode: RunMode; codeMode: boolean }) => {
        chatMode = info.mode;
        syncCodeMode(info.codeMode);
        chatCore?.slash();
        chatCore?.context();
      },
      slash: (items: SlashItem[]) => (slashItems = items),
      files: (_query: string, items: MentionItem[]) => (mentionItems = items),
      context: (r: ContextReportData) => {
        report = r;
        contextUsed = r.used_estimate;
        compacting = false;
      },
      compactChoice: (req: CompactChoiceRequest) =>
        (plaque = { provider: req.provider, current: req.current, models: req.models.map((m) => `${req.provider}/${m}`) }),
      mode: (m: RunMode) => (chatMode = m),
      codeMode: (on: boolean) => syncCodeMode(on),
    };
  }

  // the core is the truth: when it cannot do code mode (a sandbox without a channel) the setting goes back to off
  function syncCodeMode(on: boolean) {
    codeModeOn = on;
    if (chatPrefs.value.codeMode !== on) chatPrefs.set({ codeMode: on });
  }

  // the switch in settings reaches a running chat at once
  $effect(() => {
    const want = chatPrefs.value.codeMode;
    if (chatCore && want !== codeModeOn) chatCore.setCodeMode(want);
  });

  // a file link, a snippet button or a file card: the core opens it, a refusal comes back as a toast
  async function openFile(action: FileAction, path: string): Promise<void> {
    const root = projects.current?.path ?? config.root ?? ".";
    const result = await actOnFile(action, root, path);
    if (!result.ok) projectUi.showToast(result.error);
  }

  async function openChat(): Promise<ChatCore> {
    if (chatCore) return chatCore;
    const choice = await modelStore.runChoice();
    const { mode, window, autoCompact, history, maxAgents, codeMode } = chatPrefs.value;
    const core = await startChatCore({
      root: projects.current?.path ?? config.root ?? ".", mode, provider: choice.provider, model: choice.model,
      multiplier: modelStore.currentMultiplier, effort: efforts[effort]?.id,
      flags: { window, autoCompact, history, maxAgents, codeMode },
      onEvent: (event) => chatReducer?.apply(event),
      onFailure: (message) => {
        chatReducer?.fail(message);
        running = false;
        showMark("idle", true);
      },
    });
    chatCore = core;
    void core.finished.then(() => {
      if (chatCore === core) chatCore = null;
      running = false;
    });
    return core;
  }

  async function sendChat(text: string, files: Attached[] = []) {
    atBottom = true;
    chatReducer ??= createChatReducer(chatHost());
    const id = `u${++uid}`;
    // a message sent while the core still works waits in its queue: the reducer knows that
    const queued = chatReducer.sent(id);
    if (!queued) beginTurn();
    running = true;
    showMark("thinking", true);
    turns.push({ id, role: "user", text, attachments: files.length ? toSent(files) : undefined, queued });
    // a picture is counted like the core counts it: a fixed guess
    addTokens(Math.ceil(text.length / 3) + files.filter((f) => f.kind === "image").length * 1000, 0);
    const core = await openChat();
    core.send(text, files, efforts[effort]?.id);
  }

  let composer = $state<Composer>();
  let dropping = $state(false);
  // files dragged anywhere over the chat go to the composer
  function dragOver(event: DragEvent) {
    if (!freeChat || !event.dataTransfer?.types.includes("Files")) return;
    event.preventDefault();
    dropping = true;
  }
  function dropFiles(event: DragEvent) {
    dropping = false;
    if (!freeChat || !event.dataTransfer?.files.length) return;
    event.preventDefault();
    void composer?.addFiles([...event.dataTransfer.files]);
  }

  function answerAsk(id: string, answers: Record<string, string> | null) {
    chatCore?.answer(id, answers);
    chatReducer?.answered(id, answers);
  }

  function setMode(mode: RunMode) {
    chatPrefs.set({ mode });
    chatMode = mode;
    chatCore?.setMode(mode);
  }

  function compactNow(focus: string) {
    compacting = true;
    chatCore?.compact(focus || undefined);
    setTimeout(() => chatCore?.context(), 3000);
  }

  async function choosePlaque(model: string | null) {
    const current = plaque;
    plaque = null;
    if (!current || !chatCore) return;
    if (model) {
      await chatPrefs.setCompactModel(model);
      const at = model.indexOf("/");
      chatCore.compactChoice(model.slice(0, at), model.slice(at + 1));
    } else {
      if (model === "") await chatPrefs.setCompactModel("");
      chatCore.compactChoice(null, null);
    }
  }

  async function send(text: string, files: Attached[] = []) {
    if (freeChat) return sendChat(text, files);
    const myRun = ++runId;
    beginTurn();
    turns.push({ id: `u${++uid}`, role: "user", text });
    addTokens(Math.ceil(text.length / 3) + 600, 0);
    turns.push({ id: `a${++uid}`, role: "agent", live: true, blocks: [] });
    running = true;
    atBottom = true;
    showMark("thinking", true);
    const turn = currentAgent();
    turn.blocks.push({ id: `t${++uid}`, kind: "thinking", lines: [], active: true, seconds: 0 });
    await new Promise((r) => setTimeout(r, 1100));
    if (myRun !== runId) return;
    const think = turn.blocks.find((b) => b.kind === "thinking");
    if (think) {
      think.lines.push("Это демонстрационный экран: сообщение пока не уходит в ядро.");
      think.seconds = 1;
      think.active = false;
    }
    turn.blocks.push({ id: `t${++uid}`, kind: "text", text: "Здесь появится ответ оркестратора. Запустите задачу слева, чтобы увидеть полный цикл.", streaming: false });
    addTokens(120, 260);
    endTurn(turn);
    showMark("idle", true);
    running = false;
  }

  // keep the newest content in view while you are at the bottom
  onMount(() => {
    void start();
    const tick = setInterval(() => {
      shownIn = tokIn;
      shownOut = tokOut;
      shownWeighted = tokWeighted;
    }, 450);
    const observer = new ResizeObserver(() => {
      if (atBottom && scroller) scroller.scrollTo({ top: scroller.scrollHeight, behavior: "smooth" });
    });
    if (content) observer.observe(content);
    window.addEventListener("keydown", onEscape);
    return () => {
      runId += 1;
      void chatCore?.close();
      clearInterval(tick);
      clearTimeout(markTimer);
      observer.disconnect();
      window.removeEventListener("keydown", onEscape);
    };
  });

  function onscroll() {
    if (!scroller) return;
    atBottom = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
  }

  function jump() {
    atBottom = true;
    scroller?.scrollTo({ top: scroller.scrollHeight, behavior: "smooth" });
  }

  // ---- search and task filters (components/search, lib/search.ts). palette on cmd+k / ctrl+k from anywhere
  const filterKey = `harness.filters.${config.root}`;
  const recentKey = `harness.search.recent.${config.root}`;
  const readStore = (key: string): unknown => {
    try {
      return JSON.parse(localStorage.getItem(key) ?? "null");
    } catch {
      return null;
    }
  };
  const writeStore = (key: string, value: unknown) => {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      // storage can be unavailable, the filters then just do not outlive the window
    }
  };
  let filters = $state<Filters>(parseFilters(readStore(filterKey)));
  let recent = $state<ItemRef[]>(parseRecent(readStore(recentKey)));
  let paletteOpen = $state(false);
  let paletteNow = $state(0);
  let restoreFocus: HTMLElement | null = null;
  let activeTaskId = $state("");
  let flashTurn = $state("");
  let navNote = $state("");
  // a browser tab has no other tasks: the stand-in history of mocks/search-stub.ts fills the list and the palette
  let stub = $state<Corpus | null>(null);
  if (!inTauri()) void import("../mocks/search-stub").then((m) => (stub = m.stubCorpus(Date.now())));
  const loadedAt = Date.now();
  const firstSeen = new Map<string, number>();
  const mac = typeof navigator !== "undefined" && /mac|iphone|ipad/i.test(navigator.platform || navigator.userAgent);

  $effect(() => writeStore(filterKey, filters));

  // the status of the open task follows its phase; the older ones in the list come from the demo
  const phaseStatus = $derived<TaskStatus>(merged || (taskBlock?.phase ?? 0) >= 4 ? "merged" : mark === "error" ? "failed" : (taskBlock?.phase ?? 0) >= 2 ? "review" : "running");
  const taskEntries = $derived.by((): TaskEntry[] => {
    const own = tasks.map((t, i): TaskEntry => ({
      id: t.id,
      title: t.title,
      branch: i === 0 && taskBlock ? taskBlock.branch : demo ? (i === 0 ? t.meta : `task/${t.id}`) : t.meta,
      status: i === 0 ? phaseStatus : "merged",
      role: i === 0 && (activeDelegation?.agent === "reviewer" || phaseStatus === "review") ? "reviewer" : "worker",
      createdAt: i === 0 ? loadedAt : loadedAt - i * 86_400_000,
    }));
    return [...own, ...(stub?.tasks ?? []).filter((t) => !own.some((o) => o.id === t.id))];
  });
  const filtersOn = $derived(activeCount(filters) > 0);
  let taskSort = $state<TaskSort>({ key: "period", dir: "desc" });
  const visibleTasks = $derived(sortTasks(filtersOn ? filterTasks(taskEntries, filters, Date.now()) : taskEntries, taskSort));
  const corpus = $derived.by((): Corpus => {
    const id = tasks[0]?.id ?? "dialog";
    const live = corpusFromTurns(turns, id, Date.now(), firstSeen);
    // the open task speaks for itself, the stand-in history only adds the others
    const others = <T extends { taskId: string }>(list: T[] | undefined) => (list ?? []).filter((x) => x.taskId !== id);
    return {
      tasks: taskEntries,
      messages: [...live.messages, ...others(stub?.messages)],
      files: [...live.files, ...others(stub?.files)],
      commands: [...live.commands, ...others(stub?.commands)],
    };
  });
  const searchSource = withDebug(localSource(() => corpus));

  function openPalette() {
    restoreFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    paletteNow = Date.now();
    paletteOpen = true;
  }
  function closePalette() {
    paletteOpen = false;
    void tick().then(() => restoreFocus?.focus());
  }
  function onwindowkey(e: KeyboardEvent) {
    if (!(e.metaKey || e.ctrlKey) || e.altKey || e.shiftKey || (e.key.toLowerCase() !== "k" && e.code !== "KeyK")) return;
    e.preventDefault();
    if (paletteOpen) closePalette();
    else openPalette();
  }

  function flash(anchor: string) {
    const el = scroller?.querySelector<HTMLElement>(`[data-turn="${CSS.escape(anchor)}"]`);
    if (!el) return;
    el.scrollIntoView({ block: "center", behavior: preferences.motion === "off" ? "auto" : "smooth" });
    flashTurn = anchor;
    setTimeout(() => flashTurn === anchor && (flashTurn = ""), 1400);
  }

  // takes the workspace to where a result lives: the reply in the chat, the file or the command in the side panel
  async function goTo(item: SearchItem) {
    activeTaskId = item.task.id;
    const loaded = item.task.id === (tasks[0]?.id ?? "dialog");
    const anchor = item.target.anchor ?? "";
    const block = item.target.view === "changes" || item.target.view === "terminal" ? findBlock(turns, anchor) : null;
    if (!loaded || (item.kind !== "task" && !block && !scroller?.querySelector(`[data-turn="${CSS.escape(anchor)}"]`))) {
      navNote = `«${item.task.title}»: в браузерном режиме открыть можно только загруженный диалог, остальное записано для примера`;
      setTimeout(() => (navNote = ""), 5000);
      return;
    }
    navNote = "";
    if (block) {
      selected = block;
      await tick();
      if (block.kind === "diff") document.querySelector(`.panel [data-path="${CSS.escape(item.title)}"]`)?.scrollIntoView({ block: "start" });
    } else if (item.kind === "task") {
      atBottom = false;
      scroller?.scrollTo({ top: 0, behavior: "smooth" });
    } else flash(anchor);
  }

  function openResult(item: SearchItem, keepOpen: boolean) {
    recent = pushRecent(recent, { kind: item.kind, id: item.id });
    writeStore(recentKey, recent);
    if (!keepOpen) closePalette();
    void goTo(item);
  }

  function openTask(task: TaskEntry) {
    openResult({ id: task.id, kind: "task", title: task.title, match: [], snippet_match: [], match_in: "title", task: { id: task.id, title: task.title, branch: task.branch, status: task.status }, at: new Date(task.createdAt).toISOString(), target: { task_id: task.id, view: "dialog" } }, true);
  }

  const detailsOpen = $derived(selected !== null);
</script>

<svelte:window onkeydown={onwindowkey} />

<div class="app" class:with-panel={detailsOpen} inert={paletteOpen || projectUi.dialog}>
  <aside class="side">
    <a class="brand" href="#/">isocode<span>/</span></a>
    <ProjectSwitcher />
    <button class="new m-press" disabled={!usable} onclick={() => void start()}>
      <svg viewBox="0 0 16 16"><path d="M8 3v10M3 8h10" /></svg> Новая задача
    </button>
    <button class="find m-press" type="button" onclick={openPalette} aria-keyshortcuts="Meta+K Control+K">
      <SearchIcon name="search" size="0.9rem" />Поиск
      <span class="kbds" aria-hidden="true"><span class="sx-kbd">{mac ? "⌘" : "Ctrl"}</span><span class="sx-kbd">K</span></span>
    </button>

    {#if !usable}
      <p class="side-empty">{projects.current ? "Задачи этого проекта сохранены, но запускать их нельзя, пока папка не найдена." : "Задачи появятся, когда будет проект."}</p>
    {/if}
    <div class="scroll-side" hidden={!usable}>
      <p class="t-label group">диалог</p>
      <button class="row active">
        <MarkTile state="idle" size={30} still />
        <span class="rcopy"><b>Оркестратор</b><small>проект {projectName} · {projectBranch}</small></span>
      </button>

      <div class="sortrow"><SortMenu value={taskSort} onchange={(next) => (taskSort = next)} /></div>
      <TaskFilters bind:filters total={taskEntries.length} found={visibleTasks.length} />
      <TaskList
        tasks={visibleTasks} total={taskEntries.length} {filters} filtered={filtersOn} activeId={activeTaskId || (tasks[0]?.id ?? "")}
        onopen={openTask} onwiden={() => (filters = { ...filters, period: "all" })} onreset={() => (filters = emptyFilters())}
      />
      {#if navNote}<p class="navnote" role="status">{navNote}</p>{/if}

      <p class="t-label group">агенты</p>
      <ul class="list compact">
        {#each roster as agent (agent.id)}
          <li class="arow">
            <AgentMark state={agent.state} size={20} still />
            <span>{agent.name}</span>
            <small>{agent.state === "idle" ? "свободен" : stateLabel(agent.state)}</small>
          </li>
        {/each}
      </ul>

      <p class="t-label group">инструменты mcp</p>
      <ul class="list compact">
        {#each sidecars as car (car.name)}
          <li class="arow">
            <i class="led" class:off={!car.ok}></i>
            <span>{car.name}</span>
            <small>{car.note}</small>
          </li>
        {/each}
      </ul>
    </div>

    <div class="side-foot">
      {#if account.isAdmin}<a class="gear" href="#/admin">Администрирование</a>{/if}
      <a class="gear" href="#/settings" aria-keyshortcuts="Meta+, Control+,">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" /></svg>Настройки
        <span class="kbds" aria-hidden="true"><span class="sx-kbd">{mac ? "⌘" : "Ctrl"}</span><span class="sx-kbd">,</span></span>
      </a>
      <a class="ds" href="#/login">гость и квота</a>
      <a class="ds" href="#/setup">настройка</a>
      <UpdateBar />
      {#if import.meta.env.DEV}<a class="ds" href="#/design">дизайн-система</a>{/if}
    </div>
  </aside>

  <section class="main" class:dropping ondragover={dragOver} ondragleave={() => (dropping = false)} ondrop={dropFiles} role="presentation">
    {#if !usable}
      <ProjectState />
    {:else}
    <header class="top">
      <div class="title">
        <h1>Оркестратор</h1>
        <span class="sub" title="проект {projectName} · ветка {projectBranch}">проект <code>{projectName}</code> · ветка <code>{projectBranch}</code>{#if demo && turns.length} · задача 014{:else if taskBlock} · задача {taskBlock.taskId}{/if}</span>
      </div>
      <div class="head-right">
        <div class="usage" title="Токены в этой сессии">
          <span class="u"><svg viewBox="0 0 12 12"><path d="M6 10V2M2.5 5.5L6 2l3.5 3.5" /></svg><Odometer value={shownIn} label="входящих токенов" /></span>
          <span class="u"><svg viewBox="0 0 12 12"><path d="M6 2v8M2.5 6.5L6 10l3.5-3.5" /></svg><Odometer value={shownOut} label="исходящих токенов" /></span>
          {#if shownWeighted > 0 && shownWeighted !== shownIn + shownOut}
            <span class="u" title="Списано с учётом коэффициента модели {formatMultiplier(report?.cost_multiplier ?? modelStore.currentMultiplier ?? undefined)}">≈<Odometer value={shownWeighted} label="токенов с коэффициентом" /></span>
          {/if}
        </div>
        <div class="pillwrap" class:show={showPill}>
          <div class="pillinner"><StatusPill state={pillState} detail={pillDetail} /></div>
        </div>
      </div>
    </header>

    <div class="scroll" bind:this={scroller} {onscroll}>
      <div class="stream" bind:this={content}>
        {#each turns as turn, i (turn.id)}
          {#if turn.role === "user"}
            <div class="user m-rise" class:flash={flashTurn === turn.id} data-turn={turn.id}>
              <div class="usercol">
                {#if turn.text}<div class="bubble">{turn.text}</div>{/if}
                {#if turn.queued}<span class="queued">в очереди</span>{/if}
                {#if turn.files?.length}<div class="attached">{#each turn.files as f}<Chip icon="file">приложен файл {f}</Chip>{/each}</div>{/if}
                {#if turn.attachments?.length}<AttachChips items={turn.attachments} />{/if}
              </div>
            </div>
          {:else}
            <div class="agent m-fade" class:flash={flashTurn === turn.id} data-turn={turn.id}>
              <div class="avatar"><MarkTile state={turn.live ? mark : merged ? "done" : "idle"} size={38} /></div>
              <div class="blocks">
                <BlockList
                  blocks={turn.blocks} oninspect={(b) => (selected = b)} {onpick} {onmerge} onstop={stop}
                  onanswer={(id, a) => answerAsk(id, a)} onskip={(id) => answerAsk(id, null)}
                  onrestore={(cp) => void sendChat(`Восстанови чекпоинт ${cp}`)} onkill={(job) => void sendChat(`Останови фоновую задачу ${job}`)}
                  onopenfile={(p) => openFile("open", p)} onrevealfile={(p) => openFile("reveal", p)}
                  onmemory={() => (location.hash = "#/settings/memory")} />
                {#if turn.meta && !turn.live}
                  <footer class="meta m-fade">
                    <span>{turn.meta.seconds} с</span><i></i>
                    <span class="t-num">↑ {turn.meta.tokensIn.toLocaleString("ru-RU")}</span>
                    <span class="t-num">↓ {turn.meta.tokensOut.toLocaleString("ru-RU")}</span>
                    {#if turn.meta.tokensWeighted !== undefined && turn.meta.tokensWeighted !== turn.meta.tokensIn + turn.meta.tokensOut}
                      <span class="t-num" title="Списано с учётом коэффициента модели">≈ {turn.meta.tokensWeighted.toLocaleString("ru-RU")}</span>
                    {/if}{#if turn.meta.model}<i></i>
                    <span>{turn.meta.model}</span>{/if}
                    <span class="acts">
                      <TurnActions text={answerMarkdown(turn.blocks)} onretry={i === turns.length - 1 && freeChat && !running && retryText !== null ? retry : undefined} />
                    </span>
                  </footer>
                {/if}
              </div>
            </div>
          {/if}
        {/each}
      </div>
    </div>

    <button class="jump m-press" class:show={!atBottom} onclick={jump} aria-label="к концу диалога" tabindex={atBottom ? -1 : 0}>
      <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 3v9M4 8.5l4 4 4-4" /></svg>
      {#if running}<AgentMark state={pillState} size={18} /><span>идёт работа</span>{/if}
    </button>

    <div class="dock">
      <Composer
        bind:this={composer}
        busy={running} bind:effort {contextUsed} offline={offlineNow} onsend={(t, f) => void send(t, f)} onstop={stop}
        chat={freeChat ? { slash: slashItems, mentions: mentionItems, mode: chatMode, codeMode: codeModeOn, report, compacting, onmode: setMode, onfiles: (q) => void openChat().then((c) => c.files(q)), onreport: () => chatCore?.context(), oncompact: compactNow } : undefined} />
      <CompactPlaque open={plaque !== null} models={plaque?.models ?? []} current={plaque?.current ?? ""} onchoose={(m) => void choosePlaque(m)} />
    </div>
    {/if}
  </section>

  {#if selected}
    {@const item = selected}
    <aside class="panel m-slide-right">
      <header>
        <div><span class="t-label">подробности</span><h2>{item.kind === "terminal" ? "Команда" : item.kind === "mcp" ? "Вызов MCP" : "Изменения"}</h2></div>
        <button class="close m-press" onclick={() => (selected = null)} aria-label="закрыть"><svg viewBox="0 0 16 16"><path d="M4 4l8 8M12 4l-8 8" /></svg></button>
      </header>
      {#if item.kind === "terminal"}
        <dl>
          <dt>Команда</dt><dd><code>{item.command}</code></dd>
          <dt>Каталог</dt><dd><code>{item.cwd}</code></dd>
          <dt>Результат</dt><dd><span class="chip" class:bad={item.exitCode !== 0 && item.exitCode !== null}>{item.status === "running" ? "выполняется" : `exit ${item.exitCode}`}</span> · {item.seconds.toFixed(2)} с</dd>
          <dt>Песочница</dt>
          <dd class="env">
            <span>runtime <b>docker</b></span><span>сеть <b>выключена</b></span><span>монтирование <b>worktree · rw</b></span><span>секреты хоста <b>недоступны</b></span>
          </dd>
        </dl>
        <p class="t-label">полный вывод</p>
        <pre class="raw">{#each item.lines as line, i (i)}<span class={line.kind}>{line.text}
</span>{/each}</pre>
      {:else if item.kind === "mcp"}
        <dl>
          <dt>Сервер</dt><dd><code>{item.server}</code></dd>
          <dt>Инструмент</dt><dd><code>{item.tool}</code></dd>
          <dt>Аргументы</dt><dd><code>{item.args}</code></dd>
          <dt>Результат</dt><dd><span class="chip" class:bad={item.status === "error"}>{item.status === "calling" ? "вызов" : item.status}</span> · {item.seconds.toFixed(2)} с</dd>
          <dt>Связь</dt><dd class="env"><span>транспорт <b>MCP · stdio</b></span><span>предохранитель <b>замкнут</b></span><span>запись в checkout <b>запрещена</b></span></dd>
        </dl>
        <p class="t-label">ответ инструмента</p>
        <pre class="raw">{#each item.result as line, i (i)}<span class="out">{line}
</span>{/each}</pre>
      {:else}
        <dl>
          <dt>Ветка</dt><dd><code>{item.branch}</code></dd>
          <dt>Файлы</dt><dd>{item.files.length}</dd>
        </dl>
        {#each item.files as file (file.path)}
          <p class="t-label file" data-path={file.path}>{file.path}</p>
          <div class="hunk">
            {#each file.lines as line, j (j)}
              <div class="row-d {line.kind}"><span>{line.kind === "add" ? "+" : line.kind === "del" ? "−" : " "}</span><code>{line.text}</code></div>
            {/each}
          </div>
        {/each}
      {/if}
    </aside>
  {/if}
</div>

<ProjectsLayer />

{#if paletteOpen}
  <CommandPalette {corpus} {recent} source={searchSource} now={paletteNow} onopen={openResult} onclose={closePalette} />
{/if}

<style>
  .sortrow { display: flex; justify-content: flex-end; padding: 0 var(--space-3) var(--space-1); }
  .app { display: grid; grid-template-columns: var(--sidebar-w) minmax(0, 1fr); height: calc(100vh - var(--titlebar-h)); height: calc(100dvh - var(--titlebar-h)); background: var(--bg); }
  .app.with-panel { grid-template-columns: var(--sidebar-w) minmax(0, 1fr) var(--panel-w); }

  .side { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-5) var(--space-4) var(--space-4); background: var(--surface); border-right: 1px solid var(--border); min-height: 0; }
  .brand { color: var(--text); font-size: var(--fs-xl); font-weight: 700; letter-spacing: -0.07em; text-decoration: none; padding: 0 var(--space-2); }
  .brand span { color: var(--accent); }
  .new { display: flex; align-items: center; gap: var(--space-2); height: var(--control-h); padding: 0 var(--space-3); background: var(--surface-raised); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: 500; cursor: pointer; box-shadow: var(--shadow-1); transition: border-color var(--dur-fast) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-out); }
  .new:hover { border-color: var(--accent-strong); box-shadow: var(--shadow-2); }
  .new svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; }
  .find { display: flex; align-items: center; gap: var(--space-2); height: var(--control-h); padding: 0 var(--space-3); background: var(--surface-sunken); border: 1px solid var(--border); border-radius: var(--radius-sm); color: var(--text-muted); font-size: var(--fs-sm); cursor: pointer; }
  .find:hover { border-color: var(--border-strong); color: var(--text); }
  .find .kbds { margin-left: auto; display: inline-flex; gap: 2px; }
  .side-empty { margin: var(--space-1) 0 0; padding: var(--space-3); font-size: var(--fs-xs); color: var(--text-muted); border: 1px dashed var(--border); border-radius: var(--radius-md); }
  .scroll-side[hidden] { visibility: hidden; }
  .new:disabled { opacity: 0.55; cursor: not-allowed; box-shadow: none; }
  .new:disabled:hover { border-color: var(--border-strong); box-shadow: none; }
  .navnote { margin: var(--space-2); color: var(--text-muted); font-size: var(--fs-xs); }
  .user, .agent { border-radius: var(--radius-md); transition: background-color var(--dur-slower) var(--ease-standard); }
  .user.flash, .agent.flash { background: var(--accent-soft); }
  .scroll-side { flex: 1; min-height: 0; overflow: auto; display: flex; flex-direction: column; gap: 2px; }
  .group { margin: var(--space-4) var(--space-2) var(--space-1); }
  .list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; }
  .row { width: 100%; display: flex; align-items: center; gap: var(--space-3); padding: var(--space-2); background: none; border: 0; border-radius: var(--radius-sm); text-align: left; cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard); }
  .row:hover { background: var(--surface-sunken); }
  .row.active { background: var(--accent-soft); }
  .rcopy { display: flex; flex-direction: column; min-width: 0; }
  .rcopy b { font-size: var(--fs-sm); font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .rcopy small { color: var(--text-muted); font-size: var(--fs-2xs); font-family: var(--font-mono); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .compact { gap: 0; }
  .arow { display: grid; grid-template-columns: 22px 1fr auto; align-items: center; gap: var(--space-2); padding: 5px var(--space-2); font-size: var(--fs-sm); }
  .arow small { color: var(--text-faint); font-size: var(--fs-2xs); }
  .led { width: 8px; height: 8px; margin: 0 7px; border-radius: 50%; background: var(--mark-ok); }
  .led.off { background: var(--mark-warn); }
  .side-foot { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4) var(--space-2) 0; border-top: 1px solid var(--border); }
  .gear { display: flex; align-items: center; gap: var(--space-2); height: var(--control-h); padding: 0 var(--space-2); border-radius: var(--radius-sm); color: var(--text-muted); font-size: var(--fs-sm); text-decoration: none; }
  .gear:hover { color: var(--text); background: var(--surface-sunken); }
  .gear svg { width: 1rem; height: 1rem; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
  .gear .kbds { margin-left: auto; display: inline-flex; gap: 2px; }
  .ds { color: var(--text-muted); font-size: var(--fs-xs); text-decoration: none; }
  .ds:hover { color: var(--accent-text); }

  .main { position: relative; display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .top { display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); min-height: 76px; padding: var(--space-4) var(--space-6); border-bottom: 1px solid var(--border); }
  .title { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  h1 { margin: 0; font: 400 var(--fs-2xl) / 1.1 var(--font-display); letter-spacing: var(--tracking-tight); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .sub { color: var(--text-muted); font-size: var(--fs-xs); }
  .title .sub { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sub code { font: var(--fs-xs) var(--font-mono); color: var(--text); }
  .head-right { display: flex; align-items: center; gap: var(--space-3); flex: none; }
  .usage { display: flex; align-items: center; gap: var(--space-4); padding: 5px var(--space-4); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-pill); font-size: var(--fs-xs); box-shadow: var(--shadow-1); }
  .u { display: inline-flex; align-items: center; gap: 6px; color: var(--text); }
  .u svg { width: 12px; height: 12px; fill: none; stroke: var(--mark-accent); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
  /* the pill folds away smoothly instead of popping */
  .pillwrap { display: grid; grid-template-columns: 0fr; opacity: 0; transform: translateX(8px); transition: grid-template-columns var(--dur-slow) var(--ease-out), opacity var(--dur-base) var(--ease-standard), transform var(--dur-slow) var(--ease-out); }
  .pillwrap.show { grid-template-columns: 1fr; opacity: 1; transform: none; }
  .pillinner { min-width: 0; overflow: hidden; }

  .scroll { flex: 1; min-height: 0; overflow-y: auto; padding: var(--space-6) var(--space-6) var(--space-5); }
  .stream { max-width: var(--chat-max); margin: 0 auto; display: flex; flex-direction: column; gap: var(--space-6); }
  .main.dropping { outline: 2px dashed var(--accent-strong); outline-offset: -6px; }
  .user { display: flex; justify-content: flex-end; }
  .usercol { display: flex; flex-direction: column; align-items: flex-end; max-width: 80%; }
  .usercol .bubble { max-width: 100%; }
  .usercol :global(.chips) { justify-content: flex-end; margin-top: var(--space-2); }
  .attached { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; margin-top: var(--space-2); }
  .queued { margin-top: var(--space-1); font-size: var(--fs-2xs); color: var(--text-faint); }
  .bubble { max-width: 80%; padding: var(--space-3) var(--space-4); background: var(--text); color: var(--text-inverse); border-radius: var(--radius-lg) var(--radius-lg) var(--radius-xs) var(--radius-lg); box-shadow: var(--shadow-2); line-height: var(--lh-body); white-space: pre-wrap; overflow-wrap: anywhere; }
  .agent { display: grid; grid-template-columns: 38px minmax(0, 1fr); gap: var(--space-4); }
  .avatar { position: sticky; top: 0; align-self: start; }
  .blocks { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  .meta { display: flex; align-items: center; gap: var(--space-3); color: var(--text-faint); font-size: var(--fs-xs); }
  .acts { display: inline-flex; align-items: center; gap: var(--space-1); margin-left: auto; }
  .meta i { width: 3px; height: 3px; border-radius: 50%; background: var(--border-strong); }

  .jump { position: absolute; left: 50%; bottom: 128px; display: inline-flex; align-items: center; gap: var(--space-2); height: 36px; padding: 0 var(--space-3); background: var(--surface-raised); border: 1px solid var(--border-strong); border-radius: var(--radius-pill); box-shadow: var(--shadow-2); color: var(--text); font-size: var(--fs-xs); cursor: pointer; opacity: 0; visibility: hidden; transform: translate(-50%, 12px) scale(0.92); transition: opacity var(--dur-base) var(--ease-standard), transform var(--dur-slow) var(--ease-spring), visibility 0s linear var(--dur-slow), border-color var(--dur-fast) var(--ease-standard); z-index: var(--z-sticky); }
  .jump.show { opacity: 1; visibility: visible; transform: translate(-50%, 0); transition-delay: 0s; }
  .jump:hover { border-color: var(--accent-strong); }
  .jump svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }

  .dock { padding: 0 var(--space-6) var(--space-5); }
  .dock > :global(*) { max-width: var(--chat-max); margin: 0 auto; }

  .panel { display: flex; flex-direction: column; gap: var(--space-3); min-height: 0; overflow: auto; padding: var(--space-5); background: var(--surface); border-left: 1px solid var(--border); box-shadow: var(--shadow-3); }
  .panel header { display: flex; align-items: flex-start; justify-content: space-between; }
  h2 { margin: 6px 0 0; font: 400 var(--fs-xl) / 1 var(--font-display); }
  .close { display: grid; place-items: center; width: 30px; height: 30px; background: none; border: 1px solid var(--border-strong); border-radius: 50%; color: var(--text-muted); cursor: pointer; }
  .close:hover { color: var(--text); border-color: var(--accent-strong); }
  .close svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; }
  dl { display: grid; grid-template-columns: 96px 1fr; gap: var(--space-3) var(--space-3); margin: var(--space-3) 0; font-size: var(--fs-sm); }
  dt { color: var(--text-muted); }
  dd { margin: 0; min-width: 0; }
  dd code { font: var(--fs-xs) var(--font-mono); word-break: break-all; }
  .chip { padding: 2px 8px; border-radius: var(--radius-pill); background: var(--success-soft); color: var(--success); font: var(--fs-xs) var(--font-mono); }
  .chip.bad { background: var(--danger-soft); color: var(--danger); }
  .env { display: grid; gap: 4px; font-size: var(--fs-xs); color: var(--text-muted); }
  .env b { color: var(--text); font-weight: 500; margin-left: 4px; }
  .raw { margin: 0; padding: var(--space-4); background: var(--term-bg); color: var(--term-fg); border-radius: var(--radius-md); font: var(--fs-xs) / 1.65 var(--font-mono); overflow: auto; }
  .raw .dim { color: var(--term-dim); } .raw .ok { color: var(--term-ok); } .raw .err { color: var(--term-err); } .raw .warn { color: var(--term-warn); } .raw .info { color: var(--term-info); }
  .file { margin-top: var(--space-3); text-transform: none; letter-spacing: 0; font-family: var(--font-mono); }
  .hunk { border: 1px solid var(--border); border-radius: var(--radius-md); overflow: auto; font: var(--fs-xs) / 1.7 var(--font-mono); }
  .row-d { display: flex; white-space: pre; padding-right: var(--space-3); }
  .row-d span { width: 26px; text-align: center; flex: none; opacity: 0.7; }
  .row-d code { font: inherit; }
  .row-d.add { background: var(--diff-add-bg); color: var(--diff-add); }
  .row-d.del { background: var(--diff-del-bg); color: var(--diff-del); }
  .row-d.ctx { color: var(--text-muted); }

  @media (max-width: 1100px) {
    .app.with-panel { grid-template-columns: var(--sidebar-w) minmax(0, 1fr); }
    .panel { position: fixed; top: var(--titlebar-h); right: 0; bottom: 0; width: min(var(--panel-w), 100vw); z-index: var(--z-modal); }
  }
  @media (max-width: 1000px) { .usage { display: none; } }
  @media (max-width: 820px) {
    .app, .app.with-panel { grid-template-columns: minmax(0, 1fr); }
    .side { display: none; }
    .top, .scroll, .dock { padding-left: var(--space-4); padding-right: var(--space-4); }
    h1 { font-size: var(--fs-xl); }
  }
</style>
