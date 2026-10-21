<script lang="ts">
  // first-run setup. every step talks to the real core and shows its real answer, see lib/setup.ts for state.
  // look: paper stage under a warm light, a calligraphic stroke per step (onboarding/Ink), the living slash
  // in the rail as the status of the whole setup. motion never gates input: content is usable the moment it mounts.
  // a blocking preflight check (step "system" or "environment") hands the stage to CriticalError until it passes
  import { tick } from "svelte";
  import { runGuestLogin, runImagePull, runImageStatus, runInit, runPreflight, runProviderAdd, type ImageStatus } from "../lib/api";
  import { isFailure, type FailureEnvelope } from "../lib/types";
  import {
    activeSandbox, attentionChecks, blockingChecks, checkById, formatBytes, guestAvailable, guestReason, loadSetup,
    providerIdFor, providerPresets, rowState, saveSetup, shouldAutoGuest, steps, type PreflightReport, type StepId,
  } from "../lib/setup";
  import type { MarkState } from "../lib/marks";
  import AgentMark from "./ui/AgentMark.svelte";
  import CriticalError, { isReport } from "./CriticalError.svelte";
  import Ink from "./onboarding/Ink.svelte";
  import StepRail from "./onboarding/StepRail.svelte";
  import CheckRow from "./onboarding/CheckRow.svelte";
  import Notice from "./onboarding/Notice.svelte";
  import GitFix from "./git/GitFix.svelte";

  interface Props {
    onfinish: () => void;
  }
  let { onfinish }: Props = $props();

  const saved = loadSetup();
  // #/setup after a finished setup: same steps, a way back to the workspace
  const reentry = saved.done;
  // #/setup?step=provider[&preset=selfhosted]: the sign-in screen sends people straight to their own key or local model
  const wanted = new URLSearchParams(location.hash.split("?")[1] ?? "");
  const direct = wanted.get("step") === "provider";
  let step = $state<StepId>(direct ? "provider" : "welcome");
  let root = $state(saved.root);
  const first = direct
    ? (providerPresets.find((p) => p.id === wanted.get("preset") && p.kind !== "guest") ?? providerPresets.find((p) => p.kind !== "guest")!)
    : (providerPresets.find((p) => p.id === saved.provider) ?? providerPresets[0]!);
  let presetId = $state(first.id);
  const preset = $derived(providerPresets.find((p) => p.id === presetId) ?? first);
  let baseUrl = $state(first.baseUrl);
  let model = $state(saved.model ?? first.models[0] ?? "");
  // a self-hosted server speaks either dialect, every other card has one fixed protocol
  let protocol = $state(first.protocols?.[0] ?? first.protocol);
  let key = $state("");
  // parallel requests to this provider; the core enforces it across all its processes
  let concurrency = $state(saved.concurrency ?? first.concurrency);
  let busy = $state(false);
  let error = $state("");
  let note = $state("");
  // the guest connects by itself once per wizard session when the service answers (see shouldAutoGuest);
  // `auto` is true while that attempt is on screen, `guestRun` lets a cancel outlive the call that is still in flight
  let auto = $state(false);
  let autoTried = false;
  let userPicked = false;
  let guestRun = 0;
  // the two preflight reports: this computer (step "system") and the project on it (step "environment")
  let system = $state<PreflightReport | null>(null);
  let project = $state<PreflightReport | null>(null);
  // a blocking check takes over the stage; retry re-runs the very same call
  type Critical = { report: PreflightReport; retry: () => Promise<PreflightReport | FailureEnvelope>; resolve: (r: PreflightReport) => void };
  let critical = $state<Critical | null>(null);
  // the step where the git name form was used: it stays visible there after the warning is gone
  let identityStep = $state<StepId | "">("");
  let image = $state<ImageStatus | null>(null);
  // which way the steps slide: forward comes in from the right, back from the left
  let dir = $state(1);
  let stage = $state<HTMLElement>();

  const index = $derived(steps.findIndex((s) => s.id === step));
  const rootPath = $derived(root.trim() || ".");
  const KEY_MISSING = "нужен ключ провайдера";
  const URL_INVALID = "нужен адрес API, начинающийся с http:// или https://";
  const GUEST_OFF = "гостевой режим недоступен";

  // guest mode needs the IsoCode service, and only the system check knows whether it answers
  const guestOk = $derived(guestAvailable(system));
  const guestUrl = $derived.by(() => {
    const url = checkById(system, "cloud")?.data?.url;
    return typeof url === "string" ? url : "";
  });

  function choose(id: string) {
    const next = providerPresets.find((p) => p.id === id) ?? providerPresets[0]!;
    if (next.kind === "guest" && !guestOk) return;
    presetId = next.id;
    baseUrl = next.baseUrl;
    model = next.models[0] ?? "";
    protocol = next.protocols?.[0] ?? next.protocol;
    concurrency = next.concurrency;
    if (error === URL_INVALID || error === KEY_MISSING || error.startsWith(GUEST_OFF)) error = "";
  }

  // a card the person clicked: from now on the wizard never decides for them
  function pick(id: string) {
    userPicked = true;
    choose(id);
  }

  function cancelAuto() {
    if (!auto) return;
    guestRun++;
    auto = false;
    busy = false;
    error = "";
  }

  function onkey(e: KeyboardEvent) {
    if (auto && e.key === "Escape") {
      e.preventDefault();
      cancelAuto();
    }
  }

  function go(to: StepId) {
    dir = steps.findIndex((s) => s.id === to) >= index ? 1 : -1;
    error = "";
    note = "";
    critical = null;
    identityStep = "";
    step = to;
    if (to === "system") void checkSystem();
    // a remembered guest choice only stands while the service answers
    if (to === "provider" && preset.kind === "guest" && !guestOk) choose(providerPresets[0]!.id);
    if (to === "provider" && shouldAutoGuest({ available: guestOk, savedProvider: saved.provider, done: saved.done, direct, userPicked, attempted: autoTried })) {
      autoTried = true;
      choose("guest");
      auto = true;
      void saveProvider();
    }
    if (to === "environment") void checkEnvironment();
    if (to === "sandbox" && activeSandbox(project ?? system) !== "wasi") void checkImage();
  }

  function back() {
    const prev = steps[index - 1];
    if (prev && !busy) go(prev.id);
  }

  // one preflight scope; a blocking result opens the critical screen, which re-runs the same call on retry
  async function preflight(scope: "system" | "project", keep: (r: PreflightReport | null) => void) {
    busy = true;
    error = "";
    keep(null);
    const path = scope === "system" ? "." : rootPath;
    const call = () => runPreflight(path, scope);
    const result = await call();
    busy = false;
    if (!isReport(result)) {
      error = result.error;
      return;
    }
    keep(result);
    if (blockingChecks(result).length) {
      critical = {
        report: result,
        retry: call,
        resolve: (r) => {
          keep(r);
          critical = null;
          // the critical screen took focus with it: hand it to the step's main control again
          void tick().then(focusStep);
        },
      };
    }
  }

  const checkSystem = () => preflight("system", (r) => (system = r));
  const checkEnvironment = () => preflight("project", (r) => (project = r));

  async function createProject() {
    busy = true;
    error = "";
    const result = await runInit(rootPath);
    busy = false;
    if (isFailure(result)) error = `не удалось создать проект: ${result.error}`;
    else go("provider");
  }

  const clampConcurrency = (value: unknown) => Math.min(32, Math.max(1, Math.round(Number(value)) || 1));

  async function saveProvider() {
    if (preset.kind === "guest") {
      if (!guestOk || !guestUrl) {
        error = `${GUEST_OFF}: ${guestReason(system) || "сервис не сообщил адрес"}`;
        return;
      }
      const run = ++guestRun;
      busy = true;
      error = "";
      // the guest door has no key and no address to type: the core registers the device and keeps the token itself,
      // the service address comes from the system check. a spent quota still counts as connected, #/login shows it
      const result = await runGuestLogin(rootPath, { url: guestUrl });
      // cancelled while the call was in flight: the person already went another way
      if (run !== guestRun) return;
      busy = false;
      auto = false;
      if (!result.ok) error = `не удалось подключить гостевой режим: ${result.error}`;
      else go("environment");
      return;
    }
    // a field the user has to fix gets the focus, next to its message
    const fix = (message: string) => {
      error = message;
      void tick().then(() => stage?.querySelector<HTMLInputElement>(".card.on input[aria-invalid='true']")?.focus());
    };
    if (!/^https?:\/\/\S+$/.test(baseUrl.trim())) return fix(URL_INVALID);
    if (!preset.keyless && !key.trim()) return fix(KEY_MISSING);
    busy = true;
    error = "";
    const result = await runProviderAdd(rootPath, {
      name: providerIdFor(preset, baseUrl.trim()),
      baseUrl: baseUrl.trim(),
      protocol: preset.protocols ? protocol : preset.protocol,
      model: model.trim(),
      key: key.trim(),
      maxConcurrency: clampConcurrency(concurrency),
    });
    busy = false;
    key = ""; // the core has it now, nothing in the webview keeps it
    if (isFailure(result)) error = `не удалось сохранить провайдера: ${result.error}`;
    else go("environment");
  }

  async function checkImage() {
    busy = true;
    image = null;
    const result = await runImageStatus(rootPath);
    busy = false;
    if (isFailure(result)) error = result.error;
    else image = result;
  }

  let pulling = $state(false);
  async function pullImage() {
    busy = true;
    pulling = true;
    error = "";
    const result = await runImagePull(rootPath);
    busy = false;
    pulling = false;
    if (isFailure(result)) error = result.error;
    else {
      note = `образ загружен (${formatBytes(result.bytes)})`;
      await checkImage();
    }
  }

  function finish() {
    saveSetup({ done: true, root: rootPath, provider: preset.id, model: preset.kind === "guest" ? "" : model.trim(), concurrency: clampConcurrency(concurrency) });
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

  // the current step's report and what in it needs a look (blocking rows live on the critical screen)
  const report = $derived(step === "system" ? system : step === "environment" ? project : null);
  const warnings = $derived(report ? attentionChecks(report).filter((c) => !(c.status === "fail" && c.blocking)) : []);
  const allGood = $derived(!!report && warnings.length === 0 && blockingChecks(report).length === 0);

  // the isolation the core will use. auto picks a container runtime first, so "wasi" means no Docker is
  // in play: nothing to install, no image to fetch
  const builtin = $derived(activeSandbox(project ?? system) === "wasi");

  const busyMark: Partial<Record<StepId, MarkState>> = { system: "reading", project: "running", provider: "calling", environment: "reading", sandbox: "running" };
  const mark = $derived<MarkState>(
    error || critical
      ? "error"
      : busy
        ? (busyMark[step] ?? "thinking")
        : step === "done"
          ? "done"
          : report
            ? allGood ? "done" : "waiting"
            : step === "sandbox" && (builtin || image)
              ? builtin || image?.present ? "done" : "waiting"
              : step === "welcome"
                ? "idle"
                : "waiting"
  );

  const busyText: Partial<Record<StepId, string>> = {
    system: "Проверяю этот компьютер",
    project: "Создаю конфигурацию проекта",
    provider: "Сохраняю провайдера",
    environment: "Проверяю проект и среду",
    sandbox: "Проверяю образ песочницы",
  };
  const announce = $derived(
    auto
      ? "Подключаем гостя… Чтобы выбрать другой способ, нажмите Escape."
      : busy
      ? `${pulling ? "Загружаю образ" : (busyText[step] ?? "Работаю")}…`
      : report && !critical
        ? `Шаг: ${steps[index]?.title ?? ""}. ${allGood ? "Всё в порядке." : `Предупреждений: ${warnings.length}.`}`
        : `Шаг: ${steps[index]?.title ?? ""}`
  );

  // placeholders while a check runs, so the list does not jump in from nothing
  const pendingRows: Partial<Record<StepId, string[]>> = {
    system: ["Система", "Git", "Место на диске", "Файлы встроенной песочницы", "Изоляция команд", "Интернет"],
    environment: ["Папка проекта", "Запись в проект", "Изоляция команд", "Связь с провайдером"],
  };

  // the counter the stage shows: setup proper is the steps between welcome and done
  const working = steps.filter((s) => s.id !== "welcome" && s.id !== "done");
  const ordinal = $derived(working.findIndex((s) => s.id === step) + 1);
  const countWord = ["Ноль", "Один", "Два", "Три", "Четыре", "Пять", "Шесть", "Семь"][working.length] ?? String(working.length);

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

{#snippet rows(list: PreflightReport | null, pending: string[])}
  <ul class="checks" aria-busy={busy}>
    {#if list}
      {#each list.checks as c, n (c.id)}
        <CheckRow i={n} state={rowState(c)} title={c.title} value={c.detail} />
      {/each}
    {:else if busy}
      {#each pending as title, n (title)}
        <CheckRow i={n} state="pending" {title} />
      {/each}
    {/if}
  </ul>
  {#if list && !busy}
    {#each warnings.filter((c) => c.id !== "git_identity") as c (c.id)}
      <Notice tone="warning" title={c.title}>
        <p>{c.hint || c.detail}</p>
      </Notice>
    {/each}
    <!-- the nameless git gets fields instead of a hint; the form stays on this step after saving so "Сохранено" is seen -->
    {#if warnings.some((c) => c.id === "git_identity") || identityStep === step}
      <GitFix report={list} mode="identity" recheck={() => runPreflight(step === "system" ? "." : rootPath, step === "system" ? "system" : "project")} onchanged={(r) => { identityStep = step; if (step === "system") system = r; else project = r; }} />
    {/if}
  {/if}
{/snippet}

<svelte:window onkeydown={onkey} />

<div class="setup">
  <StepRail {index} {mark} {reentry} />

  <main class="stage" bind:this={stage}>
    <p class="sr-only" aria-live="polite">{announce}</p>
    {#if critical}
      <div class="critical-wrap">
        <CriticalError report={critical.report} retry={critical.retry} onresolved={critical.resolve} onback={back} />
      </div>
    {:else}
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
                {countWord} коротких шагов, и агент сможет работать в вашем репозитории. Ключи остаются на этом компьютере, в файле с правами только для вас.
              {/if}
            </p>
            <ol class="plan">
              {#each working as s, i (s.id)}
                <li class="in" style="--i:{4 + i}"><span class="t-num">{i + 1}</span><b>{s.title}</b><small>{s.hint}</small></li>
              {/each}
            </ol>
            <div class="actions in" style="--i:9">
              {#if reentry}<button class="ghost m-press" type="button" onclick={leave}>Вернуться в рабочее место</button>{/if}
              <button class="primary m-press end" type="button" data-autofocus onclick={() => go("system")}>Начать <span class="arrow" aria-hidden="true">→</span></button>
            </div>
          {:else if step === "system"}
            <p class="t-label in" style="--i:1">шаг {ordinal} из {working.length}</p>
            <h1 class="in" style="--i:2" tabindex="-1">Система</h1>
            <p class="lead in" style="--i:3">{busy ? "Проверяю этот компьютер: Git, место на диске, файлы песочницы, сеть и часы…" : "Всё, что нужно приложению от этого компьютера, ещё до выбора проекта."}</p>
            {@render rows(system, pendingRows.system ?? [])}
            {#if allGood && !busy}
              <Notice tone="success" title="Компьютер готов" />
            {/if}
            <div class="actions in" style="--i:4">
              <button class="ghost m-press" type="button" disabled={busy} onclick={back}>Назад</button>
              <button class="ghost m-press" type="button" disabled={busy} onclick={() => void checkSystem()}>
                {#if busy}<span class="spin" aria-hidden="true"><AgentMark state="reading" size={16} /></span>{/if}
                Проверить ещё раз
              </button>
              <button class="primary m-press end" type="button" disabled={busy || !system} data-autofocus onclick={() => go("project")}>Дальше <span class="arrow" aria-hidden="true">→</span></button>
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
              <fieldset class="cards in" style="--i:3" disabled={busy}>
                <legend class="sr-only">Провайдер</legend>
                {#each providerPresets as p (p.id)}
                  {@const on = p.id === presetId}
                  {@const locked = p.kind === "guest" && !guestOk}
                  <div class="card" class:on class:locked>
                    <label class="head m-press">
                      <input type="radio" name="preset" value={p.id} checked={on} disabled={locked} onchange={() => pick(p.id)} aria-describedby={locked ? `note-${p.id} reason-${p.id}` : `note-${p.id}`} data-autofocus={on ? "" : undefined} />
                      <span class="pick" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" /></svg></span>
                      <span class="txt">
                        <b>{p.label}</b>
                        <small id="note-{p.id}">{p.note}</small>
                      </span>
                      <span class="tags">
                        {#if p.kind === "guest"}
                          <span class="tag">квота</span>
                        {:else}
                          <span class="tag">{(p.protocols ?? [p.protocol]).join(" · ")}</span>
                        {/if}
                        {#if p.keyless}<span class="tag soft">без ключа</span>{/if}
                      </span>
                    </label>

                    {#if locked}
                      <p class="reason" id="reason-{p.id}">
                        <AgentMark state="waiting" size={14} still label="недоступно" />
                        <span><b>Сейчас недоступно.</b> {guestReason(system)}</span>
                      </p>
                    {:else if on && p.kind === "guest"}
                      <div class="fields m-rise">
                        {#if auto}<p class="hint auto"><AgentMark state="calling" size={14} label="подключаем" /> Подключаем гостя…</p>{/if}
                        <p class="hint">Ни адреса, ни ключа: подключу сервис IsoCode{#if guestUrl} <code>{guestUrl}</code>{/if}. Квоту можно увеличить, войдя в аккаунт позже.</p>
                      </div>
                    {:else if on}
                      <div class="fields m-rise">
                        {#if p.protocols}
                          <fieldset class="seg">
                            <legend>Протокол</legend>
                            <div class="seg-row">
                              {#each p.protocols as proto (proto)}
                                <label class="seg-opt m-press" class:on={protocol === proto}>
                                  <input type="radio" name="protocol" value={proto} checked={protocol === proto} onchange={() => (protocol = proto)} />
                                  {proto === "ollama" ? "Ollama" : "OpenAI-совместимый"}
                                </label>
                              {/each}
                            </div>
                          </fieldset>
                        {/if}
                        <div class="pair">
                          <label class="field">
                            <span>Адрес API</span>
                            <input bind:value={baseUrl} spellcheck="false" autocomplete="off" placeholder={p.baseUrl} aria-invalid={error === URL_INVALID} disabled={busy} />
                            {#if error === URL_INVALID}
                              <small class="invalid m-rise" role="alert"><AgentMark state="error" size={14} label="ошибка" /> {URL_INVALID}.</small>
                            {:else}
                              <small class="fieldnote">По умолчанию <code>{p.baseUrl}</code>. Адрес можно заменить, {p.keyless ? "например на сервер в вашей сети" : "например на свой прокси или шлюз"}.</small>
                            {/if}
                          </label>
                          <label class="field">
                            <span>Модель</span>
                            <input bind:value={model} list="models" spellcheck="false" autocomplete="off" placeholder="id модели" disabled={busy} />
                          </label>
                        </div>
                        {#if !p.keyless}
                          <label class="field">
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
                          <p class="hint">Ключ не нужен: сервер в вашей сети отвечает без регистрации.</p>
                        {/if}
                        <label class="field">
                          <span>Параллельных запросов</span>
                          <input class="narrow" type="number" min="1" max="32" step="1" bind:value={concurrency} disabled={busy} />
                          <small class="fieldnote">Сколько запросов к этому провайдеру могут идти одновременно, считая все процессы вместе. Дешёвые прокси обычно держат около 3, у локальной модели лучше 1.</small>
                        </label>
                      </div>
                    {/if}
                  </div>
                {/each}
              </fieldset>
              <datalist id="models">{#each preset.models as m (m)}<option value={m}></option>{/each}</datalist>
              <div class="actions in" style="--i:4">
                <button class="ghost m-press" type="button" disabled={busy} onclick={back}>Назад</button>
                {#if auto}<button class="ghost m-press" type="button" data-autofocus onclick={cancelAuto}>Выбрать другой способ</button>{/if}
                <button class="primary m-press end" type="submit" disabled={busy} aria-busy={busy}>
                  {#if busy}<span class="spin" aria-hidden="true"><AgentMark state="calling" size={16} /></span>{/if}
                  {busy ? (preset.kind === "guest" ? "Подключаю…" : "Сохраняю…") : preset.kind === "guest" ? "Продолжить как гость" : "Сохранить"}
                </button>
              </div>
            </form>
          {:else if step === "environment"}
            <p class="t-label in" style="--i:1">шаг {ordinal} из {working.length}</p>
            <h1 class="in" style="--i:2" tabindex="-1">Среда</h1>
            <p class="lead in" style="--i:3">{busy ? "Проверяю проект, его конфигурацию, изоляцию команд и связь…" : "Проект на этом компьютере: папка, запись в неё, изоляция команд и связь с провайдером."}</p>
            {@render rows(project, pendingRows.environment ?? [])}
            {#if allGood && !busy}
              <Notice tone="success" title="Всё отвечает" />
            {/if}
            <div class="actions in" style="--i:4">
              <button class="ghost m-press" type="button" disabled={busy} onclick={back}>Назад</button>
              <button class="ghost m-press" type="button" disabled={busy} onclick={() => void checkEnvironment()}>
                {#if busy}<span class="spin" aria-hidden="true"><AgentMark state="reading" size={16} /></span>{/if}
                Проверить ещё раз
              </button>
              <button class="primary m-press end" type="button" disabled={busy || !project} data-autofocus onclick={() => go("sandbox")}>Дальше <span class="arrow" aria-hidden="true">→</span></button>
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
              <div class="in" style="--i:3"><dt>Проект</dt><dd><code>{rootPath}</code></dd></div>
              <div class="in" style="--i:4"><dt>Модель</dt><dd>{preset.label}{#if preset.kind !== "guest"} · <code>{model || "по умолчанию"}</code>{/if}</dd></div>
              <div class="in" style="--i:5"><dt>Песочница</dt><dd>{builtin ? "встроенная (WebAssembly)" : image?.present ? "образ загружен" : "образ не загружен, можно вернуться позже через #/setup"}</dd></div>
            </dl>
            <div class="actions in" style="--i:6">
              <button class="ghost m-press" type="button" onclick={back}>Назад</button>
              <button class="primary m-press end" type="button" data-autofocus onclick={finish}>Открыть рабочее место <span class="arrow" aria-hidden="true">→</span></button>
            </div>
          {/if}

          {#if error && error !== KEY_MISSING && error !== URL_INVALID}
            <Notice tone="danger" title={error.startsWith(GUEST_OFF) ? "Гостевой режим недоступен" : "Ядро ответило ошибкой"}>
              <p class="verbatim">{error}</p>
            </Notice>
          {/if}
        </div>
      {/key}
    </section>
    {/if}
  </main>
</div>

<style>
  .setup { display: grid; grid-template-columns: 300px minmax(0, 1fr); align-items: start; min-height: calc(100vh - var(--titlebar-h)); min-height: calc(100dvh - var(--titlebar-h)); background: var(--bg); }
  /* the rail stays put while a tall step scrolls */
  .setup > :global(.rail) { position: sticky; top: var(--titlebar-h); height: calc(100vh - var(--titlebar-h)); height: calc(100dvh - var(--titlebar-h)); overflow-y: auto; }

  /* one flat colour behind rail and sheet: no seam between them */
  .stage {
    position: relative; display: grid; place-items: center; min-height: calc(100vh - var(--titlebar-h)); min-height: calc(100dvh - var(--titlebar-h)); padding: var(--space-7) var(--space-6);
  }
  .critical-wrap { width: min(640px, 100%); }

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
  code { font: 0.88em var(--font-mono); padding: 1px 6px; background: var(--surface-sunken); border: 1px solid var(--border); border-radius: var(--radius-xs); color: var(--text); overflow-wrap: anywhere; }

  .plan { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-2); }
  .plan li { display: grid; grid-template-columns: auto minmax(0, 1fr); column-gap: var(--space-2); padding: var(--space-3); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); }
  /* an odd last step takes the whole row instead of leaving a hole */
  .plan li:last-child:nth-child(odd) { grid-column: 1 / -1; }
  .plan li > span { grid-row: span 2; font: 400 var(--fs-xl) / 1 var(--font-display); color: var(--accent-text); min-width: 1.2ch; }
  .plan b { font-size: var(--fs-sm); font-weight: 600; }
  .plan small { font-size: var(--fs-2xs); color: var(--text-muted); line-height: 1.35; }

  .form { display: flex; flex-direction: column; gap: var(--space-4); }
  .field { display: flex; flex-direction: column; gap: 6px; font-size: var(--fs-xs); color: var(--text-muted); font-weight: 500; }
  .field small { font-weight: 400; font-size: var(--fs-2xs); color: var(--text-muted); }
  /* address over model: the address hint reads on one line instead of folding into a narrow column */
  .pair { display: flex; flex-direction: column; gap: var(--space-4); }
  .fieldnote code { padding: 0 4px; }
  input:not([type="radio"]) { height: var(--control-h); padding: 0 var(--space-3); background: var(--surface); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); color: var(--text); font: var(--fs-sm) var(--font-mono); outline: none; transition: border-color var(--dur-fast) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-standard), background-color var(--dur-fast) var(--ease-standard); }
  input:not([type="radio"]):hover:not(:disabled) { border-color: var(--text-faint); }
  input:not([type="radio"]):focus-visible { border-color: var(--accent-strong); box-shadow: var(--ring); background: var(--surface-raised); }
  input:disabled { opacity: 0.6; }
  input[aria-invalid="true"] { border-color: var(--danger); }
  .invalid, .field .invalid { display: flex; align-items: center; gap: var(--space-2); color: var(--danger); font-weight: 500; }
  .keynote { display: flex; align-items: center; gap: var(--space-2); }
  .keynote svg { width: 13px; height: 13px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.4; stroke-linecap: round; }
  .fieldnote { color: var(--text-muted); font-size: var(--fs-2xs); line-height: 1.4; }
  .narrow { width: 6rem; }

  /* four provider cards in a stack. each head is a real radio, so arrows move between them; the chosen card opens
     its own fields below the head. the pick is a drawn check plus a border, never only a tint */
  .cards { display: flex; flex-direction: column; gap: var(--space-2); margin: 0; padding: 0; border: 0; min-width: 0; }
  .card { background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); transition: border-color var(--dur-fast) var(--ease-standard), background-color var(--dur-base) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-standard); }
  .card:not(.locked):not(.on):hover { border-color: var(--border-strong); }
  .card.on { border-color: var(--accent-strong); background: color-mix(in srgb, var(--accent-soft) 40%, var(--surface)); }
  .card:has(.head input:focus-visible) { box-shadow: var(--ring); border-color: var(--accent-strong); }
  .head { position: relative; display: grid; grid-template-columns: 18px minmax(0, 1fr) auto; align-items: start; gap: var(--space-3); padding: var(--space-3); cursor: pointer; border-radius: inherit; }
  .head input { position: absolute; opacity: 0; width: 1px; height: 1px; margin: 0; pointer-events: none; }
  .txt { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
  .txt b { font-size: var(--fs-sm); font-weight: 600; color: var(--text); }
  .txt small { color: var(--text-muted); font-size: var(--fs-2xs); line-height: 1.4; }
  .pick { display: grid; place-items: center; width: 18px; height: 18px; margin-top: 1px; border: 1.5px solid var(--border-strong); border-radius: 50%; background: var(--surface-raised); transition: background-color var(--dur-fast) var(--ease-standard), border-color var(--dur-fast) var(--ease-standard); }
  .pick svg { width: 12px; height: 12px; fill: none; stroke: var(--on-accent); stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round; transform: scale(0); transition: transform var(--dur-base) var(--ease-spring); }
  .card.on .pick { background: var(--mark-accent); border-color: var(--mark-accent); }
  .card.on .pick svg { transform: scale(1); }
  .tags { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: var(--space-1); }
  .tag { font: var(--fs-2xs) / 1.6 var(--font-mono); padding: 0 6px; border: 1px solid var(--border); border-radius: var(--radius-pill); color: var(--text-muted); background: var(--surface-raised); white-space: nowrap; }
  .tag.soft { border-color: color-mix(in srgb, var(--success) 35%, var(--border)); color: var(--success); }
  .card.locked { background: transparent; border-style: dashed; border-color: var(--border-strong); }
  .card.locked .head { cursor: not-allowed; }
  .card.locked .txt b { color: var(--text-muted); }
  .card.locked .pick { background: var(--surface-sunken); border-style: dashed; }
  .cards:disabled .head { cursor: default; }
  .cards:disabled .card:not(.on) { opacity: 0.7; }

  /* the chosen card's fields line up with the label text, past the pick */
  .fields { display: flex; flex-direction: column; gap: var(--space-4); padding: var(--space-1) var(--space-4) var(--space-4) calc(var(--space-3) * 2 + 18px); }
  .reason { display: flex; align-items: flex-start; gap: var(--space-2); margin: 0; padding: 0 var(--space-3) var(--space-3) calc(var(--space-3) * 2 + 18px); font-size: var(--fs-xs); line-height: 1.45; color: var(--text-muted); }
  .reason :global(.mark) { flex: none; margin-top: 2px; }
  .reason b { color: var(--text); font-weight: 600; }

  /* the protocol switch of the self-hosted card: two radios as one segmented control */
  .seg { margin: 0; padding: 0; border: 0; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .seg legend { padding: 0; margin-bottom: 6px; font-size: var(--fs-xs); font-weight: 500; color: var(--text-muted); }
  .seg-row { display: inline-flex; align-self: flex-start; padding: 2px; background: var(--surface-sunken); border: 1px solid var(--border); border-radius: var(--radius-sm); }
  .seg-opt { position: relative; display: inline-flex; align-items: center; height: calc(var(--control-h) - 6px); padding: 0 var(--space-3); border-radius: var(--radius-xs); font-size: var(--fs-xs); font-weight: 500; color: var(--text-muted); cursor: pointer; border: 1px solid transparent; }
  .seg-opt input { position: absolute; opacity: 0; width: 1px; height: 1px; margin: 0; pointer-events: none; }
  .seg-opt.on { background: var(--surface-raised); color: var(--text); border-color: var(--border-strong); box-shadow: var(--shadow-1); font-weight: 600; }
  .seg-opt:has(input:focus-visible) { box-shadow: var(--ring); }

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
  .hint.auto { display: flex; align-items: center; gap: 8px; color: var(--text); }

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
    .plan { grid-template-columns: 1fr; }
    .head { grid-template-columns: 18px minmax(0, 1fr); }
    .tags { grid-column: 2; justify-content: flex-start; }
    .fields, .reason { padding-left: var(--space-3); padding-right: var(--space-3); }
    .summary div { grid-template-columns: 1fr; gap: 2px; }
  }
</style>
