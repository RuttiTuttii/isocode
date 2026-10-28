<script lang="ts">
  // «Провайдеры» in the «Модель» section: every saved provider with a live status dot (checked with `provider test` when the
  // section opens and on the button), its default model, its fallback, and the actions: check, make primary, switch off or on,
  // remove (with a question), download a model (ollama). «Добавить провайдера» opens the add flow. the lists and the rows come
  // from the model store, so the chat picker follows every change made here. keys never show: the webview does not have them
  import { onMount, tick } from "svelte";
  import { flip } from "svelte/animate";
  import { slide } from "svelte/transition";
  import { inTauri } from "../../lib/env";
  import { motionLevel } from "../../lib/motion";
  import { modelStore } from "../../lib/models.svelte";
  import {
    PROTOCOL_LABEL, fallbackChoices, hostOf, impactOf, isLocalProvider, modelOptions, primaryName, reasonHint, reasonText, testSummary,
    type ProviderRow, type Source,
  } from "../../lib/models";
  import { providerRemove, providerSet, providerTest, type ProviderPatch } from "../../lib/modelsApi";
  import { modelsPreview } from "../../lib/preview";
  import { projects } from "../../lib/projectStore.svelte";
  import ProviderAdd from "./ProviderAdd.svelte";
  import ProviderConfirm from "./ProviderConfirm.svelte";
  import ProviderPull from "./ProviderPull.svelte";

  type Check = { phase: "checking" | "ok" | "bad"; summary: string; models: string[]; source: Source; reason: string; error: string };

  let root = $state("");
  let checks = $state<Record<string, Check>>({});
  let busy = $state<Record<string, boolean>>({});
  // "сохранено" next to a select for a moment
  let saved = $state<Record<string, string>>({});
  let failed = $state<Record<string, string>>({});
  // what `provider set --fallback` stored, in case `provider list` does not report it back
  let seen = $state<Record<string, string>>({});
  let flash = $state("");
  let said = $state("");
  let adding = $state(false);
  let demo = $state(false);
  let pulling = $state("");
  let confirm = $state<{ kind: "remove" | "disable"; name: string } | null>(null);
  let alive = true;
  let host = $state<HTMLElement>();

  const rows = $derived(modelStore.rows);
  const eff = $derived(rows.map((r) => ({ ...r, fallback: seen[r.name] ?? r.fallback })));
  const primary = $derived(primaryName(rows));
  const loading = $derived(modelStore.rowsStatus === "idle" || (modelStore.rowsStatus === "loading" && rows.length === 0));
  const checking = $derived(Object.values(checks).some((c) => c.phase === "checking"));

  // motion levels like everywhere: the list slides and reorders only at "full"
  const dur = (ms: number) => (motionLevel() === "full" ? ms : 0);

  async function check(name: string) {
    checks[name] = { phase: "checking", summary: "", models: [], source: "live", reason: "", error: "" };
    const r = await providerTest(root, { name });
    if (!alive) return;
    checks[name] = r.ok
      ? { phase: "ok", summary: testSummary(r).replace("Сервер отвечает за", "Отвечает за"), models: r.models, source: r.source, reason: "", error: "" }
      : { phase: "bad", summary: "", models: [], source: "none", reason: r.reason, error: r.error };
  }

  async function checkAll(onlyActive = true) {
    const names = rows.filter((r) => r.active || !onlyActive).map((r) => r.name);
    if (names.length === 0) return;
    said = "Проверяем провайдеров.";
    await Promise.all(names.map(check));
    if (!alive) return;
    const ok = names.filter((n) => checks[n]?.phase === "ok").length;
    said = `Проверка закончена: отвечают ${ok} из ${names.length}.`;
  }

  async function start() {
    await projects.ready;
    root = modelStore.root || projects.root || projects.userRoot || ".";
    modelStore.use(root);
    await modelStore.ensure();
    // the saved config may have changed since the chat read it
    await modelStore.loadRows();
    if (!alive) return;
    void checkAll();
    const pv = inTauri() ? null : modelsPreview();
    if (!pv) return;
    demo = pv.go;
    if (pv.open === "add") adding = true;
    else if (pv.open === "pull") pulling = rows.find((r) => r.protocol === "ollama")?.name ?? "";
    else if (pv.open === "delete") {
      const target = rows.find((r) => r.name === "anthropic") ?? rows.find((r) => r.active);
      if (target) confirm = { kind: "remove", name: target.name };
    }
  }

  onMount(() => {
    void start();
    return () => (alive = false);
  });

  // the lists and rows are read again after a change; the rows come first, the network lists follow
  const reread = () => modelStore.reload();

  async function apply(name: string, patch: ProviderPatch, words: string): Promise<boolean> {
    busy[name] = true;
    delete failed[name];
    const r = await providerSet(root, name, patch);
    busy[name] = false;
    if (!r.ok) {
      failed[name] = `${reasonText(r.reason)}${r.error && r.error !== reasonText(r.reason) ? `: ${r.error}` : ""}`;
      return false;
    }
    said = words;
    return true;
  }

  function mark(name: string, what: string) {
    saved[name] = what;
    setTimeout(() => saved[name] === what && delete saved[name], 2200);
  }

  async function setModel(row: ProviderRow, model: string) {
    if (model === row.defaultModel) return;
    if (await apply(row.name, { model }, `Модель по умолчанию у ${row.name}: ${model}.`)) {
      mark(row.name, "model");
      await reread();
    }
  }

  async function setFallback(row: ProviderRow, name: string) {
    if (name === (seen[row.name] ?? row.fallback)) return;
    if (await apply(row.name, { fallback: name }, name ? `Запасной у ${row.name}: ${name}.` : `У ${row.name} запасного больше нет.`)) {
      seen[row.name] = name;
      mark(row.name, "fallback");
    }
  }

  async function makePrimary(row: ProviderRow) {
    if (await apply(row.name, { primary: true }, `${row.name} теперь основной.`)) {
      await reread();
      void tick().then(() => document.querySelector<HTMLElement>(`#prov-${CSS.escape(row.name)}`)?.scrollIntoView({ block: "nearest" }));
    }
  }

  async function toggle(row: ProviderRow) {
    if (row.active && impactOf(rows, row.name).activeLeft === 0) {
      confirm = { kind: "disable", name: row.name };
      return;
    }
    if (await apply(row.name, { active: !row.active }, row.active ? `${row.name} отключён.` : `${row.name} включён.`)) {
      await reread();
      // a provider just switched on is looked at at once
      if (!row.active) void check(row.name);
    }
  }

  // what the confirm dialog says: what the step is, and what it leaves behind
  const ask = $derived.by(() => {
    if (!confirm) return null;
    const name = confirm.name;
    const imp = impactOf(rows, name);
    const next = rows.find((r) => r.active && r.name !== name)?.name;
    const notes: { text: string; severe?: boolean }[] = [];
    if (rows.find((r) => r.name === name)?.active && imp.activeLeft === 0) {
      notes.push({ severe: true, text: "Это последний активный провайдер. Дальше задачи пойдут в офлайн-режиме, по шаблонам, без модели." });
    } else if (imp.wasPrimary && next) notes.push({ text: `Основным станет ${next}.` });
    if (confirm.kind === "remove" && imp.dependents.length) {
      notes.push({ text: `У ${imp.dependents.join(", ")} запасным был ${name}: запасной сбросится.` });
    }
    return confirm.kind === "remove"
      ? { title: `Удалить «${name}»?`, text: "Запись исчезнет из настроек. Ключ удалится из файла секретов, если им не пользуется другой провайдер.", confirm: "Удалить", danger: true, notes }
      : { title: `Отключить «${name}»?`, text: "Запись и ключ останутся, провайдера можно включить снова.", confirm: "Отключить", danger: false, notes };
  });

  async function confirmed(): Promise<string> {
    if (!confirm) return "";
    const { kind, name } = confirm;
    if (kind === "disable") {
      const r = await providerSet(root, name, { active: false });
      if (!r.ok) return `${reasonText(r.reason)}${r.error ? `: ${r.error}` : ""}`;
      said = `${name} отключён.`;
    } else {
      const r = await providerRemove(root, name);
      if (!r.ok) return `${reasonText(r.reason)}${r.error ? `: ${r.error}` : ""}`;
      for (const n of r.fallbacksCleared) seen[n] = "";
      delete checks[name];
      if (pulling === name) pulling = "";
      said = `Провайдер ${name} удалён.${r.activeLeft === 0 ? " Активных провайдеров не осталось." : ""}`;
    }
    confirm = null;
    await reread();
    return "";
  }

  async function added(name: string) {
    adding = false;
    demo = false;
    said = `Провайдер ${name} добавлен.`;
    await reread();
    flash = name;
    void check(name);
    await tick();
    document.querySelector<HTMLElement>(`#prov-${CSS.escape(name)}`)?.scrollIntoView({ block: "center", behavior: dur(1) ? "smooth" : "auto" });
    setTimeout(() => flash === name && (flash = ""), 2400);
  }

  async function pulled(name: string, model: string) {
    said = `Модель ${model} скачана.`;
    await reread();
    void check(name);
  }

  function view(row: ProviderRow): { tone: "checking" | "ok" | "hint" | "bad" | "idle"; text: string; detail: string; advice: string } {
    const c = checks[row.name];
    if (c?.phase === "checking") return { tone: "checking", text: "Проверяем…", detail: "", advice: "" };
    if (c?.phase === "ok") return { tone: c.source === "hint" ? "hint" : "ok", text: c.summary, detail: "", advice: "" };
    if (c?.phase === "bad") return { tone: "bad", text: reasonText(c.reason), detail: c.error === reasonText(c.reason) ? "" : c.error, advice: reasonHint(c.reason) };
    return { tone: "idle", text: row.active ? "Ещё не проверялся" : "Отключён: в чате его моделей нет", detail: "", advice: "" };
  }

  const liveIds = (name: string) => modelStore.providers.find((p) => p.name === name && p.source !== "none")?.models.map((m) => m.id);
</script>

<div class="prov" bind:this={host}>
  <div class="head">
    <div class="titles">
      <h3 id="prov-h">Провайдеры</h3>
      <p class="desc">Откуда берутся ответы. Основной идёт первым; если он не отвечает, задачу берёт запасной.</p>
    </div>
    <div class="acts">
      <button class="btn btn-sm" type="button" disabled={checking || rows.length === 0} aria-busy={checking} onclick={() => void checkAll(false)}>
        <svg class="ico" class:m-spin={checking} viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.3-5.6M20 4v4h-4" /></svg>Проверить все
      </button>
      <button class="btn btn-sm btn-primary m-press" type="button" disabled={loading} onclick={() => (adding = true)}>
        <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14" /></svg>Добавить провайдера
      </button>
    </div>
  </div>

  {#if loading}
    <ul class="plist" aria-hidden="true">
      {#each [0, 1, 2] as n (n)}
        <li class="prow sk"><span class="m-shimmer a"></span><span class="m-shimmer b" style="--w:{46 + n * 12}%"></span><span class="m-shimmer c"></span></li>
      {/each}
    </ul>
    <p class="sr" role="status">Читаем настройки провайдеров…</p>
  {:else if modelStore.rowsStatus === "error"}
    <div class="snote err" role="alert">
      <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
      <span class="n-title">Не удалось прочитать провайдеров</span>
      <code class="core">{modelStore.rowsError}</code>
      <div class="n-act"><button class="btn btn-sm" type="button" onclick={() => void modelStore.loadRows()}>Повторить</button></div>
    </div>
  {:else if rows.length === 0}
    <div class="empty m-rise">
      <span class="tile"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 4 9 20" /></svg></span>
      <div>
        <b>Провайдеров нет</b>
        <p>Задачи идут в офлайн-режиме, по шаблонам. Подключите провайдера, и в чате появится выбор модели.</p>
      </div>
      <button class="btn btn-primary m-press" type="button" onclick={() => (adding = true)}>Добавить провайдера</button>
    </div>
  {:else}
    <ul class="plist" aria-labelledby="prov-h">
      {#each eff as row, i (row.name)}
        {@const v = view(row)}
        {@const local = isLocalProvider(row)}
        {@const opts = modelOptions(liveIds(row.name), checks[row.name]?.models, row.defaultModel)}
        <li
          class="prow m-rise" class:off={!row.active} class:flash={flash === row.name} id="prov-{row.name}" style="--i:{Math.min(i, 6)}"
          animate:flip={{ duration: dur(320) }} out:slide|local={{ duration: dur(220) }}
        >
          <div class="top">
            <span class="dot {v.tone}" aria-hidden="true"></span>
            <div class="id">
              <b>{row.name}</b>
              <span class="meta"><span>{PROTOCOL_LABEL[row.protocol]}</span><i aria-hidden="true">·</i><span class="mono" title={row.baseUrl}>{hostOf(row.baseUrl) || "адрес не задан"}</span></span>
            </div>
            <div class="badges">
              {#if row.name === primary}<span class="pill pill-ok">основной</span>{/if}
              {#if row.active && row.name !== primary}<span class="pill">активен</span>{/if}
              {#if !row.active}<span class="pill pill-off">отключён</span>{/if}
              {#if local}<span class="pill pill-info">локально</span>{/if}
            </div>
          </div>

          <p class="status {v.tone}" aria-live="off">
            {#if v.tone === "checking"}<svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>{/if}
            <b>{v.text}</b>{#if v.detail}<code title={v.detail}>{v.detail}</code>{/if}{#if v.advice}<span>{v.advice}</span>{/if}
          </p>

          <div class="fields">
            <div class="fld">
              <label for="m-{row.name}">Модель по умолчанию</label>
              <div class="sel">
                <select id="m-{row.name}" class="input mono" value={row.defaultModel} disabled={busy[row.name]} onchange={(e) => void setModel(row, e.currentTarget.value)}>
                  {#if opts.length === 0}<option value="">не выбрана</option>{/if}
                  {#each opts as m (m)}<option value={m}>{m}</option>{/each}
                </select>
                <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 6l4 4 4-4" /></svg>
              </div>
              <span class="hintline">
                {#if saved[row.name] === "model"}<span class="saved" role="status"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7" /></svg>сохранено</span>
                {:else if !liveIds(row.name) && !checks[row.name]?.models.length}Список моделей появится после проверки{/if}
              </span>
            </div>
            <div class="fld">
              <label for="f-{row.name}">Запасной провайдер</label>
              <div class="sel">
                <select id="f-{row.name}" class="input" value={row.fallback} disabled={busy[row.name] || eff.length < 2} onchange={(e) => void setFallback(row, e.currentTarget.value)}>
                  <option value="">нет</option>
                  {#each fallbackChoices(eff, row.name) as c (c.name)}<option value={c.name} disabled={c.disabled}>{c.name}{c.disabled ? " (замкнётся в круг)" : ""}</option>{/each}
                </select>
                <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 6l4 4 4-4" /></svg>
              </div>
              <span class="hintline">{#if saved[row.name] === "fallback"}<span class="saved" role="status"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7" /></svg>сохранено</span>{/if}</span>
            </div>
          </div>

          {#if failed[row.name]}
            <div class="snote err m-rise" role="alert">
              <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
              <span class="n-title">Не сохранилось</span>
              <code class="core">{failed[row.name]}</code>
            </div>
          {/if}

          <div class="line row-acts">
            <button class="btn btn-sm" type="button" disabled={v.tone === "checking"} aria-busy={v.tone === "checking"} onclick={() => void check(row.name)}>Проверить</button>
            {#if row.name !== primary}<button class="btn btn-sm" type="button" disabled={busy[row.name]} onclick={() => void makePrimary(row)}>Сделать основным</button>{/if}
            <button class="btn btn-sm" type="button" disabled={busy[row.name]} onclick={() => void toggle(row)}>{row.active ? "Отключить" : "Включить"}</button>
            {#if row.protocol === "ollama"}
              <button class="btn btn-sm" type="button" aria-expanded={pulling === row.name} onclick={() => (pulling = pulling === row.name ? "" : row.name)}>
                <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11M7 10l5 5 5-5M5 20h14" /></svg>Скачать модель
              </button>
            {/if}
            <button class="btn btn-sm btn-ghost btn-danger rm" type="button" disabled={busy[row.name]} onclick={() => (confirm = { kind: "remove", name: row.name })}>Удалить</button>
          </div>

          {#if pulling === row.name}
            <ProviderPull {root} provider={row.name} {demo} ondone={(m) => void pulled(row.name, m)} onuse={(m) => void setModel(row, m)} onclose={() => (pulling = "")} />
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
  <p class="sr" role="status" aria-live="polite">{said}</p>
</div>

{#if adding}
  <ProviderAdd {root} taken={rows.map((r) => r.name)} {demo} onadded={(n) => void added(n)} onclose={() => ((adding = false), (demo = false))} />
{/if}
{#if confirm && ask}
  <ProviderConfirm title={ask.title} text={ask.text} notes={ask.notes} confirm={ask.confirm} danger={ask.danger} onconfirm={confirmed} oncancel={() => (confirm = null)} />
{/if}

<style>
  .prov { display: grid; gap: var(--space-3); }
  .head { display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: var(--space-3); }
  .titles { display: grid; gap: 2px; min-width: 0; flex: 1 1 18rem; }
  h3 { margin: 0; font-size: var(--fs-sm); font-weight: 600; }
  .acts { display: flex; flex-wrap: wrap; gap: var(--space-2); }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

  .plist { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-3); }
  .prow { display: grid; gap: var(--space-3); padding: var(--space-4); border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface); transition: background-color var(--dur-slower) var(--ease-standard), border-color var(--dur-slower) var(--ease-standard), opacity var(--dur-base) var(--ease-standard); }
  .prow.off { background: var(--bg); }
  .prow.off .top .id b { color: var(--text-muted); }
  .prow.flash { background: var(--accent-soft); border-color: var(--accent); }
  .prow.sk { min-height: 6.5rem; align-content: start; }
  .sk .a { width: 30%; height: 14px; border-radius: var(--radius-pill); }
  .sk .b { width: var(--w); height: 10px; border-radius: var(--radius-pill); }
  .sk .c { width: 60%; height: 32px; border-radius: var(--radius-sm); }

  .top { display: flex; align-items: center; gap: var(--space-3); min-width: 0; }
  .id { display: grid; gap: 1px; min-width: 0; flex: 1; }
  .id b { font-size: var(--fs-md); font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .meta { display: flex; gap: var(--space-2); font-size: var(--fs-xs); color: var(--text-muted); min-width: 0; }
  .meta span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .meta .mono { font-family: var(--font-mono); }
  .badges { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--space-1); }
  .badges .pill-off { color: var(--text-faint); border-style: dashed; background: transparent; }
  .badges .pill-info { color: var(--info); border-color: color-mix(in oklab, var(--info) 45%, transparent); background: var(--info-soft); }

  /* the dot is never the only sign: the line under the name says the same in words */
  .dot { position: relative; flex: none; width: 10px; height: 10px; border-radius: 50%; background: var(--text-faint); transition: background-color var(--dur-base) var(--ease-standard); }
  .dot.idle { background: transparent; border: 2px solid var(--border-strong); }
  .dot.ok { background: var(--mark-ok); }
  .dot.hint { background: transparent; border: 2px solid var(--mark-warn); }
  .dot.bad { background: var(--mark-err); }
  .dot.checking { background: var(--mark-accent); animation: m-pulse 1.4s var(--ease-in-out) infinite; }
  .dot.checking::after { content: ""; position: absolute; inset: 0; border-radius: 50%; background: var(--mark-accent); animation: m-ring 1.4s var(--ease-out) infinite; }
  :root[data-motion="off"] .dot.checking, :root[data-motion="off"] .dot.checking::after, :root[data-motion="reduced"] .dot.checking, :root[data-motion="reduced"] .dot.checking::after { animation: none; }
  @media (prefers-reduced-motion: reduce) { :root:not([data-motion="full"]) .dot.checking, :root:not([data-motion="full"]) .dot.checking::after { animation: none; } }

  .status { margin: 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--space-1) var(--space-2); font-size: var(--fs-xs); color: var(--text-muted); }
  .status b { font-weight: 600; color: var(--text); }
  .status.ok b { color: var(--success); }
  .status.hint b { color: var(--warning); }
  .status.bad b { color: var(--danger); }
  .status code { max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-family: var(--font-mono); }
  .status .spin { align-self: center; color: var(--accent-strong); width: 0.875rem; height: 0.875rem; }

  .fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3) var(--space-4); }
  .fld { display: grid; gap: var(--space-1); min-width: 0; align-content: start; }
  .fld label { font-size: var(--fs-xs); font-weight: 500; color: var(--text-muted); }
  .sel { position: relative; }
  .sel select { appearance: none; padding-right: 30px; cursor: pointer; text-overflow: ellipsis; }
  .sel select:focus-visible { border-color: var(--accent-strong); box-shadow: var(--ring); outline: none; }
  .sel select:disabled { cursor: not-allowed; color: var(--text-muted); }
  .sel svg { position: absolute; right: 10px; top: 50%; width: 14px; height: 14px; margin-top: -7px; fill: none; stroke: var(--text-muted); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; pointer-events: none; }
  .hintline { min-height: 1.1em; font-size: var(--fs-xs); color: var(--text-faint); }

  .row-acts { padding-top: var(--space-1); border-top: 1px solid var(--border); }
  .rm { margin-left: auto; }
  .btn:focus-visible { box-shadow: var(--ring); }

  .empty { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-4); padding: var(--space-5); border: 1px dashed var(--border-strong); border-radius: var(--radius-md); background: var(--surface); }
  .empty > div { flex: 1 1 14rem; display: grid; gap: var(--space-1); }
  .empty b { font-size: var(--fs-md); }
  .empty p { margin: 0; font-size: var(--fs-sm); color: var(--text-muted); }

  @media (max-width: 640px) { .fields { grid-template-columns: minmax(0, 1fr); } }
</style>
