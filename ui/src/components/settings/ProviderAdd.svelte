<script lang="ts">
  // «Добавить провайдера»: protocol, address, key, model, then a mandatory check (`provider test` on unsaved values) that
  // shows latency, how many models answered and, if asked, a one-token probe. only a check that passed for exactly these
  // values turns «Сохранить» on. the key lives in this form until the provider is saved or the dialog closes, then it is cleared
  import { onDestroy, onMount, tick } from "svelte";
  import { dialog } from "../../lib/dialog";
  import { runProviderAdd } from "../../lib/api";
  import { providerTest } from "../../lib/modelsApi";
  import {
    isLocalUrl, modelsWord, reasonHint, reasonText, suggestName, testSummary, uniqueProviderName, validUrl,
    type CoreFailure, type Protocol, type TestOk,
  } from "../../lib/models";
  import { providerPresets } from "../../lib/setup";

  interface Props {
    root: string;
    // names already in the config: a new provider must not replace one
    taken: string[];
    // browser preview: fill in demo values and run the check
    demo?: boolean;
    onadded: (name: string) => void;
    onclose: () => void;
  }
  let { root, taken, demo = false, onadded, onclose }: Props = $props();

  const presets = providerPresets.filter((p) => p.kind === "provider");
  type PresetId = "anthropic" | "openai" | "selfhosted";

  let presetId = $state<PresetId>("anthropic");
  let protocol = $state<Protocol>("anthropic");
  let url = $state(presets[0]!.baseUrl);
  let key = $state("");
  let showKey = $state(false);
  let model = $state("");
  let probe = $state(false);
  let step = $state<{ phase: "idle" | "testing" | "ok" | "bad"; ok?: TestOk; bad?: CoreFailure }>({ phase: "idle" });
  // the values the passed check was made with
  let tested = $state("");
  let saving = $state(false);
  let saveError = $state("");
  let said = $state("");
  let testBtn = $state<HTMLButtonElement>();
  let saveBtn = $state<HTMLButtonElement>();
  let urlTouched = $state(false);

  const preset = $derived(presets.find((p) => p.id === presetId)!);
  const local = $derived(isLocalUrl(url.trim()));
  const keyless = $derived(presetId === "selfhosted" && protocol === "ollama");
  const keyNeeded = $derived(!keyless && !local && !preset.keyless);
  const urlBad = $derived(urlTouched && !validUrl(url));
  const name = $derived(uniqueProviderName(suggestName(presetId, protocol, url.trim()), taken));
  const signature = $derived(`${presetId}\u0000${protocol}\u0000${url.trim()}\u0000${key}\u0000${model.trim()}`);
  const canTest = $derived(validUrl(url) && (!keyNeeded || key.trim() !== "") && step.phase !== "testing" && !saving);
  const passed = $derived(step.phase === "ok" && tested === signature);
  const busy = $derived(step.phase === "testing" || saving);

  // an edit throws the old result away: it described other values
  function edited() {
    if (step.phase !== "testing") step = { phase: "idle" };
    saveError = "";
  }

  function pickPreset(id: PresetId) {
    presetId = id;
    const p = presets.find((x) => x.id === id)!;
    protocol = id === "selfhosted" ? "ollama" : p.protocol;
    url = p.baseUrl;
    // a key typed for another kind must not travel to this one
    key = "";
    urlTouched = false;
    edited();
  }

  function pickProtocol(p: Protocol) {
    protocol = p;
    if (p === "ollama") key = "";
    edited();
  }

  async function runTest() {
    urlTouched = true;
    if (!canTest) return;
    step = { phase: "testing" };
    said = "Проверяем провайдера.";
    const sent = signature;
    const result = await providerTest(root, { baseUrl: url.trim(), protocol, key, model: model.trim(), probe });
    // an edit during the call made this answer about other values
    if (sent !== signature) return;
    if (result.ok) {
      // a model left empty takes the first one the server offered, so the saved provider has something to run
      if (!model.trim() && result.models[0]) model = result.models[0];
      step = { phase: "ok", ok: result };
      tested = signature;
      said = `Проверка прошла. ${testSummary(result)}.`;
    } else {
      step = { phase: "bad", bad: result };
      said = `Проверка не прошла. ${reasonText(result.reason)}.`;
    }
    // the button that was pressed went disabled and dropped the focus: it goes to the next thing to do
    await tick();
    (passed ? saveBtn : testBtn)?.focus();
  }

  async function save() {
    if (!passed || saving) return;
    saving = true;
    saveError = "";
    const result = await runProviderAdd(root, { name, baseUrl: url.trim(), protocol, model: model.trim(), key: key.trim(), maxConcurrency: preset.concurrency, keepOthers: true });
    saving = false;
    // the core has the key now, nothing here keeps it
    key = "";
    if (!result.ok) {
      saveError = result.error;
      step = { phase: "idle" };
      await tick();
      testBtn?.focus();
      return;
    }
    onadded(name);
  }

  function primary() {
    if (passed) void save();
    else void runTest();
  }

  function onkeydown(e: KeyboardEvent) {
    if (e.key === "Enter" && !e.isComposing && e.target instanceof HTMLInputElement && e.target.type !== "checkbox") {
      e.preventDefault();
      primary();
    }
  }

  onMount(() => {
    if (!demo) return;
    // the demo fills the form with a key-shaped placeholder and runs the check once
    url = "https://api.anthropic.com";
    key = "sk-ant-demo-0000";
    probe = true;
    void tick().then(runTest);
  });
  onDestroy(() => (key = ""));

  // the answer lands below the fold of a tall form: it scrolls itself into view
  const intoView = (node: HTMLElement) => void queueMicrotask(() => node.scrollIntoView({ block: "nearest" }));

  const probeLine = $derived.by(() => {
    const p = step.ok?.probe;
    if (!p) return null;
    return p.ok ? { ok: true, text: `Пробный запрос на один токен: ответ за ${p.ms} мс` } : { ok: false, text: `Пробный запрос не прошёл${p.error ? `: ${p.error}` : ""}` };
  });
</script>

<div class="scrim" aria-hidden="true"></div>
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div class="dlg" role="dialog" aria-modal="true" aria-labelledby="pa-h" tabindex="-1" use:dialog={{ onclose, busy }} {onkeydown}>
  <header>
    <span class="tile"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg></span>
    <div>
      <h2 id="pa-h">Добавить провайдера</h2>
      <p>Сначала проверка: сохранить можно только то, что ответило.</p>
    </div>
    <button class="x" type="button" aria-label="Закрыть" disabled={busy} onclick={onclose}><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 7l10 10M17 7 7 17" /></svg></button>
  </header>

  <div class="body">
    <div class="field" role="radiogroup" aria-label="Тип провайдера">
      <span class="lbl">Тип</span>
      <div class="seg wide">
        {#each presets as p (p.id)}
          <button type="button" role="radio" aria-checked={presetId === p.id} disabled={busy} onclick={() => pickPreset(p.id as PresetId)}>{p.label}</button>
        {/each}
      </div>
      <span class="hint">{preset.note}</span>
    </div>

    {#if presetId === "selfhosted"}
      <div class="field" role="radiogroup" aria-label="Протокол сервера">
        <span class="lbl">Протокол</span>
        <div class="seg">
          <button type="button" role="radio" aria-checked={protocol === "ollama"} disabled={busy} onclick={() => pickProtocol("ollama")}>Ollama</button>
          <button type="button" role="radio" aria-checked={protocol === "openai"} disabled={busy} onclick={() => pickProtocol("openai")}>OpenAI-совместимый</button>
        </div>
      </div>
    {/if}

    <label class="field">
      <span class="lbl">Адрес API</span>
      <input class="input mono" bind:value={url} disabled={busy} spellcheck="false" autocomplete="off" oninput={edited} onblur={() => (urlTouched = true)} aria-invalid={urlBad} aria-describedby={urlBad ? "pa-url-err" : undefined} data-autofocus />
      {#if urlBad}<span class="err-line" id="pa-url-err" role="alert"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4 3 20h18z M12 10v4 M12 17v.01" /></svg>Нужен адрес, начинающийся с http:// или https://.</span>{/if}
    </label>

    {#if !keyless}
      <div class="field">
        <label class="lbl" for="pa-key">Ключ{#if !keyNeeded}<span class="opt"> · не обязателен для сервера у вас</span>{/if}</label>
        <div class="keybox">
          <input id="pa-key" class="input mono" type={showKey ? "text" : "password"} bind:value={key} disabled={busy} autocomplete="off" spellcheck="false" placeholder="sk-…" oninput={edited} aria-describedby="pa-key-note" />
          <button class="eye" type="button" aria-label={showKey ? "Скрыть ключ" : "Показать ключ"} aria-pressed={showKey} disabled={busy} onclick={() => (showKey = !showKey)}>
            <svg class="ico" viewBox="0 0 24 24" aria-hidden="true">
              <path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6-10-6-10-6z" /><circle cx="12" cy="12" r="3" />
              {#if !showKey}<path d="M4 4l16 16" />{/if}
            </svg>
          </button>
        </div>
        <span class="hint" id="pa-key-note">Уходит в ядро один раз и хранится в файле с правами только для вас.</span>
      </div>
    {/if}

    <label class="field">
      <span class="lbl">Модель по умолчанию</span>
      <input class="input mono" bind:value={model} list="pa-models" disabled={busy} spellcheck="false" autocomplete="off" placeholder={step.ok?.models.length ? "выберите из списка" : "можно оставить пустой: возьмём первую от сервера"} oninput={edited} />
      <datalist id="pa-models">{#each step.ok?.models ?? [] as m (m)}<option value={m}></option>{/each}</datalist>
    </label>

    <label class="probe">
      <input type="checkbox" bind:checked={probe} disabled={busy} />
      <span>Пробный запрос на один токен<small>Покажет, что модель отвечает, а не только что сервер жив. Тратит пару токенов.</small></span>
    </label>

    {#if step.phase === "testing"}
      <div class="snote busy" role="status" use:intoView>
        <svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>
        <span class="n-title">Проверяем…</span>
        <span class="n-body">{probe ? "Адрес, ключ, список моделей и пробный запрос." : "Адрес, ключ и список моделей."} Не больше 10 секунд на запрос.</span>
      </div>
    {:else if step.phase === "ok" && step.ok}
      <div class="result m-rise" role="status" use:intoView>
        <div class="head"><svg class="ico check" viewBox="0 0 24 24" aria-hidden="true"><path pathLength="1" d="M5 12.5 10 17 19 7" /></svg><b>Сервер отвечает</b>{#if !passed}<span class="stale">значения изменились</span>{/if}</div>
        <ul class="facts">
          <li class="m-pop" style="--i:0"><b class="num">{step.ok.latencyMs}</b><span>мс на ответ</span></li>
          <li class="m-pop" style="--i:1">{#if step.ok.source === "hint"}<b>встроен</b><span>список подсказок</span>{:else}<b class="num">{step.ok.modelsCount}</b><span>{modelsWord(step.ok.modelsCount)}</span>{/if}</li>
          {#if probeLine}<li class="m-pop" class:bad={!probeLine.ok} style="--i:2"><b class="num">{step.ok.probe?.ok ? `${step.ok.probe.ms} мс` : "нет"}</b><span>{probeLine.ok ? "пробный запрос" : "проба не прошла"}</span></li>{/if}
        </ul>
        {#if step.ok.source === "hint"}<p class="note">Сервер не отдал список моделей, показаны встроенные подсказки. Название модели лучше вписать вручную.</p>{/if}
        {#if probeLine && !probeLine.ok}<p class="note warn">{probeLine.text}. Провайдера всё равно можно сохранить.</p>{/if}
      </div>
    {:else if step.phase === "bad" && step.bad}
      <div class="snote err" role="alert" use:intoView>
        <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
        <span class="n-title">{reasonText(step.bad.reason)}</span>
        {#if step.bad.error && step.bad.error !== reasonText(step.bad.reason)}<code class="core">{step.bad.error}</code>{/if}
        {#if reasonHint(step.bad.reason)}<span class="n-body">{reasonHint(step.bad.reason)}</span>{/if}
      </div>
    {/if}

    {#if saveError}
      <div class="snote err" role="alert">
        <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
        <span class="n-title">Не удалось сохранить</span>
        <code class="core">{saveError}</code>
        <span class="n-body">Ключ из поля убран: впишите его снова и проверьте ещё раз.</span>
      </div>
    {/if}
  </div>

  <p class="sr" role="status" aria-live="polite">{said}</p>
  <footer>
    <span class="foot">{#if passed}Сохраним как <code>{name}</code>{:else}Сохранить можно после проверки{/if}</span>
    <button class="btn btn-ghost" type="button" disabled={busy} onclick={onclose}>Отмена</button>
    <button class="btn m-press" bind:this={testBtn} type="button" disabled={!canTest} aria-busy={step.phase === "testing"} onclick={() => void runTest()}>
      {#if step.phase === "testing"}<svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>Проверяем…{:else}{step.phase === "idle" ? "Проверить" : "Проверить ещё раз"}{/if}
    </button>
    <button class="btn btn-primary m-press" bind:this={saveBtn} class:ready={passed} type="button" disabled={!passed || saving} aria-busy={saving} onclick={() => void save()}>
      {#if saving}<svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>Сохраняем…{:else}Сохранить{/if}
    </button>
  </footer>
</div>

<style>
  .scrim { position: fixed; inset: 0; z-index: var(--z-modal); background: var(--overlay); animation: m-fade var(--dur-base) var(--ease-standard) both; }
  .dlg { position: fixed; z-index: var(--z-modal); left: 0; right: 0; top: min(var(--dialog-top), 6vh); margin: 0 auto; width: min(580px, 100% - var(--space-6)); max-height: calc(100dvh - min(var(--dialog-top), 6vh) - var(--space-5)); display: flex; flex-direction: column; background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-3); animation: m-scale var(--dur-base) var(--ease-out) both; outline: none; }
  header { display: flex; gap: var(--space-3); align-items: flex-start; padding: var(--space-5) var(--space-5) 0; }
  h2 { margin: 0; font: 400 var(--fs-xl) / var(--lh-snug) var(--font-display); letter-spacing: var(--tracking-tight); }
  header p { margin: var(--space-1) 0 0; font-size: var(--fs-sm); color: var(--text-muted); }
  .x { margin-left: auto; flex: none; display: grid; place-items: center; width: var(--control-h); height: var(--control-h); border: 1px solid transparent; border-radius: var(--radius-sm); background: transparent; color: var(--text-muted); cursor: pointer; }
  .x:hover:not(:disabled) { color: var(--text); border-color: var(--border); background: var(--surface); }
  .x:focus-visible { box-shadow: var(--ring); }
  .x:disabled { opacity: 0.5; cursor: not-allowed; }
  .body { display: grid; gap: var(--space-4); padding: var(--space-5); overflow-y: auto; min-height: 0; }
  .field { display: grid; gap: var(--space-1); font-size: var(--fs-sm); min-width: 0; align-content: start; }
  .lbl { font-weight: 500; }
  .opt { font-weight: 400; color: var(--text-muted); font-size: var(--fs-xs); }
  .hint { font-size: var(--fs-xs); color: var(--text-muted); }
  .input:focus-visible { border-color: var(--accent-strong); box-shadow: var(--ring); outline: none; }
  .input:disabled { background: var(--surface-sunken); color: var(--text-muted); }
  .seg.wide { display: flex; }
  .seg.wide button { flex: 1; justify-content: center; }
  .seg button:focus-visible { box-shadow: var(--ring); }
  .err-line { display: flex; gap: var(--space-1); align-items: flex-start; font-size: var(--fs-xs); color: var(--danger); }
  .err-line .ico { width: 0.875rem; height: 0.875rem; margin-top: 2px; }
  .keybox { position: relative; }
  .keybox .input { padding-right: calc(var(--control-h) + var(--space-1)); }
  .eye { position: absolute; right: 2px; top: 2px; bottom: 2px; width: calc(var(--control-h) - 4px); display: grid; place-items: center; border: 0; border-radius: var(--radius-xs); background: none; color: var(--text-muted); cursor: pointer; }
  .eye:hover:not(:disabled) { color: var(--text); background: var(--surface-sunken); }
  .eye:focus-visible { box-shadow: var(--ring); }

  .probe { display: flex; gap: var(--space-3); align-items: flex-start; font-size: var(--fs-sm); cursor: pointer; }
  .probe input { appearance: none; margin: 3px 0 0; flex: none; width: 1rem; height: 1rem; border: 1px solid var(--border-strong); border-radius: var(--radius-xs); background: var(--surface-raised); display: grid; place-items: center; cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard); }
  .probe input:checked { background: var(--text); border-color: var(--text); }
  .probe input:checked::after { content: ""; width: 0.55rem; height: 0.3rem; border: 2px solid var(--text-inverse); border-top: 0; border-right: 0; transform: translateY(-1px) rotate(-45deg); }
  .probe input:focus-visible { box-shadow: var(--ring); }
  .probe input:disabled { opacity: 0.55; cursor: not-allowed; }
  .probe small { display: block; color: var(--text-muted); font-size: var(--fs-xs); }

  .snote.busy { border-left-color: var(--accent); }
  .snote.busy > .spin { color: var(--accent-strong); }
  .result { display: grid; gap: var(--space-3); padding: var(--space-3) var(--space-4); border: 1px solid color-mix(in oklab, var(--success) 40%, transparent); border-left: 3px solid var(--success); border-radius: var(--radius-sm); background: var(--success-soft); }
  .head { display: flex; align-items: center; gap: var(--space-2); font-size: var(--fs-sm); }
  .head .ico { color: var(--success); }
  .stale { margin-left: auto; font-size: var(--fs-xs); color: var(--warning); }
  .check path { stroke-dasharray: 1 1; animation: m-ink var(--dur-slow) var(--ease-out) both; }
  .facts { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: var(--space-2); }
  .facts li { display: grid; gap: 1px; min-width: 6.5rem; padding: var(--space-2) var(--space-3); border: 1px solid var(--border); border-radius: var(--radius-sm); background: var(--surface-raised); }
  .facts b { font: 400 var(--fs-xl) / 1.1 var(--font-display); letter-spacing: var(--tracking-tight); }
  .facts span { font-size: var(--fs-xs); color: var(--text-muted); }
  .facts li.bad { background: var(--warning-soft); border-color: color-mix(in oklab, var(--warning) 40%, transparent); }
  .num { font-variant-numeric: tabular-nums; }
  .note { margin: 0; font-size: var(--fs-xs); color: var(--text-muted); }
  .note.warn { color: var(--warning); }

  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  footer { display: flex; align-items: center; gap: var(--space-2); padding: var(--space-3) var(--space-5); border-top: 1px solid var(--border); background: var(--surface); border-radius: 0 0 var(--radius-lg) var(--radius-lg); }
  .foot { margin-right: auto; font-size: var(--fs-xs); color: var(--text-muted); min-width: 0; }
  .foot code { color: var(--text); }
  .btn:focus-visible { box-shadow: var(--ring); }
  .btn-primary.ready { animation: pop var(--dur-slow) var(--ease-spring) both; }
  @keyframes pop { from { transform: scale(0.94); } }
  @media (max-width: 560px) { footer { flex-wrap: wrap; } .foot { flex-basis: 100%; } }
</style>
