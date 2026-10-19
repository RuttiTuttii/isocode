<script lang="ts">
  // living reference for tokens, type and motion. open with #/design
  import { preferences, type ThemeMode } from "../lib/theme.svelte";
  import { reveal, stagger } from "../lib/motion";
  import AgentMark, { type MarkState } from "./ui/AgentMark.svelte";
  import StatusPill from "./ui/StatusPill.svelte";
  import Toggle from "./ui/Toggle.svelte";

  const themes: { id: ThemeMode; label: string }[] = [
    { id: "light", label: "светлая" },
    { id: "dark", label: "тёмная" },
    { id: "system", label: "системная" },
  ];

  const swatchGroups: { title: string; tokens: string[] }[] = [
    { title: "поверхности", tokens: ["bg", "surface", "surface-raised", "surface-sunken", "border", "border-strong"] },
    { title: "текст", tokens: ["text", "text-muted", "text-faint", "accent", "accent-strong", "accent-soft"] },
    { title: "статусы", tokens: ["success", "warning", "danger", "info", "diff-add-bg", "diff-del-bg"] },
  ];

  const typeScale = [
    { cls: "t-display", name: "display", sample: "Изменения" },
    { cls: "t-title", name: "title", sample: "Под контролем" },
    { cls: "t-heading", name: "heading", sample: "Маршрут задачи" },
    { cls: "t-subhead", name: "subhead", sample: "Песочница выполнила команды" },
    { cls: "t-body", name: "body", sample: "Агент изменил три файла и прогнал тесты в контейнере." },
    { cls: "t-small", name: "small", sample: "task/014-auth-refactor · 3 коммита" },
    { cls: "t-label", name: "label", sample: "Рецензия" },
    { cls: "t-mono", name: "mono", sample: "git worktree add task/014" },
  ];

  const markStates: { id: MarkState; note: string }[] = [
    { id: "idle", note: "лучи дышат" },
    { id: "thinking", note: "лучи растут и сжимаются" },
    { id: "reading", note: "книга листает страницы" },
    { id: "running", note: "консоль, бегущий контур" },
    { id: "reviewing", note: "луч сканирует документ" },
    { id: "merging", note: "две ветки сливаются" },
    { id: "waiting", note: "ждёт решения" },
    { id: "done", note: "рисуется галочка" },
    { id: "error", note: "крест с тряской" },
  ];
  let toggleA = $state(true);
  let toggleB = $state(false);
  let checkA = $state(true);
  let checkB = $state(false);

  const durations = [
    { name: "instant", ms: 80 },
    { name: "fast", ms: 140 },
    { name: "base", ms: 240 },
    { name: "slow", ms: 420 },
    { name: "slower", ms: 700 },
  ];
  const easings = ["standard", "out", "in", "in-out", "spring"];

  let easeRun = $state(0);
  let entranceRun = $state(0);
  let streamText = $state("");
  let streaming = $state(false);
  const demoReply = "Нашёл причину: токен обновляется после проверки срока. Переставляю порядок и добавляю тест.";

  function runEase() { easeRun += 1; }
  function runEntrance() { entranceRun += 1; }

  async function runStream() {
    if (streaming) return;
    streaming = true;
    streamText = "";
    for (const word of demoReply.split(" ")) {
      streamText += (streamText ? " " : "") + word;
      await new Promise((resolve) => setTimeout(resolve, 70));
    }
    streaming = false;
  }
</script>

<main class="ds">
  <header class="bar">
    <a class="brand" href="#/">isocode<span>/</span> <small>дизайн-система</small></a>
    <div class="controls">
      <div class="seg" role="group" aria-label="тема">
        {#each themes as theme (theme.id)}
          <button class="m-press" class:on={preferences.theme === theme.id} onclick={() => preferences.setTheme(theme.id)}>{theme.label}</button>
        {/each}
      </div>
      <Toggle label="без анимаций" checked={preferences.motion === "off"} onchange={(on) => preferences.setMotion(on ? "off" : "full")} />
      <a class="to-app" href="#/">чат →</a>
    </div>
  </header>

  <section use:reveal>
    <p class="t-label">01 · цвет</p>
    {#each swatchGroups as group (group.title)}
      <h3 class="t-subhead">{group.title}</h3>
      <div class="swatches" use:stagger>
        {#each group.tokens as token (token)}
          <div class="swatch m-pop">
            <i style="background: var(--{token})"></i>
            <code>--{token}</code>
          </div>
        {/each}
      </div>
    {/each}
  </section>

  <section use:reveal>
    <p class="t-label">02 · типографика</p>
    <div class="type-list">
      {#each typeScale as row (row.name)}
        <div class="type-row">
          <code>{row.name}</code>
          <div class={row.cls}>{row.sample}</div>
        </div>
      {/each}
    </div>
  </section>

  <section use:reveal>
    <p class="t-label">03 · движение</p>

    <h3 class="t-subhead">кривые <button class="ghost m-press" onclick={runEase}>повторить</button></h3>
    <div class="ease-list">
      {#each easings as name (name)}
        <div class="ease-row">
          <code>ease-{name}</code>
          <div class="track">
            {#key easeRun}
              <i class="runner" style="animation: m-travel 1.1s var(--ease-{name}) both"></i>
            {/key}
          </div>
        </div>
      {/each}
    </div>

    <h3 class="t-subhead">длительности</h3>
    <div class="dur-list">
      {#each durations as dur (dur.name)}
        <div class="dur-row">
          <code>dur-{dur.name} · {dur.ms}ms</code>
          <div class="dur-bar" style="width: {dur.ms * 0.8}px"></div>
        </div>
      {/each}
    </div>

    <h3 class="t-subhead">входы <button class="ghost m-press" onclick={runEntrance}>повторить</button></h3>
    {#key entranceRun}
      <div class="entrances" use:stagger>
        <div class="card m-fade">fade</div>
        <div class="card m-rise">rise</div>
        <div class="card m-scale">scale</div>
        <div class="card m-pop">pop</div>
        <div class="card m-rise">stagger</div>
      </div>
    {/key}

    <h3 class="t-subhead">обратная связь и активность</h3>
    <div class="feedback">
      <button class="btn primary m-press">создать среду</button>
      <button class="btn m-press">проверить</button>
      <div class="card m-lift">hover: подъём</div>
      <span class="dot live m-live"></span><span class="t-small">агент работает</span>
      <span class="spin m-spin"></span>
      <div class="skeleton m-shimmer"></div>
    </div>

    <h3 class="t-subhead">стриминг ответа <button class="ghost m-press" onclick={runStream}>запустить</button></h3>
    <div class="bubble" class:m-caret={streaming}>{streamText || "нажми «запустить»"}</div>
  </section>

  <section use:reveal>
    <p class="t-label">04 · агент</p>
    <h3 class="t-subhead">логотип по статусам</h3>
    <div class="marks" use:stagger>
      {#each markStates as item (item.id)}
        <div class="mark-cell m-pop">
          <div class="mark-stage"><AgentMark state={item.id} size={56} /></div>
          <code>{item.id}</code>
          <span class="t-small">{item.note}</span>
        </div>
      {/each}
    </div>
    <h3 class="t-subhead">статус-пилюля</h3>
    <div class="pills">
      {#each markStates as item (item.id)}<StatusPill state={item.id} />{/each}
    </div>
    <h3 class="t-subhead">переключатели</h3>
    <div class="toggles">
      <Toggle bind:checked={toggleA} label="switch включён" />
      <Toggle bind:checked={toggleB} label="switch выключен" />
      <Toggle kind="check" bind:checked={checkA} label="checkbox отмечен" />
      <Toggle kind="check" bind:checked={checkB} label="checkbox пуст" />
      <Toggle disabled label="недоступен" />
    </div>
  </section>

  <section use:reveal>
    <p class="t-label">05 · состояния</p>
    <div class="chips">
      <span class="chip success">слито</span>
      <span class="chip warning">на рецензии</span>
      <span class="chip danger">нужны правки</span>
      <span class="chip info">в песочнице</span>
    </div>
    <div class="diff">
      <div class="del">- if token.expired(): refresh()</div>
      <div class="add">+ token = refresh_if_needed(token)</div>
    </div>
    <input class="field" placeholder="поле ввода: фокус показывает кольцо" />
  </section>
</main>

<style>
  .ds { max-width: 980px; margin: 0 auto; padding: var(--space-5) var(--space-5) var(--space-9); }
  .bar { position: sticky; top: 0; z-index: var(--z-sticky); display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); padding: var(--space-4) 0; margin-bottom: var(--space-6); background: color-mix(in srgb, var(--bg) 86%, transparent); backdrop-filter: blur(10px); border-bottom: 1px solid var(--border); }
  .brand { color: var(--text); font-weight: 700; letter-spacing: -0.06em; text-decoration: none; font-size: var(--fs-lg); }
  .brand span { color: var(--accent); }
  .brand small { margin-left: var(--space-3); color: var(--text-muted); font-weight: 400; letter-spacing: 0; font-size: var(--fs-sm); }
  .controls { display: flex; align-items: center; gap: var(--space-4); }
  .seg { display: inline-flex; padding: 3px; background: var(--surface-sunken); border-radius: var(--radius-pill); }
  .seg button { padding: 5px var(--space-3); border: 0; border-radius: var(--radius-pill); background: transparent; color: var(--text-muted); font-size: var(--fs-xs); cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard); }
  .seg button.on { background: var(--surface-raised); color: var(--text); box-shadow: var(--shadow-1); }
  .to-app { color: var(--accent-text); font-size: var(--fs-xs); text-decoration: none; }
  .marks { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: var(--space-3); }
  .mark-cell { display: flex; flex-direction: column; align-items: center; gap: var(--space-1); padding: var(--space-4) var(--space-3); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-md); text-align: center; }
  .mark-stage { display: grid; place-items: center; width: 88px; height: 88px; margin-bottom: var(--space-2); background: var(--surface-sunken); border-radius: var(--radius-lg); }
  .pills, .toggles { display: flex; flex-wrap: wrap; gap: var(--space-3) var(--space-5); align-items: center; }

  section { padding: var(--space-6) 0 var(--space-7); border-bottom: 1px solid var(--border); }
  h3 { margin: var(--space-6) 0 var(--space-3); display: flex; align-items: center; gap: var(--space-3); }
  code { font: var(--fs-xs) var(--font-mono); color: var(--text-muted); }

  .swatches { display: grid; grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: var(--space-3); }
  .swatch { display: flex; flex-direction: column; gap: var(--space-2); }
  .swatch i { height: 56px; border: 1px solid var(--border); border-radius: var(--radius-md); }

  .type-row { display: grid; grid-template-columns: 90px 1fr; align-items: baseline; gap: var(--space-4); padding: var(--space-4) 0; border-bottom: 1px solid var(--border); }

  .ease-row, .dur-row { display: grid; grid-template-columns: 170px 1fr; align-items: center; gap: var(--space-4); padding: 6px 0; }
  .track { position: relative; container-type: inline-size; height: 22px; background: var(--surface-sunken); border-radius: var(--radius-pill); }
  .runner { position: absolute; top: 3px; left: 3px; width: 16px; height: 16px; background: var(--accent-strong); border-radius: 50%; }
  .dur-bar { height: 8px; background: var(--accent); border-radius: var(--radius-pill); }

  .entrances, .feedback, .chips { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-3); }
  .card { padding: var(--space-4) var(--space-5); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-md); box-shadow: var(--shadow-1); font-size: var(--fs-sm); }

  .btn { height: var(--control-h); padding: 0 var(--space-4); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--surface-raised); color: var(--text); font-size: var(--fs-sm); cursor: pointer; }
  .btn:hover:not(:disabled) { border-color: var(--accent-strong); }
  .btn.primary { background: var(--text); color: var(--text-inverse); border-color: var(--text); }
  .ghost { margin-left: var(--space-2); padding: 2px var(--space-3); border: 1px solid var(--border-strong); border-radius: var(--radius-pill); background: transparent; color: var(--text-muted); font-size: var(--fs-xs); cursor: pointer; }

  .dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; color: var(--success); background: currentColor; }
  .spin { width: 16px; height: 16px; border: 2px solid var(--border-strong); border-top-color: var(--accent-strong); border-radius: 50%; }
  .skeleton { width: 160px; height: 14px; border-radius: var(--radius-xs); }

  .bubble { max-width: 520px; min-height: 3.2em; padding: var(--space-4) var(--space-5); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg) var(--radius-lg) var(--radius-lg) var(--radius-xs); box-shadow: var(--shadow-1); }

  .chip { padding: 3px var(--space-3); border-radius: var(--radius-pill); font-size: var(--fs-xs); font-weight: 500; }
  .chip.success { color: var(--success); background: var(--success-soft); }
  .chip.warning { color: var(--warning); background: var(--warning-soft); }
  .chip.danger { color: var(--danger); background: var(--danger-soft); }
  .chip.info { color: var(--info); background: var(--info-soft); }

  .diff { margin: var(--space-5) 0; font: var(--fs-sm) var(--font-mono); border: 1px solid var(--border); border-radius: var(--radius-md); overflow: hidden; }
  .diff div { padding: var(--space-2) var(--space-4); }
  .diff .add { color: var(--diff-add); background: var(--diff-add-bg); }
  .diff .del { color: var(--diff-del); background: var(--diff-del-bg); }

  .field { width: 100%; max-width: 420px; height: var(--control-h); padding: 0 var(--space-3); background: var(--surface-raised); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); transition: border-color var(--dur-fast) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-standard); }
  .field:focus-visible { border-color: var(--focus); box-shadow: var(--ring); }

  @media (max-width: 640px) { .bar { flex-direction: column; align-items: flex-start; } .type-row, .ease-row, .dur-row { grid-template-columns: 1fr; gap: var(--space-1); } }
</style>
