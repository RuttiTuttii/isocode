<script lang="ts">
  import SetupWizard from "./components/SetupWizard.svelte";
  import { runEvents, runTask } from "./lib/api";
  import { isFailure, type ExecutionEvent, type TaskSummary } from "./lib/types";

  let projectRoot = $state(".");
  let taskId = $state("task-014");
  let task = $state<TaskSummary | null>(null);
  let events = $state<ExecutionEvent[]>([]);
  let taskNote = $state("");
  let taskBusy = $state(false);

  async function loadTask() {
    if (!taskId.trim()) {
      taskNote = "укажи идентификатор задачи";
      return;
    }
    taskBusy = true;
    taskNote = "";
    const result = await runTask(projectRoot, taskId.trim());
    if (isFailure(result)) {
      task = null;
      events = [];
      taskNote = `задача не найдена: ${result.error}`;
    } else {
      task = result.task;
      const timeline = await runEvents(projectRoot, result.task.id);
      events = isFailure(timeline) ? [] : timeline.events;
    }
    taskBusy = false;
  }

  function phaseState(phase: number): "complete" | "current" | "pending" {
    const status = task?.status ?? "REVIEW_PENDING";
    const current = status === "CLARIFYING" ? 1
      : status === "READY_TO_RUN" || status === "IN_SANDBOX" || status === "CHANGES_REQUESTED" ? 2
      : status === "REVIEW_PENDING" ? 3
      : status === "MERGED" ? 5 : 3;
    return phase < current || status === "MERGED" ? "complete" : phase === current ? "current" : "pending";
  }

  function phaseText(phase: number): string {
    const state = phaseState(phase);
    return state === "complete" ? "готово" : state === "current" ? "сейчас" : "далее";
  }

  function taskStatus(): string {
    const labels: Record<string, string> = {
      CLARIFYING: "требования уточняются",
      READY_TO_RUN: "готово к запуску",
      IN_SANDBOX: "выполняется в песочнице",
      REVIEW_PENDING: "ожидает решения по рецензии",
      CHANGES_REQUESTED: "нужны изменения",
      MERGED: "изменения слиты",
    };
    return labels[task?.status ?? ""] ?? "нет данных о состоянии";
  }

  $effect(() => {
    void loadTask();
  });
</script>

<main>
  <header class="nav">
    <a class="brand" href="/">isocode<span>/</span></a>
    <div class="nav-state"><i></i> система готова <b>локально</b></div>
    <a class="nav-link" href="#setup">настроить среду <span>↘</span></a>
  </header>

  <section class="masthead">
    <div class="mast-index">01 <span>контроль изменений</span></div>
    <div class="mast-copy">
      <h1>Изменения<br /><em>под контролем.</em></h1>
      <p>Изолированное выполнение агентных задач с проверяемым маршрутом от требования до слияния.</p>
    </div>
    <div class="signal" aria-label="схема цикла задачи">
      <div class="signal-grid"></div>
      <div class="signal-ring ring-one"></div><div class="signal-ring ring-two"></div>
      <div class="signal-node"></div><div class="signal-axis axis-x"></div><div class="signal-axis axis-y"></div>
      <span class="signal-label label-a">input</span><span class="signal-label label-b">diff</span><span class="signal-label label-c">merge</span>
    </div>
  </section>

  <section class="board">
    <div class="board-head">
      <span>маршрут задачи</span>
      <div class="task-picker">
        <input aria-label="идентификатор задачи" bind:value={taskId} onkeydown={(event) => event.key === "Enter" && void loadTask()} />
        <button onclick={() => void loadTask()} disabled={taskBusy}>открыть</button>
      </div>
      <span>{task ? `ветка / ${task.branch_name}` : "задача не выбрана"}</span>
    </div>
    <div class="board-body">
      <div class="objective">
        <small>цель</small>
        <h2>{task?.title ?? "задача не выбрана"}</h2>
        <p>{taskStatus()}.</p>
        <div class="objective-mark">{task?.id.slice(-3) ?? "—"}</div>
      </div>
      <div class="route">
        <div class="route-row {phaseState(1)}"><span class="route-number">01</span><div class="route-line"><i></i></div><div><strong>уточнение</strong><small>требования собраны</small></div><b>{phaseText(1)}</b></div>
        <div class="route-row {phaseState(2)}"><span class="route-number">02</span><div class="route-line"><i></i></div><div><strong>песочница</strong><small>команды выполнены</small></div><b>{phaseText(2)}</b></div>
        <div class="route-row {phaseState(3)}"><span class="route-number">03</span><div class="route-line"><i></i></div><div><strong>рецензия</strong><small>анализ diff и тестов</small></div><b>{phaseText(3)}</b></div>
        <div class="route-row {phaseState(4)}"><span class="route-number">04</span><div class="route-line"><i></i></div><div><strong>слияние</strong><small>решение разработчика</small></div><b>{phaseText(4)}</b></div>
      </div>
      <div class="readout">
        <div><small>события</small><strong>{events.length}</strong><span>зафиксировано</span></div>
        <div><small>состояние</small><strong>{task?.status ?? "—"}</strong><span>{taskStatus()}</span></div>
        <div class="readout-foot"><i></i> ожидание решения</div>
      </div>
    </div>
    {#if taskNote}<p class="task-note">{taskNote}</p>{/if}
  </section>

  <section id="setup" class="setup-shell">
    <div class="section-rule"><span>02 / параметры запуска</span><span>локальная конфигурация</span></div>
    <SetupWizard />
  </section>
</main>

<style>
  main { max-width:1180px; margin:0 auto; padding:25px 6vw 90px; overflow:hidden; }
  .nav { display:grid; grid-template-columns:1fr auto 1fr; align-items:center; border-bottom:1px solid #c9c0b8; padding:0 0 22px; }.brand { color:#282420; font-size:21px; font-weight:700; letter-spacing:-.08em; text-decoration:none; }.brand span { color:#bd9291; }.nav-state { color:#786f68; font-size:10px; letter-spacing:.08em; text-transform:uppercase; }.nav-state i,.readout-foot i { display:inline-block; width:6px; height:6px; margin-right:7px; background:#282420; border-radius:50%; }.nav-state b { margin-left:10px; color:#a59a91; font-weight:400; }.nav-link { justify-self:end; color:#786f68; font-size:11px; text-decoration:none; }.nav-link span { padding-left:11px; color:#bd9291; font-size:16px; }
  .masthead { display:grid; grid-template-columns:120px 1fr .8fr; gap:30px; min-height:440px; padding:78px 0 70px; border-bottom:1px solid #c9c0b8; }.mast-index { color:#bd9291; font:11px ui-monospace,monospace; writing-mode:vertical-rl; text-transform:uppercase; letter-spacing:.1em; }.mast-index span { margin-top:12px; color:#978d85; }.mast-copy h1 { margin:0; color:#282420; font-family:Georgia,'Times New Roman',serif; font-size:clamp(66px,8vw,112px); font-weight:400; letter-spacing:-.09em; line-height:.85; }.mast-copy h1 em { color:#bd9291; font-style:normal; }.mast-copy p { max-width:345px; margin:31px 0 0; color:#756c64; font-size:14px; line-height:1.7; }
  .signal { position:relative; align-self:center; height:300px; margin-left:auto; width:min(100%,355px); }.signal-grid { position:absolute; inset:0; background:linear-gradient(#d9d0c8 1px,transparent 1px),linear-gradient(90deg,#d9d0c8 1px,transparent 1px); background-size:34px 34px; mask-image:linear-gradient(90deg,transparent,#000 25%,#000 75%,transparent); opacity:.45; }.signal-ring { position:absolute; left:50%; top:50%; border:1px solid #bea9a1; border-radius:50%; transform:translate(-50%,-50%); }.ring-one { width:170px; height:170px; }.ring-two { width:92px; height:92px; border-style:dashed; animation:rotate 20s linear infinite; }.signal-axis { position:absolute; background:#c7bdb5; }.axis-x { left:7%; right:7%; top:50%; height:1px; }.axis-y { top:7%; bottom:7%; left:50%; width:1px; }.signal-node { position:absolute; top:50%; left:50%; width:19px; height:19px; border:1px solid #282420; background:#bd9291; border-radius:50%; transform:translate(-50%,-50%); animation:node 3.2s ease-in-out infinite; }.signal-label { position:absolute; color:#988e85; font:9px ui-monospace,monospace; text-transform:uppercase; }.label-a { top:14%; left:13%; }.label-b { bottom:14%; left:18%; }.label-c { top:23%; right:8%; }
  .board { margin-top:0; border-bottom:1px solid #c9c0b8; }.board-head,.section-rule { display:flex; align-items:center; gap:18px; padding:14px 0 15px; color:#8d837b; font-size:10px; letter-spacing:.08em; text-transform:uppercase; }.board-head > span:last-child { margin-left:auto; }.task-picker { display:flex; gap:5px; align-items:center; }.task-picker input { width:105px; padding:5px 7px; color:#302b27; background:#f1ece5; border:1px solid #d4cbc3; border-radius:2px; font:10px ui-monospace,monospace; text-transform:none; }.task-picker button { padding:5px 7px; color:#4e4741; background:#eee8e1; border:1px solid #cfc5bd; border-radius:2px; cursor:pointer; font:9px Arial,sans-serif; text-transform:uppercase; letter-spacing:.05em; }.task-picker button:disabled { opacity:.5; }.board-body { display:grid; grid-template-columns:1.05fr 1.55fr .7fr; min-height:285px; border-top:1px solid #c9c0b8; }.objective { position:relative; padding:27px 28px 25px 0; border-right:1px solid #c9c0b8; }.objective small,.readout small { color:#bd9291; font-size:9px; letter-spacing:.1em; text-transform:uppercase; }.objective h2 { margin:19px 0 12px; color:#302a26; font-family:Georgia,'Times New Roman',serif; font-size:35px; font-weight:400; letter-spacing:-.07em; line-height:.93; }.objective p { max-width:240px; color:#877d75; font-size:11px; line-height:1.55; }.objective-mark { position:absolute; right:19px; bottom:22px; color:#d3c4bb; font:31px Georgia,serif; }.task-note { margin:0; padding:10px 0; color:#9a615e; font-size:10px; }
  .route { padding:25px 30px; border-right:1px solid #c9c0b8; }.route-row { display:grid; grid-template-columns:24px 1fr 115px auto; align-items:center; gap:11px; min-height:53px; color:#aaa098; }.route-number { font:10px ui-monospace,monospace; }.route-line { height:1px; background:#d6cdc5; }.route-line i { display:block; width:0; height:100%; background:#282420; }.route-row.complete { color:#655d56; }.route-row.complete .route-line i { width:100%; }.route-row.current { color:#282420; }.route-row.current .route-line i { width:62%; background:#bd9291; }.route-row b { font-size:9px; font-weight:400; letter-spacing:.05em; text-transform:uppercase; }.route-row small,.route-row strong { display:block; }.route-row strong { font:15px Georgia,serif; }.route-row small { margin-top:3px; color:#a0958c; font-size:10px; }.route-row b { grid-column:4; grid-row:1; }
  .readout { display:flex; flex-direction:column; justify-content:space-between; padding:27px 0 22px 25px; }.readout > div:not(.readout-foot) { display:flex; flex-direction:column; gap:5px; }.readout strong { color:#302a26; font:26px Georgia,serif; }.readout span { color:#938980; font-size:10px; }.readout-foot { padding-top:15px; border-top:1px solid #d8cec6; color:#8f857d; font-size:9px; text-transform:uppercase; letter-spacing:.05em; }.readout-foot i { background:#bd9291; }
  .setup-shell { margin-top:80px; }.section-rule { border-top:1px solid #c9c0b8; }
  @keyframes rotate { to { transform:translate(-50%,-50%) rotate(360deg); } } @keyframes node { 50% { transform:translate(-50%,-50%) scale(.76); } }
  @media (max-width:820px) { main { padding:18px 20px 60px; }.nav { grid-template-columns:1fr auto; }.nav-state { display:none; }.masthead { grid-template-columns:35px 1fr; gap:16px; padding:62px 0 45px; }.signal { grid-column:2; width:100%; max-width:355px; margin:25px 0 0; }.board-head { flex-wrap:wrap; }.board-head > span:last-child { width:100%; margin-left:0; }.board-body { grid-template-columns:1fr; }.objective,.route { border-right:0; border-bottom:1px solid #c9c0b8; }.readout { display:grid; grid-template-columns:1fr 1fr; gap:20px; padding:24px 0; }.readout-foot { grid-column:1/-1; }.route { padding:22px 0; } }
</style>
