<script lang="ts">
  // first-run setup. functional baseline: every step talks to the real core and shows its real answer.
  // the visual design (motion, calligraphy, palette work) is layered on top of this logic, see lib/setup.ts for state
  import { runDoctor, runImagePull, runImageStatus, runInit, runProviderAdd, type ImageStatus } from "../lib/api";
  import { isFailure, type DoctorOk } from "../lib/types";
  import { formatBytes, loadSetup, providerPresets, saveSetup, steps, type StepId } from "../lib/setup";

  interface Props {
    onfinish: () => void;
  }
  let { onfinish }: Props = $props();

  const saved = loadSetup();
  let step = $state<StepId>("welcome");
  let root = $state(saved.root);
  const first = providerPresets.find((p) => p.id === saved.provider) ?? providerPresets[0]!;
  let presetId = $state(first.id);
  const preset = $derived(providerPresets.find((p) => p.id === presetId) ?? first);
  let baseUrl = $state(first.baseUrl);
  let model = $state(saved.model ?? first.models[0] ?? "");
  let key = $state("");
  let busy = $state(false);
  let error = $state("");
  let note = $state("");
  let doctor = $state<DoctorOk | null>(null);
  let image = $state<ImageStatus | null>(null);

  const index = $derived(steps.findIndex((s) => s.id === step));

  function choose(id: string) {
    presetId = id;
    const next = providerPresets.find((p) => p.id === id) ?? providerPresets[0]!;
    baseUrl = next.baseUrl;
    model = next.models[0] ?? "";
  }

  function go(to: StepId) {
    error = "";
    note = "";
    step = to;
    if (to === "environment") void checkEnvironment();
    if (to === "sandbox") void checkImage();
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
    if (!preset.keyless && !key.trim()) {
      error = "нужен ключ провайдера";
      return;
    }
    busy = true;
    error = "";
    const result = await runProviderAdd(root.trim() || ".", {
      name: preset.id,
      baseUrl: baseUrl.trim(),
      protocol: preset.protocol,
      model: model.trim(),
      key: key.trim(),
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

  async function pullImage() {
    busy = true;
    error = "";
    const result = await runImagePull(root.trim() || ".");
    busy = false;
    if (isFailure(result)) error = result.error;
    else {
      note = `образ загружен (${formatBytes(result.bytes)})`;
      await checkImage();
    }
  }

  function finish() {
    saveSetup({ done: true, root: root.trim() || ".", provider: preset.id, model: model.trim() });
    onfinish();
  }
</script>

<div class="setup">
  <aside class="rail">
    <span class="brand">isocode<span>/</span></span>
    <ol>
      {#each steps as item, i (item.id)}
        <li class:now={i === index} class:done={i < index}>
          <span class="n">{i < index ? "✓" : i + 1}</span>
          <span><b>{item.title}</b><small>{item.hint}</small></span>
        </li>
      {/each}
    </ol>
  </aside>

  <main class="stage">
    {#key step}
      <section class="card m-rise">
        {#if step === "welcome"}
          <p class="t-label">первый запуск</p>
          <h1>Настроим рабочее место</h1>
          <p class="lead">Проект, модель и изолированная песочница. Ключи остаются на этом компьютере, в файле с правами только для вас.</p>
          <button class="primary m-press" onclick={() => go("project")}>Начать</button>
        {:else if step === "project"}
          <p class="t-label">шаг 1</p>
          <h1>Проект</h1>
          <p class="lead">Папка git-репозитория. Харнес создаст в ней config.yaml и локальную базу в <code>.harness/</code>.</p>
          <label>Путь к проекту<input bind:value={root} placeholder="." spellcheck="false" /></label>
          <div class="row"><button class="primary m-press" disabled={busy} onclick={() => void createProject()}>{busy ? "Создаю…" : "Создать конфигурацию"}</button></div>
        {:else if step === "provider"}
          <p class="t-label">шаг 2</p>
          <h1>Модель</h1>
          <div class="presets">
            {#each providerPresets as p (p.id)}
              <button class="preset m-press" class:on={p.id === presetId} onclick={() => choose(p.id)}><b>{p.label}</b><small>{p.note}</small></button>
            {/each}
          </div>
          <label>Адрес API<input bind:value={baseUrl} spellcheck="false" /></label>
          <label>Модель<input bind:value={model} list="models" spellcheck="false" placeholder="id модели" /></label>
          <datalist id="models">{#each preset.models as m (m)}<option value={m}></option>{/each}</datalist>
          {#if !preset.keyless}<label>Ключ<input type="password" bind:value={key} autocomplete="off" placeholder="sk-…" /></label>{/if}
          <div class="row"><button class="primary m-press" disabled={busy} onclick={() => void saveProvider()}>{busy ? "Сохраняю…" : "Сохранить"}</button></div>
        {:else if step === "environment"}
          <p class="t-label">шаг 3</p>
          <h1>Среда</h1>
          {#if busy}<p class="lead">Проверяю связь с провайдером…</p>{/if}
          {#if doctor}
            <ul class="checks">
              <li class:bad={!doctor.runtime}>контейнерный исполнитель: <b>{doctor.runtime ?? "не найден"}</b></li>
              {#each doctor.providers as p (p.name)}<li class:bad={!p.alive}>провайдер {p.name}: <b>{p.alive ? "отвечает" : "не отвечает"}</b></li>{/each}
            </ul>
          {/if}
          <div class="row">
            <button class="primary m-press" disabled={busy} onclick={() => go("sandbox")}>Дальше</button>
            <button class="ghost m-press" disabled={busy} onclick={() => void checkEnvironment()}>Проверить ещё раз</button>
          </div>
        {:else if step === "sandbox"}
          <p class="t-label">шаг 4</p>
          <h1>Песочница</h1>
          {#if image}
            <p class="lead">Образ <code>{image.image}</code>: <b>{image.runtime === null ? "нет Docker или Podman" : image.present ? "загружен" : "не загружен"}</b></p>
            {#if image.runtime && !image.present}
              <div class="row"><button class="primary m-press" disabled={busy || !image.image_url} onclick={() => void pullImage()}>{busy ? "Загружаю…" : "Загрузить образ"}</button></div>
              {#if !image.image_url}<p class="hint">Адрес образов не задан в config.yaml (sandbox.image_url). Образ можно собрать скриптом scripts/build-sandbox-image.sh.</p>{/if}
            {/if}
            {#if image.runtime === null}<p class="hint">Без контейнеров команды исполнителя не изолированы. Установите Docker или Podman и вернитесь на этот шаг.</p>{/if}
          {:else if busy}<p class="lead">Проверяю образ…</p>{/if}
          <div class="row"><button class="primary m-press" disabled={busy} onclick={() => go("done")}>{image?.present ? "Дальше" : "Пропустить"}</button></div>
        {:else}
          <p class="t-label">готово</p>
          <h1>Всё настроено</h1>
          <p class="lead">Проект <code>{root}</code>, модель <code>{model || "по умолчанию"}</code>.</p>
          <button class="primary m-press" onclick={finish}>Открыть рабочее место</button>
        {/if}
        {#if error}<p class="error" role="alert">{error}</p>{/if}
        {#if note}<p class="hint">{note}</p>{/if}
      </section>
    {/key}
  </main>
</div>

<style>
  .setup { display: grid; grid-template-columns: 300px minmax(0, 1fr); min-height: 100vh; min-height: 100dvh; background: var(--bg); }
  .rail { display: flex; flex-direction: column; gap: var(--space-6); padding: var(--space-6); background: var(--surface); border-right: 1px solid var(--border); }
  .brand { font-size: var(--fs-xl); font-weight: 700; letter-spacing: -0.07em; }
  .brand span { color: var(--accent); }
  ol { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-3); }
  li { display: flex; gap: var(--space-3); align-items: flex-start; color: var(--text-faint); }
  li.now { color: var(--text); }
  li.done { color: var(--text-muted); }
  .n { display: grid; place-items: center; width: 24px; height: 24px; border: 1px solid var(--border-strong); border-radius: 50%; font-size: var(--fs-xs); flex: none; }
  li.now .n { background: var(--accent); border-color: var(--accent-strong); color: var(--on-accent); }
  li b { display: block; font-size: var(--fs-sm); font-weight: 500; }
  li small { font-size: var(--fs-2xs); }
  .stage { display: grid; place-items: center; padding: var(--space-6); }
  .card { width: min(560px, 100%); display: flex; flex-direction: column; gap: var(--space-4); padding: var(--space-6); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-2); }
  h1 { margin: 0; font: 400 var(--fs-3xl, 34px) / 1.05 var(--font-display); letter-spacing: var(--tracking-tight); }
  .lead { margin: 0; color: var(--text-muted); line-height: var(--lh-body); }
  .lead b, .checks b { color: var(--text); font-weight: 500; }
  code { font: 0.88em var(--font-mono); padding: 1px 6px; background: var(--surface-sunken); border: 1px solid var(--border); border-radius: var(--radius-xs); }
  label { display: flex; flex-direction: column; gap: 6px; font-size: var(--fs-xs); color: var(--text-muted); }
  input { height: var(--control-h); padding: 0 var(--space-3); background: var(--surface); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); color: var(--text); font: var(--fs-sm) var(--font-mono); outline: none; }
  input:focus-visible { border-color: var(--accent-strong); box-shadow: var(--ring); }
  .presets { display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-2); }
  .preset { display: flex; flex-direction: column; gap: 3px; padding: var(--space-3); text-align: left; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-sm); cursor: pointer; }
  .preset.on { border-color: var(--accent-strong); background: var(--accent-soft); }
  .preset small { color: var(--text-muted); font-size: var(--fs-2xs); line-height: 1.35; }
  .row { display: flex; gap: var(--space-3); }
  .primary { height: var(--control-h); padding: 0 var(--space-5); background: var(--text); color: var(--text-inverse); border: 0; border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: 500; cursor: pointer; }
  .primary:disabled { opacity: 0.5; cursor: default; }
  .ghost { height: var(--control-h); padding: 0 var(--space-4); background: none; border: 1px solid var(--border-strong); border-radius: var(--radius-sm); color: var(--text-muted); cursor: pointer; }
  .checks { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: var(--space-2); font-size: var(--fs-sm); }
  .checks li { color: var(--success); }
  .checks li.bad { color: var(--danger); }
  .hint { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); line-height: 1.5; }
  .error { margin: 0; padding: var(--space-3); background: var(--danger-soft); color: var(--danger); border-radius: var(--radius-sm); font-size: var(--fs-sm); }
  @media (max-width: 820px) { .setup { grid-template-columns: 1fr; } .rail { display: none; } }
</style>
