<script lang="ts">
  // first-run setup. every step talks to the real core and shows its real answer, see lib/setup.ts for state.
  // look: paper stage under a warm light, a calligraphic stroke per step (onboarding/Ink), the living slash
  // in the rail as the status of the whole setup. motion never gates input: content is usable the moment it mounts
  import { tick } from "svelte";
  import { runDoctor, runImagePull, runImageStatus, runInit, runProviderAdd, type ImageStatus } from "../lib/api";
  import { isFailure, type DoctorOk } from "../lib/types";
  import { formatBytes, loadSetup, providerIdFor, providerPresets, saveSetup, steps, type StepId } from "../lib/setup";
  import type { MarkState } from "../lib/marks";
  import AgentMark from "./ui/AgentMark.svelte";
  import Ink from "./onboarding/Ink.svelte";
  import StepRail from "./onboarding/StepRail.svelte";
  import CheckRow from "./onboarding/CheckRow.svelte";
  import Notice from "./onboarding/Notice.svelte";

  interface Props {
    onfinish: () => void;
  }
  let { onfinish }: Props = $props();

  const saved = loadSetup();
  // #/setup after a finished setup: same steps, a way back to the workspace
  const reentry = saved.done;
  let step = $state<StepId>("welcome");
  let root = $state(saved.root);
  const first = providerPresets.find((p) => p.id === saved.provider) ?? providerPresets[0]!;
  let presetId = $state(first.id);
  const preset = $derived(providerPresets.find((p) => p.id === presetId) ?? first);
  let baseUrl = $state(first.baseUrl);
  let model = $state(saved.model ?? first.models[0] ?? "");
  let key = $state("");
  // parallel requests to this provider; the core enforces it across all its processes
  let concurrency = $state(saved.concurrency ?? first.concurrency);
  let busy = $state(false);
  let error = $state("");
  let note = $state("");
  let doctor = $state<DoctorOk | null>(null);
  let image = $state<ImageStatus | null>(null);
  // which way the steps slide: forward comes in from the right, back from the left
  let dir = $state(1);
  let stage = $state<HTMLElement>();

  const index = $derived(steps.findIndex((s) => s.id === step));
  const KEY_MISSING = "нужен ключ провайдера";
  const URL_INVALID = "нужен адрес API, начинающийся с http:// или https://";

  function choose(id: string) {
    presetId = id;
    const next = providerPresets.find((p) => p.id === id) ?? providerPresets[0]!;
    baseUrl = next.baseUrl;
    model = next.models[0] ?? "";
    concurrency = next.concurrency;
  }

  function go(to: StepId) {
    dir = steps.findIndex((s) => s.id === to) >= index ? 1 : -1;
    error = "";
    note = "";
    step = to;
    if (to === "environment") void checkEnvironment();
    if (to === "sandbox") void checkImage();
  }

  function back() {
    const prev = steps[index - 1];
    if (prev && !busy) go(prev.id);
  }

  async function createProject() {
    busy = true;
    error = "";
    const result = await runInit(root.trim() || ".");
    busy = false;
    if (isFailure(result)) error = `не удалось создать проект: ${result.error}`;
    else go("provider");
  }

  async function saveProvider() {
    if (!/^https?:\/\/\S+$/.test(baseUrl.trim())) {
      error = URL_INVALID;
      return;
    }
    if (!preset.keyless && !key.trim()) {
      error = KEY_MISSING;
      return;
    }
    busy = true;
    error = "";
    const result = await runProviderAdd(root.trim() || ".", {
      name: providerIdFor(preset, baseUrl.trim()),
      baseUrl: baseUrl.trim(),
      protocol: preset.protocol,
      model: model.trim(),
      key: key.trim(),
      maxConcurrency: Math.min(32, Math.max(1, Math.round(Number(concurrency)) || 1)),
    });
    busy = false;
    key = ""; // the core has it now, nothing in the webview keeps it
    if (isFailure(result)) error = `не удалось сохранить провайдера: ${result.error}`;
    else go("environment");
  }

  async function checkEnvironment() {
    busy = true;
    doctor = null;
    const result = await runDoctor(root.trim() || ".");
    busy = false;
    if (isFailure(result)) error = result.error;
    else doctor = result;
  }

  async function checkImage() {
    busy = true;
    image = null;
    const result = await runImageStatus(root.trim() || ".");
    busy = false;
    if (isFailure(result)) error = result.error;
    else image = result;
  }

  let pulling = $state(false);
  async function pullImage() {
    busy = true;
    pulling = true;
    error = "";
    const result = await runImagePull(root.trim() || ".");
    busy = false;
    pulling = false;
    if (isFailure(result)) error = result.error;
    else {
      note = `образ загружен (${formatBytes(result.bytes)})`;
      await checkImage();
    }
  }

  function finish() {
    saveSetup({ done: true, root: root.trim() || ".", provider: preset.id, model: model.trim(), concurrency: Math.min(32, Math.max(1, Math.round(Number(concurrency)) || 1)) });
    onfinish();
  }

  function leave() {
    // Root routes "#/" to the workspace once setup has been completed
    location.hash = "#/";
  }

  // forms only exist so Enter submits; nothing is ever sent anywhere, the inputs carry no name
  function submit(e: SubmitEvent, action: () => Promise<void>) {
    e.preventDefault();
    if (!busy) void action();
  }

  // --- presentation state, derived from the logic above ---

  // isolation is either a container runtime or the sandbox built into the app, the user installs nothing for the latter
  const builtin = $derived(!!doctor?.sandbox?.wasi && !doctor.runtime);
  const isolated = $derived(!!doctor && (!!doctor.runtime || !!doctor.sandbox?.wasi));
  const envOk = $derived(!!doctor && isolated && doctor.providers.every((p) => p.alive));
  const deadProviders = $derived(doctor ? doctor.providers.filter((p) => !p.alive) : []);

  const busyMark: Partial<Record<StepId, MarkState>> = { project: "running", provider: "calling", environment: "reading", sandbox: "running" };
  const mark = $derived<MarkState>(
    error
      ? "error"
      : busy
        ? (busyMark[step] ?? "thinking")
        : step === "done"
          ? "done"
          : step === "environment" && doctor
            ? envOk ? "done" : "waiting"
            : step === "sandbox" && image
              ? image.present ? "done" : "waiting"
              : step === "welcome"
                ? "idle"
                : "waiting"
  );

  const busyText: Partial<Record<StepId, string>> = {
    project: "Создаю конфигурацию проекта",
    provider: "Сохраняю провайдера",
    environment: "Проверяю среду",
    sandbox: "Проверяю образ песочницы",
  };
  const announce = $derived(busy ? `${pulling ? "Загружаю образ" : (busyText[step] ?? "Работаю")}…` : `Шаг: ${steps[index]?.title ?? ""}`);

  // the counter the stage shows: setup proper is steps 1..4, welcome and done stand outside it
  const working = steps.filter((s) => s.id !== "welcome" && s.id !== "done");
  const ordinal = $derived(working.findIndex((s) => s.id === step) + 1);

  // focus follows the step so the keyboard never has to hunt: the step's main control, or its title while that
  // control is still disabled; once a check finishes, focus moves from the title on to the control
  function focusStep() {
    const target = stage?.querySelector<HTMLElement>("[data-autofocus]:not(:disabled)") ?? stage?.querySelector<HTMLElement>("h1");
    target?.focus({ preventScroll: true });
  }
  $effect(() => {
    void step;
    void tick().then(focusStep);
  });
  $effect(() => {
    if (busy) return;
    const active = document.activeElement;
    if (!active || active === document.body || active.tagName === "H1") void tick().then(focusStep);
  });
</script>

<div class="setup">
  <StepRail {index} {mark} {reentry} />

  <main class="stage" bind:this={stage}>
    <p class="sr-only" aria-live="polite">{announce}</p>
    <section class="sheet">
      {#key step}
        <div class="content" class:from-left={dir < 0}>
          <div class="ink-wrap"><Ink name={step} /></div>

          {#if step === "welcome"}
            <p class="t-label in" style="--i:1">{reentry ? "повторная настройка" : "первый запуск"}</p>
            <h1 class="in" style="--i:2" tabindex="-1">{reentry ? "Перенастроим рабочее место" : "Настроим рабочее место"}</h1>
            <span class="rule m-draw" aria-hidden="true"></span>
            <p class="lead in" style="--i:3">
              {#if reentry}
                Сейчас: проект <code>{saved.root}</code>{#if saved.model}, модель <code>{saved.model}</code>{/if}. Пройдите шаги заново, ключ провайдера понадобится ещё раз.
              {:else}
                Четыре коротких шага, и агент сможет работать в вашем репозитории. Ключи остаются на этом компьютере, в файле с правами только для вас.
              {/if}
            </p>
            <ol class="plan">
              {#each working as s, i (s.id)}
                <li class="in" style="--i:{4 + i}"><span class="t-num">{i + 1}</span><b>{s.title}</b><small>{s.hint}</small></li>
              {/each}
            </ol>
            <div class="actions in" style="--i:8">
              {#if reentry}<button class="ghost m-press" type="button" onclick={leave}>Вернуться в рабочее место</button>{/if}
              <button class="primary m-press end" type="button" data-autofocus onclick={() => go("project")}>Начать <span class="arrow" aria-hidden="true">→</span></button>
            </div>
          {:else if step === "project"}
            <p class="t-label in" style="--i:1">шаг {ordinal} из {working.length}</p>
            <h1 class="in" style="--i:2" tabindex="-1">Проект</h1>
            <p class="lead in" style="--i:3">Папка git-репозитория. Харнес создаст в ней <code>config.yaml</code> и локальную базу в <code>.harness/</code>.</p>
            <form class="form in" style="--i:4" onsubmit={(e) => submit(e, createProject)}>
              <label class="field">
                <span>Путь к проекту</span>
                <input bind:value={root} placeholder="." spellcheck="false" autocomplete="off" data-autofocus disabled={busy} />
                <small>Папка, в которой лежит <code>.git</code>.</small>
              </label>
              <div class="actions">
                <button class="ghost m-press" type="button" disabled={busy} onclick={back}>Назад</button>
                <button class="primary m-press end" type="submit" disabled={busy} aria-busy={busy}>
                  {#if busy}<span class="spin" aria-hidden="true"><AgentMark state="running" size={16} /></span>{/if}
                  {busy ? "Создаю…" : "Создать конфигурацию"}
                </button>
              </div>
            </form>
          {:else if step === "provider"}
            <p class="t-label in" style="--i:1">шаг {ordinal} из {working.length}</p>
            <h1 class="in" style="--i:2" tabindex="-1">Модель</h1>
            <form class="form" onsubmit={(e) => submit(e, saveProvider)}>
              <fieldset class="presets in" style="--i:3" disabled={busy}>
                <legend class="sr-only">Провайдер</legend>
                {#each providerPresets as p (p.id)}
                  <label class="preset m-press" class:on={p.id === presetId}>
                    <input type="radio" name="preset" value={p.id} checked={p.id === presetId} onchange={() => choose(p.id)} data-autofocus={p.id === presetId ? "" : undefined} />
                    <span class="pick" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" /></svg></span>
                    <b>{p.label}</b>
                    <small>{p.note}</small>
                    <span class="tags"><span class="tag">{p.protocol}</span>{#if p.keyless}<span class="tag soft">без ключа</span>{/if}</span>
                  </label>
                {/each}
              </fieldset>
              <div class="grid in" style="--i:4">
                <label class="field">
                  <span>Адрес API</span>
                  <input bind:value={baseUrl} spellcheck="false" autocomplete="off" placeholder={preset.customUrl ? "https://api.example.com" : preset.baseUrl} aria-invalid={error === URL_INVALID} disabled={busy} />
                  {#if error === URL_INVALID}
                    <small class="invalid m-rise" role="alert"><AgentMark state="error" size={14} label="ошибка" /> {URL_INVALID}.</small>
                  {:else}
                    <small class="fieldnote">{preset.customUrl ? "Корень API без /v1." : `По умолчанию ${preset.baseUrl}. Можно заменить, например на свой прокси.`}</small>
                  {/if}
                </label>
                <label class="field">
                  <span>Модель</span>
                  <input bind:value={model} list="models" spellcheck="false" autocomplete="off" placeholder="id модели" disabled={busy} />
                </label>
              </div>
              <label class="field in" style="--i:5">
                <span>Параллельных запросов</span>
                <input class="narrow" type="number" min="1" max="32" step="1" bind:value={concurrency} disabled={busy} />
                <small class="fieldnote">Сколько запросов к этому провайдеру могут идти одновременно, считая все процессы вместе. Дешёвые прокси обычно держат около 3, у локальной модели лучше 1.</small>
              </label>
              <datalist id="models">{#each preset.models as m (m)}<option value={m}></option>{/each}</datalist>
              {#if !preset.keyless}
                <label class="field in" style="--i:5">
                  <span>Ключ</span>
                  <input type="password" bind:value={key} autocomplete="off" spellcheck="false" placeholder="sk-…" disabled={busy} aria-invalid={error === KEY_MISSING} aria-describedby="key-note" />
                  {#if error === KEY_MISSING}
                    <small class="invalid m-rise" role="alert"><AgentMark state="error" size={14} label="ошибка" /> Нужен ключ провайдера: без него ядро не сможет обратиться к модели.</small>
                  {/if}
                  <small id="key-note" class="keynote">
                    <svg viewBox="0 0 16 16" aria-hidden="true"><rect x="3.5" y="7" width="9" height="6.5" rx="1.5" /><path d="M5.5 7V5.2a2.5 2.5 0 0 1 5 0V7" /></svg>
                    Уходит в ядро один раз через stdin и не хранится в окне приложения.
                  </small>
                </label>
              {:else}
                <p class="hint in" style="--i:5">Локальному провайдеру ключ не нужен.</p>
              {/if}
              <div class="actions in" style="--i:6">
                <button class="ghost m-press" type="button" disabled={busy} onclick={back}>Назад</button>
                <button class="primary m-press end" type="submit" disabled={busy} aria-busy={busy}>
                  {#if busy}<span class="spin" aria-hidden="true"><AgentMark state="calling" size={16} /></span>{/if}
                  {busy ? "Сохраняю…" : "Сохранить"}
                </button>
              </div>
            </form>
          {:else if step === "environment"}
            <p class="t-label in" style="--i:1">шаг {ordinal} из {working.length}</p>
            <h1 class="in" style="--i:2" tabindex="-1">Среда</h1>
            <p class="lead in" style="--i:3">{busy ? "Проверяю связь с провайдером и изоляцию команд…" : "Связь с провайдером и изоляция, в которой исполнитель запускает команды."}</p>
            <ul class="checks" aria-busy={busy}>
              {#if doctor}
                <CheckRow i={0} state={isolated ? "ok" : "bad"} title="Изоляция команд" value={builtin ? "встроенная песочница (WebAssembly)" : doctor.runtime ?? "не найдена"} />
                {#each doctor.providers as p, n (p.name)}
                  <CheckRow i={n + 1} state={p.alive ? "ok" : "warn"} title="Провайдер {p.name}" value={p.alive ? "отвечает" : "не отвечает"} />
                {/each}
              {:else if busy}
                <CheckRow i={0} state="pending" title="Изоляция команд" />
                <CheckRow i={1} state="pending" title="Провайдер" />
              {/if}
            </ul>
            {#if doctor && !busy}
              {#if !isolated}
                <Notice tone="warning" title="Нет изоляции">
                  <p>Не найдены ни встроенная песочница, ни Docker или Podman: команды исполнителя нечем изолировать. Переустановите приложение или установите Docker.</p>
                </Notice>
              {/if}
              {#if deadProviders.length}
                <Notice tone="warning" title="Провайдер не отвечает">
                  <p>Проверьте адрес API и ключ: вернитесь на шаг «Модель» или проверьте ещё раз через минуту.</p>
                </Notice>
              {/if}
              {#if envOk}
                <Notice tone="success" title="Всё отвечает" />
              {/if}
            {/if}
            <div class="actions in" style="--i:4">
              <button class="ghost m-press" type="button" disabled={busy} onclick={back}>Назад</button>
              <button class="ghost m-press" type="button" disabled={busy} onclick={() => void checkEnvironment()}>
                {#if busy}<span class="spin" aria-hidden="true"><AgentMark state="reading" size={16} /></span>{/if}
                Проверить ещё раз
              </button>
              <button class="primary m-press end" type="button" disabled={busy} data-autofocus onclick={() => go("sandbox")}>Дальше <span class="arrow" aria-hidden="true">→</span></button>
            </div>
          {:else if step === "sandbox"}
            <p class="t-label in" style="--i:1">шаг {ordinal} из {working.length}</p>
            <h1 class="in" style="--i:2" tabindex="-1">Песочница</h1>
            <p class="lead in" style="--i:3">{builtin ? "Исполнитель запускает команды проверки отдельно от вашей системы." : "Образ контейнера, в котором исполнитель запускает команды отдельно от вашей системы."}</p>
            <ul class="checks" aria-busy={busy && !pulling && !builtin}>
              {#if builtin}
                <CheckRow i={0} state="ok" title="Встроенная песочница" value="WebAssembly · Python и pytest · без сети" />
              {:else if image}
                <CheckRow i={0} state={image.runtime ? "ok" : "bad"} title="Контейнерный исполнитель" value={image.runtime ? `${image.runtime} · ${image.arch}` : "нет Docker или Podman"} />
                <CheckRow i={1} state={image.runtime === null ? "warn" : image.present ? "ok" : "warn"} title="Образ {image.image}" value={image.runtime === null ? "не проверить" : image.present ? "загружен" : "не загружен"} />
              {:else if busy}
                <CheckRow i={0} state="pending" title="Контейнерный исполнитель" />
                <CheckRow i={1} state="pending" title="Образ" />
              {/if}
            </ul>
            {#if builtin}
              <Notice tone="success" title="Docker не нужен">
                <p>Песочница уже внутри приложения: видит только папку задачи, без сети и без запуска посторонних программ. Работает с проектами на Python; для других языков понадобится Docker или Podman.</p>
              </Notice>
            {:else if image}
              {#if image.runtime && !image.present}
                <div class="pull in" style="--i:2">
                  <button class="secondary m-press" type="button" disabled={busy || !image.image_url} aria-busy={pulling} data-autofocus={image.image_url ? "" : undefined} onclick={() => void pullImage()}>
                    {#if pulling}<span class="spin" aria-hidden="true"><AgentMark state="running" size={16} /></span>{/if}
                    {pulling ? "Загружаю…" : "Загрузить образ"}
                  </button>
                  {#if pulling}
                    <span class="bar" aria-hidden="true"><span></span></span>
                    <small class="hint">Это может занять несколько минут, окно остаётся отзывчивым.</small>
                  {/if}
                </div>
                {#if !image.image_url}
                  <Notice tone="info" title="Адрес образов не задан">
                    <p>В <code>config.yaml</code> нет <code>sandbox.image_url</code>. Образ можно собрать скриптом <code>scripts/build-sandbox-image.sh</code>, а этот шаг пропустить.</p>
                  </Notice>
                {/if}
              {/if}
              {#if image.runtime === null}
                <Notice tone="warning" title="Нет Docker или Podman">
                  <p>Без контейнеров команды исполнителя не изолированы. Установите Docker или Podman и вернитесь на этот шаг.</p>
                </Notice>
              {/if}
            {/if}
            {#if note && !pulling}
              <Notice tone="success" title="Готово"><p>{note}</p></Notice>
            {/if}
            <div class="actions in" style="--i:4">
              <button class="ghost m-press" type="button" disabled={busy} onclick={back}>Назад</button>
              <button class="primary m-press end" type="button" disabled={busy} data-autofocus onclick={() => go("done")}>
                {builtin || image?.present ? "Дальше" : "Пропустить"} <span class="arrow" aria-hidden="true">→</span>
              </button>
            </div>
          {:else}
            <p class="t-label in" style="--i:1">готово</p>
            <h1 class="in" style="--i:2" tabindex="-1">Всё настроено</h1>
            <span class="rule m-draw" aria-hidden="true"></span>
            <dl class="summary">
              <div class="in" style="--i:3"><dt>Проект</dt><dd><code>{root.trim() || "."}</code></dd></div>
              <div class="in" style="--i:4"><dt>Модель</dt><dd>{preset.label} · <code>{model || "по умолчанию"}</code></dd></div>
              <div class="in" style="--i:5"><dt>Песочница</dt><dd>{builtin ? "встроенная (WebAssembly)" : image?.present ? "образ загружен" : "образ не загружен, можно вернуться позже через #/setup"}</dd></div>
            </dl>
            <div class="actions in" style="--i:6">
              <button class="ghost m-press" type="button" onclick={back}>Назад</button>
              <button class="primary m-press end" type="button" data-autofocus onclick={finish}>Открыть рабочее место <span class="arrow" aria-hidden="true">→</span></button>
            </div>
          {/if}

          {#if error && error !== KEY_MISSING}
            <Notice tone="danger" title="Ядро ответило ошибкой">
              <p class="verbatim">{error}</p>
            </Notice>
          {/if}
        </div>
      {/key}
    </section>
  </main>
</div>

<style>
  .setup { display: grid; grid-template-columns: 300px minmax(0, 1fr); align-items: start; min-height: 100vh; min-height: 100dvh; background: var(--bg); }
  /* the rail stays put while a tall step scrolls */
  .setup > :global(.rail) { position: sticky; top: 0; height: 100vh; height: 100dvh; overflow-y: auto; }

  /* one flat colour behind rail and sheet: no seam between them */
  .stage {
    position: relative; display: grid; place-items: center; min-height: 100vh; min-height: 100dvh; padding: var(--space-7) var(--space-6);
  }

  .sheet { width: min(620px, 100%); padding: var(--space-6) var(--space-7) var(--space-6); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-3); }

  .content { display: flex; flex-direction: column; gap: var(--space-4); animation: m-slide-right var(--dur-slow) var(--ease-out) both; }
  .content.from-left { animation-name: m-slide-left; }
  /* each block rises a beat after the previous one; nothing waits for it to be clickable */
  .in { animation: m-rise var(--dur-slow) var(--ease-out) both; animation-delay: calc(var(--i, 0) * var(--stagger)); }

  .ink-wrap { margin: calc(var(--space-3) * -1) 0 calc(var(--space-2) * -1) calc(var(--space-2) * -1); height: 92px; display: flex; align-items: flex-end; }
  .ink-wrap :global(svg) { width: 300px; }

  h1 { margin: 0; font: 400 var(--fs-3xl) / var(--lh-tight) var(--font-display); letter-spacing: var(--tracking-display); color: var(--text); text-wrap: balance; }
  h1:focus-visible { box-shadow: none; }
  .rule { display: block; width: 72px; height: 2px; margin-top: calc(var(--space-2) * -1); background: var(--mark-accent); border-radius: var(--radius-pill); animation-delay: calc(3 * var(--stagger)); }
  .lead { margin: 0; color: var(--text-muted); line-height: var(--lh-body); text-wrap: pretty; }
  code { font: 0.88em var(--font-mono); padding: 1px 6px; background: var(--surface-sunken); border: 1px solid var(--border); border-radius: var(--radius-xs); color: var(--text); }

  .plan { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-2); }
  .plan li { display: grid; grid-template-columns: auto minmax(0, 1fr); column-gap: var(--space-2); padding: var(--space-3); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); }
  .plan li > span { grid-row: span 2; font: 400 var(--fs-xl) / 1 var(--font-display); color: var(--accent-text); min-width: 1.2ch; }
  .plan b { font-size: var(--fs-sm); font-weight: 600; }
  .plan small { font-size: var(--fs-2xs); color: var(--text-muted); line-height: 1.35; }

  .form { display: flex; flex-direction: column; gap: var(--space-4); }
  .field { display: flex; flex-direction: column; gap: 6px; font-size: var(--fs-xs); color: var(--text-muted); font-weight: 500; }
  .field small { font-weight: 400; font-size: var(--fs-2xs); color: var(--text-muted); }
  .grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); }
  input:not([type="radio"]) { height: var(--control-h); padding: 0 var(--space-3); background: var(--surface); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); color: var(--text); font: var(--fs-sm) var(--font-mono); outline: none; transition: border-color var(--dur-fast) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-standard), background-color var(--dur-fast) var(--ease-standard); }
  input:not([type="radio"]):hover:not(:disabled) { border-color: var(--text-faint); }
  input:not([type="radio"]):focus-visible { border-color: var(--accent-strong); box-shadow: var(--ring); background: var(--surface-raised); }
  input:disabled { opacity: 0.6; }
  input[aria-invalid="true"] { border-color: var(--danger); }
  .invalid { display: flex; align-items: center; gap: var(--space-2); color: var(--danger); font-weight: 500; }
  .keynote { display: flex; align-items: center; gap: var(--space-2); }
  .keynote svg { width: 13px; height: 13px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.4; stroke-linecap: round; }

  /* provider cards are real radios: arrows move between them, the pick is a drawn check plus a border, not only a tint */
  .fieldnote { color: var(--text-muted); font-size: var(--fs-2xs); line-height: 1.4; }
  .narrow { width: 6rem; }
  .presets { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-2); margin: 0; padding: 0; border: 0; min-width: 0; }
  .preset { position: relative; display: flex; flex-direction: column; gap: 3px; padding: var(--space-3) var(--space-3) var(--space-3) var(--space-3); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); cursor: pointer; }
  .preset:hover { border-color: var(--border-strong); }
  .preset input { position: absolute; opacity: 0; width: 1px; height: 1px; margin: 0; pointer-events: none; }
  .preset:has(input:focus-visible) { box-shadow: var(--ring); border-color: var(--accent-strong); }
  .preset.on { border-color: var(--accent-strong); background: color-mix(in srgb, var(--accent-soft) 70%, var(--surface)); }
  .preset b { font-size: var(--fs-sm); font-weight: 600; padding-right: var(--space-5); }
  .preset small { color: var(--text-muted); font-size: var(--fs-2xs); line-height: 1.35; }
  .pick { position: absolute; top: var(--space-3); right: var(--space-3); display: grid; place-items: center; width: 18px; height: 18px; border: 1.5px solid var(--border-strong); border-radius: 50%; background: var(--surface-raised); transition: background-color var(--dur-fast) var(--ease-standard), border-color var(--dur-fast) var(--ease-standard); }
  .pick svg { width: 12px; height: 12px; fill: none; stroke: var(--on-accent); stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round; transform: scale(0); transition: transform var(--dur-base) var(--ease-spring); }
  .preset.on .pick { background: var(--mark-accent); border-color: var(--mark-accent); }
  .preset.on .pick svg { transform: scale(1); }
  .tags { display: flex; gap: var(--space-1); margin-top: var(--space-1); }
  .tag { font: var(--fs-2xs) / 1.6 var(--font-mono); padding: 0 6px; border: 1px solid var(--border); border-radius: var(--radius-pill); color: var(--text-muted); background: var(--surface-raised); }
  .tag.soft { border-color: color-mix(in srgb, var(--success) 35%, var(--border)); color: var(--success); }
  .presets:disabled .preset { cursor: default; opacity: 0.7; }

  .checks { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-2); }
  .checks:empty { display: none; }

  .pull { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2) var(--space-3); }
  .bar { position: relative; display: block; flex: 1 1 160px; height: 3px; overflow: hidden; background: var(--surface-sunken); border-radius: var(--radius-pill); }
  .bar span { position: absolute; inset: 0 auto 0 0; width: 40%; background: var(--mark-accent); border-radius: inherit; animation: pull calc(var(--dur-slower) * 2) var(--ease-in-out) infinite; }
  @keyframes pull { from { transform: translateX(-100%); } to { transform: translateX(250%); } }
  .pull .hint { flex-basis: 100%; }

  .summary { margin: 0; display: flex; flex-direction: column; border-top: 1px solid var(--border); }
  .summary div { display: grid; grid-template-columns: 120px minmax(0, 1fr); gap: var(--space-3); padding: var(--space-3) 0; border-bottom: 1px solid var(--border); }
  .summary dt { font-size: var(--fs-xs); color: var(--text-muted); }
  .summary dd { margin: 0; font-size: var(--fs-sm); overflow-wrap: anywhere; }

  .hint { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); line-height: 1.5; }

  .actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin-top: var(--space-2); }
  .end { margin-left: auto; }
  button { display: inline-flex; align-items: center; justify-content: center; gap: var(--space-2); height: var(--control-h); border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: 500; cursor: pointer; white-space: nowrap; }
  .primary { padding: 0 var(--space-5); background: var(--text); color: var(--text-inverse); border: 0; box-shadow: var(--shadow-1); }
  .primary:hover:not(:disabled) { background: color-mix(in srgb, var(--text) 86%, var(--accent)); }
  .secondary { padding: 0 var(--space-4); background: var(--accent-soft); color: var(--accent-text); border: 1px solid color-mix(in srgb, var(--accent-strong) 40%, var(--border)); }
  .secondary:hover:not(:disabled) { border-color: var(--accent-strong); }
  .ghost { padding: 0 var(--space-4); background: none; border: 1px solid var(--border-strong); color: var(--text-muted); }
  .ghost:hover:not(:disabled) { color: var(--text); border-color: var(--text-faint); }
  button:disabled { opacity: 0.5; cursor: default; }
  button[aria-busy="true"] { opacity: 1; cursor: progress; }
  button:focus-visible { box-shadow: var(--ring); border-radius: var(--radius-sm); }
  .arrow { display: inline-block; transition: transform var(--dur-fast) var(--ease-out); }
  button:hover:not(:disabled) .arrow { transform: translateX(3px); }
  .spin { display: inline-grid; }
  .primary .spin { color: var(--text-inverse); }
  .primary .spin :global(.mark) { color: inherit; }

  .sr-only { position: absolute; width: 1px; height: 1px; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

  /* the indeterminate bar is decoration: it stands still when motion is reduced or off */
  @media (prefers-reduced-motion: reduce) { .bar span { animation: none; transform: none; } }
  :global(:root[data-motion="off"]) .bar span { animation: none; transform: none; }

  @media (max-width: 820px) {
    .setup { grid-template-columns: 1fr; grid-template-rows: auto 1fr; }
    .setup > :global(.rail) { position: static; height: auto; overflow: visible; }
    .stage { min-height: 0; }
    .stage { padding: var(--space-5) var(--space-4); place-items: start center; }
    .sheet { padding: var(--space-5); }
  }
  @media (max-width: 560px) {
    .plan, .presets, .grid { grid-template-columns: 1fr; }
    .summary div { grid-template-columns: 1fr; gap: 2px; }
  }
</style>
