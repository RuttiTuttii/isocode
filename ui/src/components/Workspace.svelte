<script lang="ts">
  // main screen: task sidebar, chat stream, details panel. driven by a scripted scenario for now
  import { onMount } from "svelte";
  import { preferences } from "../lib/theme.svelte";
  import { runScenario, type ScenarioApi } from "../lib/scenario";
  import { phases, segments, type AgentTurn, type Block, type ChoiceBlock, type Inspectable, type Turn, type VerdictBlock } from "../lib/chat";
  import type { MarkState } from "../lib/marks";
  import { models } from "../lib/models";
  import MarkTile from "./ui/MarkTile.svelte";
  import Odometer from "./ui/Odometer.svelte";
  import StatusPill from "./ui/StatusPill.svelte";
  import Toggle from "./ui/Toggle.svelte";
  import Terminal from "./chat/Terminal.svelte";
  import Thinking from "./chat/Thinking.svelte";
  import PlanList from "./chat/PlanList.svelte";
  import DiffCard from "./chat/DiffCard.svelte";
  import ChoiceCard from "./chat/ChoiceCard.svelte";
  import VerdictCard from "./chat/VerdictCard.svelte";
  import Composer from "./chat/Composer.svelte";

  let turns = $state<Turn[]>([]);
  let mark = $state<MarkState>("idle");
  let phase = $state(0);
  let running = $state(false);
  let selected = $state<Inspectable | null>(null);
  let scroller = $state<HTMLDivElement>();
  let content = $state<HTMLDivElement>();
  let stuck = true;
  let runId = 0;
  let uid = 0;
  let model = $state("opus-5-5");
  let effort = $state(1);
  // real counters tick on every chunk, the shown ones catch up in batches so the wheels roll in calm steps
  let tokIn = 0;
  let tokOut = 0;
  let shownIn = $state(0);
  let shownOut = $state(0);
  let contextUsed = $state(24_000);
  let turnStart = { at: 0, tin: 0, tout: 0 };
  let pickResolve: ((id: string) => void) | null = null;
  let mergeResolve: (() => void) | null = null;

  const tasks = [
    { id: "task-014", title: "Обновление токена в auth", meta: "task/014-token-refresh" },
    { id: "task-013", title: "Экспорт журнала событий", meta: "слито · вчера" },
    { id: "task-012", title: "Лимит параллельных субагентов", meta: "слито · 2 дня назад" },
  ];

  const currentAgent = (): AgentTurn => {
    const last = turns[turns.length - 1];
    if (!last || last.role !== "agent") throw new Error("no agent turn");
    return last;
  };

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

  function addTokens(input: number, output: number) {
    tokIn += input;
    tokOut += output;
    contextUsed += input + output;
  }

  function beginTurn() {
    turnStart = { at: performance.now(), tin: tokIn, tout: tokOut };
  }

  function endTurn(turn: AgentTurn) {
    turn.live = false;
    turn.meta = {
      seconds: Math.max(1, Math.round((performance.now() - turnStart.at) / 1000)),
      tokensIn: tokIn - turnStart.tin,
      tokensOut: tokOut - turnStart.tout,
      model: models.find((m) => m.id === model)?.name ?? model,
    };
  }

  function makeApi(myRun: number): ScenarioApi {
    return {
      user: (text) => {
        beginTurn();
        turns.push({ id: `u${++uid}`, role: "user", text });
      },
      agent: () => {
        turns.push({ id: `a${++uid}`, role: "agent", live: true, blocks: [] });
      },
      add: (block) => {
        const turn = currentAgent();
        turn.blocks.push(block as Block);
        return turn.blocks[turn.blocks.length - 1] as typeof block;
      },
      mark: (state, p) => {
        showMark(state);
        phase = p;
      },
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
      merged: () => {},
    };
  }

  async function start() {
    runId += 1;
    turns = [];
    selected = null;
    showMark("idle", true);
    phase = 0;
    running = true;
    stuck = true;
    tokIn = 0;
    tokOut = 0;
    contextUsed = 24_000;
    await runScenario(makeApi(runId));
  }

  function stop() {
    runId += 1;
    running = false;
    showMark("idle", true);
    const last = turns[turns.length - 1];
    if (last?.role === "agent") {
      endTurn(last);
      for (const block of last.blocks) {
        if (block.kind === "thinking") block.active = false;
        if (block.kind === "terminal" && block.status === "running") block.status = "error";
        if (block.kind === "text") block.streaming = false;
      }
    }
  }

  async function send(text: string) {
    const myRun = ++runId;
    beginTurn();
    turns.push({ id: `u${++uid}`, role: "user", text });
    addTokens(Math.ceil(text.length / 3) + 600, 0);
    turns.push({ id: `a${++uid}`, role: "agent", live: true, blocks: [] });
    running = true;
    stuck = true;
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
    turn.blocks.push({ id: `t${++uid}`, kind: "text", text: "Здесь появится ответ агента. Запустите сценарий слева, чтобы увидеть полный цикл задачи.", streaming: false });
    addTokens(120, 260);
    endTurn(turn);
    showMark("idle", true);
    running = false;
  }

  // keep the newest content in view unless the reader scrolled away
  onMount(() => {
    void start();
    const tick = setInterval(() => {
      shownIn = tokIn;
      shownOut = tokOut;
    }, 450);
    const observer = new ResizeObserver(() => {
      if (stuck && scroller) scroller.scrollTo({ top: scroller.scrollHeight, behavior: "smooth" });
    });
    if (content) observer.observe(content);
    return () => {
      runId += 1;
      clearInterval(tick);
      clearTimeout(markTimer);
      observer.disconnect();
    };
  });

  function onscroll() {
    if (!scroller) return;
    stuck = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
  }

  const merged = $derived(phase === 4);
  const detailsOpen = $derived(selected !== null);
</script>

<div class="app" class:with-panel={detailsOpen}>
  <aside class="side">
    <a class="brand" href="#/">isocode<span>/</span></a>
    <button class="new m-press" onclick={() => void start()}>
      <svg viewBox="0 0 16 16"><path d="M8 3v10M3 8h10" /></svg> Новая задача
    </button>
    <p class="t-label group">задачи</p>
    <ul class="tasks">
      {#each tasks as task, i (task.id)}
        <li class="m-rise" style="--i:{i}">
          <button class="task" class:active={i === 0}>
            <span class="tmark"><MarkTile state={i === 0 ? (merged ? "done" : mark) : "done"} size={30} /></span>
            <span class="tcopy"><b>{task.title}</b><small>{task.meta}</small></span>
          </button>
        </li>
      {/each}
    </ul>
    <div class="side-foot">
      <Toggle label="тёмная тема" checked={preferences.theme === "dark"} onchange={(on) => preferences.setTheme(on ? "dark" : "light")} />
      <Toggle label="без анимаций" checked={preferences.motion === "off"} onchange={(on) => preferences.setMotion(on ? "off" : "full")} />
      <a class="ds" href="#/design">дизайн-система</a>
    </div>
  </aside>

  <section class="main">
    <header class="top">
      <div class="title">
        <h1>Обновление токена в auth</h1>
        <code>task/014-token-refresh</code>
      </div>
      <div class="head-right">
        <div class="usage" title="Токены в этой сессии">
          <span class="u"><svg viewBox="0 0 12 12"><path d="M6 10V2M2.5 5.5L6 2l3.5 3.5" /></svg><Odometer value={shownIn} label="входящих токенов" /></span>
          <span class="u"><svg viewBox="0 0 12 12"><path d="M6 2v8M2.5 6.5L6 10l3.5-3.5" /></svg><Odometer value={shownOut} label="исходящих токенов" /></span>
        </div>
        <StatusPill state={mark} />
      </div>
    </header>
    <ol class="phases" style="--p:{phase}">
      {#each phases as item, i (item.id)}
        <li class:done={phase > i} class:now={phase === i && !merged}>
          <span class="pt"><i></i></span><span class="pl">{item.label}</span>
        </li>
      {/each}
    </ol>

    <div class="scroll" bind:this={scroller} {onscroll}>
      <div class="stream" bind:this={content}>
        {#each turns as turn (turn.id)}
          {#if turn.role === "user"}
            <div class="user m-rise"><div class="bubble">{turn.text}</div></div>
          {:else}
            <div class="agent m-fade">
              <div class="avatar"><MarkTile state={turn.live ? mark : merged ? "done" : "idle"} size={38} /></div>
              <div class="blocks">
                {#each turn.blocks as block (block.id)}
                  <div class="block m-rise">
                    {#if block.kind === "text"}
                      <p class:m-caret={block.streaming}>{#each segments(block.text) as seg, i (i)}{#if seg.code}<code>{seg.text}</code>{:else}{seg.text}{/if}{/each}</p>
                    {:else if block.kind === "thinking"}<Thinking {block} />
                    {:else if block.kind === "plan"}<PlanList {block} />
                    {:else if block.kind === "terminal"}<Terminal {block} oninspect={(b) => (selected = b)} />
                    {:else if block.kind === "diff"}<DiffCard {block} oninspect={(b) => (selected = b)} />
                    {:else if block.kind === "choice"}<ChoiceCard {block} onpick={(id) => pickResolve?.(id)} />
                    {:else if block.kind === "verdict"}<VerdictCard {block} onmerge={() => mergeResolve?.()} />
                    {/if}
                  </div>
                {/each}
                {#if turn.meta && !turn.live}
                  <footer class="meta m-fade">
                    <span>{turn.meta.seconds} с</span><i></i>
                    <span class="t-num">↑ {turn.meta.tokensIn.toLocaleString("ru-RU")}</span>
                    <span class="t-num">↓ {turn.meta.tokensOut.toLocaleString("ru-RU")}</span><i></i>
                    <span>{turn.meta.model}</span>
                  </footer>
                {/if}
              </div>
            </div>
          {/if}
        {/each}
      </div>
    </div>

    <div class="dock">
      <Composer busy={running} bind:model bind:effort {contextUsed} onsend={(t) => void send(t)} onstop={stop} />
    </div>
  </section>

  {#if selected}
    {@const item = selected}
    <aside class="panel m-slide-right">
      <header>
        <div><span class="t-label">подробности</span><h2>{item.kind === "terminal" ? "Команда" : "Изменения"}</h2></div>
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
      {:else}
        <dl>
          <dt>Ветка</dt><dd><code>{item.branch}</code></dd>
          <dt>Файлы</dt><dd>{item.files.length}</dd>
        </dl>
        {#each item.files as file (file.path)}
          <p class="t-label file">{file.path}</p>
          <div class="hunk">
            {#each file.lines as line, j (j)}
              <div class="row {line.kind}"><span>{line.kind === "add" ? "+" : line.kind === "del" ? "−" : " "}</span><code>{line.text}</code></div>
            {/each}
          </div>
        {/each}
      {/if}
    </aside>
  {/if}
</div>

<style>
  .app { display: grid; grid-template-columns: var(--sidebar-w) minmax(0, 1fr); height: 100vh; height: 100dvh; background: var(--bg); }
  .app.with-panel { grid-template-columns: var(--sidebar-w) minmax(0, 1fr) var(--panel-w); }

  .side { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-5) var(--space-4) var(--space-4); background: var(--surface); border-right: 1px solid var(--border); min-height: 0; }
  .brand { color: var(--text); font-size: var(--fs-xl); font-weight: 700; letter-spacing: -0.07em; text-decoration: none; padding: 0 var(--space-2); }
  .brand span { color: var(--accent); }
  .new { display: flex; align-items: center; gap: var(--space-2); height: var(--control-h); padding: 0 var(--space-3); background: var(--surface-raised); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: 500; cursor: pointer; box-shadow: var(--shadow-1); transition: border-color var(--dur-fast) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-out); }
  .new:hover { border-color: var(--accent-strong); box-shadow: var(--shadow-2); }
  .new svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; }
  .group { margin: var(--space-4) var(--space-2) 0; }
  .tasks { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; flex: 1; overflow: auto; }
  .task { width: 100%; display: flex; align-items: center; gap: var(--space-3); padding: var(--space-2) var(--space-2); background: none; border: 0; border-radius: var(--radius-sm); text-align: left; cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard); }
  .task:hover { background: var(--surface-sunken); }
  .task.active { background: var(--accent-soft); }
  .tmark { display: grid; place-items: center; }
  .head-right { display: flex; align-items: center; gap: var(--space-3); flex: none; }
  .usage { display: flex; align-items: center; gap: var(--space-4); padding: 5px var(--space-4); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-pill); font-size: var(--fs-xs); box-shadow: var(--shadow-1); }
  .u { display: inline-flex; align-items: center; gap: 6px; color: var(--text); }
  .u svg { width: 12px; height: 12px; fill: none; stroke: var(--mark-accent); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
  .meta { display: flex; align-items: center; gap: var(--space-3); margin-top: calc(var(--space-2) * -1); color: var(--text-faint); font-size: var(--fs-xs); }
  .meta i { width: 3px; height: 3px; border-radius: 50%; background: var(--border-strong); }
  .tcopy { display: flex; flex-direction: column; min-width: 0; }
  .tcopy b { font-size: var(--fs-sm); font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tcopy small { color: var(--text-muted); font-size: var(--fs-2xs); font-family: var(--font-mono); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .side-foot { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4) var(--space-2) 0; border-top: 1px solid var(--border); }
  .ds { color: var(--text-muted); font-size: var(--fs-xs); text-decoration: none; }
  .ds:hover { color: var(--accent-text); }

  .main { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .top { display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); padding: var(--space-4) var(--space-6) var(--space-3); }
  .title { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  h1 { margin: 0; font: 400 var(--fs-2xl) / 1.1 var(--font-display); letter-spacing: var(--tracking-tight); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .title code { font: var(--fs-xs) var(--font-mono); color: var(--text-muted); }

  .phases { list-style: none; margin: 0; padding: 0 var(--space-6) var(--space-3); display: grid; grid-template-columns: repeat(4, 1fr); gap: var(--space-2); border-bottom: 1px solid var(--border); }
  .phases li { display: flex; flex-direction: column; gap: 6px; font-size: var(--fs-2xs); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-faint); transition: color var(--dur-base) var(--ease-standard); }
  .pt { position: relative; height: 3px; border-radius: 2px; background: var(--border); overflow: hidden; }
  .pt i { position: absolute; inset: 0; background: var(--mark-ok); transform: scaleX(0); transform-origin: left; transition: transform var(--dur-slower) var(--ease-out); }
  .phases li.done .pt i { transform: scaleX(1); }
  .phases li.done { color: var(--text-muted); }
  .phases li.now { color: var(--text); }
  .phases li.now .pt i { background: var(--mark-accent); transform: scaleX(1); animation: m-shimmer 1.6s linear infinite; background: linear-gradient(90deg, var(--mark-accent), var(--accent-soft), var(--mark-accent)) 0 0 / 200% 100%; }

  .scroll { flex: 1; min-height: 0; overflow-y: auto; padding: var(--space-6) var(--space-6) var(--space-5); }
  .stream { max-width: var(--chat-max); margin: 0 auto; display: flex; flex-direction: column; gap: var(--space-6); }
  .user { display: flex; justify-content: flex-end; }
  .bubble { max-width: 80%; padding: var(--space-3) var(--space-4); background: var(--text); color: var(--text-inverse); border-radius: var(--radius-lg) var(--radius-lg) var(--radius-xs) var(--radius-lg); box-shadow: var(--shadow-2); line-height: var(--lh-body); }
  .agent { display: grid; grid-template-columns: 38px minmax(0, 1fr); gap: var(--space-4); }
  .avatar { position: sticky; top: 0; align-self: start; }
  .blocks { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
  .block p { margin: 0; line-height: var(--lh-body); text-wrap: pretty; }
  .block p :global(code) { font: 0.86em var(--font-mono); padding: 1px 6px; background: var(--surface-sunken); border: 1px solid var(--border); border-radius: var(--radius-xs); }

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
  .row { display: flex; white-space: pre; padding-right: var(--space-3); }
  .row span { width: 26px; text-align: center; flex: none; opacity: 0.7; }
  .row code { font: inherit; }
  .row.add { background: var(--diff-add-bg); color: var(--diff-add); }
  .row.del { background: var(--diff-del-bg); color: var(--diff-del); }
  .row.ctx { color: var(--text-muted); }

  @media (max-width: 1100px) {
    .app.with-panel { grid-template-columns: var(--sidebar-w) minmax(0, 1fr); }
    .panel { position: fixed; top: 0; right: 0; bottom: 0; width: min(var(--panel-w), 100vw); z-index: var(--z-modal); }
  }
  @media (max-width: 1000px) { .usage { display: none; } }
  @media (max-width: 820px) {
    .app, .app.with-panel { grid-template-columns: minmax(0, 1fr); }
    .side { display: none; }
    .top, .phases, .scroll, .dock { padding-left: var(--space-4); padding-right: var(--space-4); }
    h1 { font-size: var(--fs-xl); }
  }
</style>
