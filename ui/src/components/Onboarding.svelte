<script lang="ts">
  // first run in two steps: "Компьютер" (the machine is checked, only what gets in the way is shown, fixes happen in place)
  // and "Модель" (the guest connects by itself, other ways are one click away). no folder is asked here: the project is
  // made later, inside the workspace. design: docs/design/settings-projects (onboarding.html, SPEC.md screen A)
  // a blocking check other than git hands the stage to CriticalError until it passes; a missing git never blocks,
  // "Дальше без git" goes on and the "new project" dialog offers the download again
  import { onMount, tick } from "svelte";
  import { runGuestLogin, runImagePull, runImageStatus, runPreflight, runProviderAdd } from "../lib/api";
  import { formatTokens, resetIn, type GuestQuota } from "../lib/guest";
  import { projects } from "../lib/projectStore.svelte";
  import { isFailure, type FailureEnvelope } from "../lib/types";
  import {
    checkById, classifyChecks, guestAvailable, guestReason, loadSetup, providerIdFor, providerPresets, saveSetup, shouldAutoGuest,
    steps, stepFromQuery, stopsApp, summaryLine, type Finding, type ImageFacts, type PreflightReport, type StepId,
  } from "../lib/setup";
  import { preferences } from "../lib/theme.svelte";
  import CriticalError, { isReport } from "./CriticalError.svelte";
  import GitFix from "./git/GitFix.svelte";
  import CheckRow from "./onboarding/CheckRow.svelte";
  import Ink from "./onboarding/Ink.svelte";
  import Ico, { type IcoName } from "./projects/Ico.svelte";

  interface Props {
    onfinish: () => void;
  }
  let { onfinish }: Props = $props();

  const saved = loadSetup();
  // #/setup after a finished setup: the same two steps, plus a way back to the workspace
  const reentry = saved.done;
  // #/setup?step=provider[&preset=selfhosted] (or step=model): the sign-in screen sends people straight to their own key or local model
  const wanted = new URLSearchParams(location.hash.split("?")[1] ?? "");
  const stepParam = wanted.get("step");
  const direct = stepParam !== null && stepFromQuery(stepParam) === "model";
  let step = $state<StepId>(stepParam !== null ? stepFromQuery(stepParam) : "computer");
  const index = $derived(steps.findIndex((s) => s.id === step));

  // ---- step 1: the computer ----
  let system = $state<PreflightReport | null>(null);
  let checking = $state(false);
  let checkError = $state("");
  let image = $state<ImageFacts | null>(null);
  // a blocking check takes the stage; retry re-runs the very same call
  type Critical = { report: PreflightReport; retry: () => Promise<PreflightReport | FailureEnvelope>; resolve: (r: PreflightReport) => void };
  let critical = $state<Critical | null>(null);
  // the cards of the two git fixes stay on screen after they worked, so "Установлен" and "Сохранено" are seen
  let gitSeen = $state(false);
  let identitySeen = $state(false);
  let pulling = $state(false);
  let pullError = $state("");

  const findings = $derived(system ? classifyChecks(system, image) : null);
  const blocks = $derived(findings?.blocks ?? []);
  const generic = $derived(blocks.filter((b) => b.action !== "git_download" && b.action !== "git_identity"));
  const gitBlocked = $derived(blocks.some((b) => b.action === "git_download"));
  const identityBlocked = $derived(blocks.some((b) => b.action === "git_identity"));
  const blockedCount = $derived(blocks.length);
  const calm = $derived(!!findings && blocks.length === 0 && findings.improve.length === 0 && !gitSeen && !identitySeen);
  const totalChecks = $derived(system?.checks.length ?? 0);
  const passedCount = $derived(findings?.passed.length ?? 0);
  const noGit = $derived(blocks.some((b) => b.id === "git"));

  async function preflight(): Promise<PreflightReport | null> {
    checking = true;
    checkError = "";
    critical = null;
    const call = () => runPreflight(".", "system");
    const result = await call();
    checking = false;
    if (!isReport(result)) {
      checkError = result.error;
      return null;
    }
    system = result;
    if (stopsApp(result).length) {
      critical = {
        report: result,
        retry: call,
        resolve: (r) => {
          system = r;
          critical = null;
          void tick().then(focusStep);
        },
      };
    }
    await readImage(result);
    return result;
  }

  // the container image is only worth a word when Docker or Podman is there to use it
  async function readImage(report: PreflightReport) {
    const active = checkById(report, "sandbox")?.data?.active;
    if (active !== "docker" && active !== "podman") {
      image = null;
      return;
    }
    const result = await runImageStatus(".");
    image = isFailure(result) ? null : { runtime: result.runtime, present: result.present, image: result.image, imageUrl: result.image_url };
  }

  async function pullImage() {
    pulling = true;
    pullError = "";
    const result = await runImagePull(".");
    pulling = false;
    if (isFailure(result)) pullError = result.error;
    else if (system) await readImage(system);
  }

  const recheck = () => runPreflight(".", "system");
  function adopt(report: PreflightReport) {
    system = report;
    void readImage(report);
  }

  $effect(() => {
    if (gitBlocked) gitSeen = true;
    if (identityBlocked) identitySeen = true;
  });

  // ---- step 2: the model ----
  const guestOk = $derived(guestAvailable(system));
  const guestUrl = $derived.by(() => {
    const url = checkById(system, "cloud")?.data?.url;
    return typeof url === "string" ? url : "";
  });
  let guest = $state<{ phase: "idle" | "busy" | "ok" | "error"; quota: GuestQuota | null; error: string }>({ phase: "idle", quota: null, error: "" });
  let guestRun = 0;
  let attempted = false;
  let userPicked = false;
  let others = $state(direct || reentry);
  let open = $state<"key" | "local" | "">(direct && wanted.get("preset") === "selfhosted" ? "local" : "");
  let busy = $state(false);
  let error = $state("");

  const keyPreset = (id: string) => providerPresets.find((p) => p.id === id)!;
  let keyKind = $state<"anthropic" | "openai">("anthropic");
  let keyUrl = $state(keyPreset("anthropic").baseUrl);
  let keyModel = $state(saved.model ?? "");
  let key = $state("");
  const local = keyPreset("selfhosted");
  let localUrl = $state(local.baseUrl);
  let localModel = $state("");
  let localProtocol = $state<"ollama" | "openai">("ollama");
  const KEY_MISSING = "Нужен ключ провайдера: без него ядро не сможет обратиться к модели.";
  const URL_INVALID = "Нужен адрес API, начинающийся с http:// или https://.";

  // guest mode needs the IsoCode service, and only the system check knows whether it answers
  const lockedReason = $derived(system && !guestOk ? guestReason(system) : "");

  async function userRoot(): Promise<string> {
    await projects.ready;
    return projects.userRoot || ".";
  }

  async function connectGuest() {
    if (guest.phase === "busy") return;
    attempted = true;
    const run = ++guestRun;
    guest = { phase: "busy", quota: null, error: "" };
    const result = await runGuestLogin(await userRoot(), { url: guestUrl });
    // cancelled while in flight: the person already went another way
    if (run !== guestRun) return;
    guest = result.ok ? { phase: "ok", quota: result.quota, error: "" } : { phase: "error", quota: null, error: result.error };
    if (result.ok) void tick().then(focusStep);
  }

  function cancelGuest() {
    guestRun++;
    guest = { phase: "idle", quota: null, error: "" };
    attempted = true;
  }

  function onwindowkey(e: KeyboardEvent) {
    if (e.key === "Escape" && guest.phase === "busy") {
      e.preventDefault();
      cancelGuest();
      return;
    }
    // Enter is the main button of the step, unless it belongs to a control (a field submits its own form)
    if (e.key === "Enter" && !e.isComposing && !(e.target instanceof Element && e.target.closest("input, textarea, select, button, a, summary, form"))) {
      const main = document.querySelector<HTMLButtonElement>("[data-main]:not(:disabled)");
      if (main) {
        e.preventDefault();
        main.click();
      }
    }
  }

  function chosenProvider(): { id: string; model: string } {
    return { id: "guest", model: "" };
  }

  function finish(provider = chosenProvider()) {
    // the project is not part of this: only the model is remembered, the project list belongs to the core
    saveSetup({ done: true, root: ".", provider: provider.id, model: provider.model });
    onfinish();
  }

  async function saveOwn(kind: "key" | "local") {
    if (busy) return;
    const own = kind === "key";
    const preset = own ? keyPreset(keyKind) : local;
    const url = (own ? keyUrl : localUrl).trim();
    const model = (own ? keyModel : localModel).trim();
    if (!/^https?:\/\/\S+$/.test(url)) {
      error = URL_INVALID;
      return;
    }
    if (own && !key.trim()) {
      error = KEY_MISSING;
      return;
    }
    busy = true;
    error = "";
    const result = await runProviderAdd(await userRoot(), {
      name: providerIdFor(preset, url),
      baseUrl: url,
      protocol: own ? preset.protocol : localProtocol,
      model,
      key: own ? key.trim() : "",
      maxConcurrency: preset.concurrency,
    });
    busy = false;
    key = ""; // the core has it now, nothing in the webview keeps it
    if (isFailure(result)) {
      error = `Не удалось сохранить провайдера: ${result.error}`;
      return;
    }
    // another way connected: that is the model now, an earlier guest keeps its quota with the device
    cancelGuest();
    finish({ id: preset.id, model });
  }

  function chooseKind(kind: "anthropic" | "openai") {
    keyKind = kind;
    keyUrl = keyPreset(kind).baseUrl;
    if (error === URL_INVALID) error = "";
  }

  function toggleOthers() {
    userPicked = true;
    others = !others;
  }

  // ---- moving between the steps ----
  async function go(to: StepId) {
    error = "";
    step = to;
    if (to === "model") {
      // a deep link may land here without ever having looked at the machine: the guest needs the service address
      if (!system && !checking) await preflight();
      if (shouldAutoGuest({ available: guestOk, savedProvider: saved.provider, done: saved.done, direct, userPicked, attempted })) void connectGuest();
      else if (system && !guestOk) others = true;
    }
  }

  function leave() {
    // Root routes "#/" to the workspace once the setup has been completed
    location.hash = "#/";
  }

  // theme: one quiet button, the full choice lives in the settings
  const themes = ["system", "light", "dark"] as const;
  const themeWord = { system: "как в системе", light: "светлая", dark: "тёмная" } as const;
  function nextTheme() {
    const at = themes.indexOf(preferences.theme);
    preferences.setTheme(themes[(at + 1) % themes.length] ?? "system");
  }

  // focus follows the step: the first thing to do (the first fix, else the main button)
  let page = $state<HTMLElement>();
  function focusStep() {
    const fix = page?.querySelector<HTMLElement>(".blocks button:not(:disabled), .blocks input:not(:disabled)");
    const target = fix ?? page?.querySelector<HTMLElement>("[data-main]:not(:disabled)") ?? page?.querySelector<HTMLElement>("h1");
    target?.focus({ preventScroll: true });
  }
  $effect(() => {
    void step;
    void tick().then(focusStep);
  });
  $effect(() => {
    // a check that finished hands the focus on from the title to the first control
    if (checking || guest.phase === "busy") return;
    const active = document.activeElement;
    if (!active || active === document.body || active.tagName === "H1") void tick().then(focusStep);
  });

  onMount(() => {
    if (step === "computer") void preflight();
    else void go("model");
  });

  const announce = $derived(
    critical ? "Найдена проблема, из-за которой приложение не запустится."
      : checking ? "Проверяем этот компьютер."
        : guest.phase === "busy" ? "Подключаем гостя. Чтобы выбрать другой способ, нажмите Escape."
          : guest.phase === "ok" ? "Гость подключён."
            : guest.phase === "error" ? `Гость не подключился. ${guest.error}`
              : step === "computer" && findings ? (calm ? "Всё готово к работе." : `Требует внимания: ${blockedCount}.`) : ""
  );

  const iconFor = (f: Finding): IcoName => (f.id === "git" ? "branch" : f.id === "git_identity" ? "user" : f.id === "image" ? "container" : f.id === "disk" ? "disk" : f.id === "sandbox" ? "box" : "alert");
  const pendingRows = ["Система", "Git", "Место на диске", "Файлы встроенной песочницы", "Изоляция команд", "Интернет", "Дата и время", "Сервис IsoCode"];
  const quotaLine = $derived.by(() => {
    const q = guest.quota;
    if (!q) return "";
    const base = `Осталось ${formatTokens(q.remaining)} токенов`;
    if (q.state === "exhausted") return "Общая квота гостя закончилась: войти или подключить свой ключ можно ниже.";
    const today = q.day_remaining === null ? "" : `, сегодня ${formatTokens(q.day_remaining)}`;
    const next = q.resets_at ? ` Новая порция в ${resetIn(q.resets_at).clock}.` : "";
    return `${base}${today}.${next}`;
  });
</script>

<svelte:window onkeydown={onwindowkey} />

<div class="page" bind:this={page}>
  <p class="k-sr" aria-live="polite">{announce}</p>

  <div class="top">
    <span class="wordmark">isocode<span>/</span></span>
    <div class="ink"><Ink name={step} /></div>
    <button class="k-btn k-ghost theme" type="button" onclick={nextTheme} aria-label="Тема: {themeWord[preferences.theme]}. Сменить" title="Тема: {themeWord[preferences.theme]}. Полный выбор в настройках.">
      <Ico name="theme" />
    </button>
  </div>

  <ol class="steps" aria-label="Шаги первого запуска">
    {#each steps as s, i (s.id)}
      <li class:done={i < index} aria-current={i === index ? "step" : undefined}>
        <span class="n">{#if i < index}<Ico name="check" />{:else}{i + 1}{/if}</span>
        <span>{s.title}</span>
        <span class="k-sr">{i < index ? ", выполнено" : i === index ? ", текущий шаг" : ""}</span>
      </li>
      {#if i < steps.length - 1}<li class="line" aria-hidden="true"></li>{/if}
    {/each}
  </ol>
  {#if reentry}
    <p class="again">повторная настройка · <button class="k-link" type="button" onclick={leave}>вернуться в рабочее место</button></p>
  {/if}

  {#if critical}
    <div class="critical-wrap">
      <CriticalError report={critical.report} retry={critical.retry} onresolved={critical.resolve} />
    </div>
  {:else}
  {#key step}
  <div class="swap">
    {#if step === "computer"}
      <div class="head">
        <h1 class="t-title" tabindex="-1">Компьютер</h1>
        <p>
          {#if checking || (!system && !checkError)}Проверяем этот компьютер…{:else if calm}Мешающего нет. Проект создаётся уже в рабочем месте.{:else}Показываем только то, что требует внимания. Остальное в порядке.{/if}
        </p>
      </div>

      <div class="stack">
        {#if checking || (!system && !checkError)}
          <ul class="list" aria-busy="true" aria-label="Проверка компьютера">
            {#each pendingRows as title, n (title)}<CheckRow i={n} state="pending" {title} />{/each}
          </ul>
        {:else if checkError}
          <div class="k-notice err" role="alert">
            <Ico name="x-circle" />
            <span class="n-title">Проверка не удалась</span>
            <code class="core">{checkError}</code>
            <div class="n-act"><button class="k-btn k-sm" type="button" onclick={() => void preflight()}>Проверить ещё раз</button></div>
          </div>
        {:else if system && findings}
          {#if calm}
            <div class="card enter" role="status">
              <span class="k-tile ok"><svg class="k-ico check-draw" viewBox="0 0 24 24" aria-hidden="true"><path pathLength="1" d="M5 12.5 10 17 19 7" /></svg></span>
              <div>
                <h2>Всё готово к работе</h2>
                <p class="mono sum">{summaryLine(system)}</p>
              </div>
            </div>
          {:else}
            {#if blockedCount > 0 || gitSeen || identitySeen || generic.length}
              <section class="blocks" aria-labelledby="g-blocks">
                <h2 class="grp t-label" id="g-blocks">{blockedCount > 0 ? "мешает работать" : "исправлено"}<span class="num">{blockedCount || (gitSeen ? 1 : 0) + (identitySeen ? 1 : 0)}</span></h2>
                {#if gitSeen}
                  <div class="wrap" class:block={gitBlocked}>
                    <span class="pill">{gitBlocked ? "мешает" : "готово"}</span>
                    <GitFix report={system} mode="install" {recheck} onchanged={adopt} />
                  </div>
                {/if}
                {#if identitySeen}
                  <div class="wrap" class:block={identityBlocked}>
                    <span class="pill">{identityBlocked ? "мешает" : "готово"}</span>
                    <GitFix report={system} mode="identity" {recheck} onchanged={adopt} />
                  </div>
                {/if}
                {#each generic as f (f.id)}
                  <article class="finding block enter">
                    <span class="k-tile warn"><Ico name={iconFor(f)} /></span>
                    <div>
                      <h3>{f.title}<span class="pill">мешает</span></h3>
                      <p>{f.text}</p>
                    </div>
                  </article>
                {/each}
              </section>
            {/if}

            {#if findings.improve.length}
              <section aria-labelledby="g-improve">
                <h2 class="grp t-label" id="g-improve">можно улучшить<span class="num">{findings.improve.length}</span><span class="opt">· не обязательно</span></h2>
                {#each findings.improve as f (f.id)}
                  <article class="finding improve enter">
                    <span class="k-tile info quiet"><Ico name={iconFor(f)} /></span>
                    <div>
                      <h3>{f.title}</h3>
                      <p>{f.text}</p>
                      {#if f.action === "sandbox_image"}
                        <div class="acts">
                          <button class="k-btn k-sm m-press" type="button" disabled={pulling} aria-busy={pulling} onclick={() => void pullImage()}>
                            {#if pulling}<svg class="k-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>Загружаем…{:else}<Ico name="download" />Загрузить образ{/if}
                          </button>
                          <span class="t-small">{pulling ? "Это может занять несколько минут." : "можно позже в настройках"}</span>
                        </div>
                        {#if pullError}<code class="core" role="alert">{pullError}</code>{/if}
                      {/if}
                    </div>
                  </article>
                {/each}
              </section>
            {/if}
          {/if}

          {#if passedCount > 0}
            <details class="passed">
              <summary><Ico name="check" /><span>{calm ? `Все ${totalChecks} проверок прошли` : `Ещё ${passedCount} ${passedCount === 1 ? "проверка прошла" : passedCount < 5 ? "проверки прошли" : "проверок прошли"}`}</span><Ico name="chevron" class="chev" /></summary>
              <ul>
                {#each findings.passed as c (c.id)}<li><Ico name="check" /><span>{c.title}</span><span class="mono">{c.detail}</span></li>{/each}
              </ul>
            </details>
          {/if}
        {/if}
      </div>

      <div class="bar">
        {#if system && !checking}
          {#if blockedCount === 0}
            <p class="note"><Ico name="check" class="okc" />Дальше выберем, откуда брать модель.</p>
            <button class="k-btn k-primary k-lg m-press" type="button" data-main onclick={() => void go("model")}>Дальше<span class="k-kbd" aria-hidden="true">↵</span></button>
          {:else}
            <p class="note"><Ico name="alert" class="warnc" />{noGit ? "Без git проект не создастся. Можно идти дальше и скачать его потом, приложение напомнит." : "Есть то, что мешает работать. Можно идти дальше и поправить потом."}</p>
            <button class="k-btn k-lg m-press" type="button" data-main onclick={() => void go("model")}>{noGit ? "Дальше без git" : "Дальше всё равно"}</button>
          {/if}
        {/if}
      </div>
    {:else}
      <div class="head">
        <h1 class="t-title" tabindex="-1">Модель</h1>
        <p>Гость подключается сам: без почты, пароля и ключа. Сменить способ можно в настройках.</p>
      </div>

      <div class="stack">
        <div class="card guest enter" class:ok={guest.phase === "ok"} role="group" aria-label="Гостевой доступ">
          <div class="g-head">
            {#if guest.phase === "ok"}<span class="k-tile ok"><svg class="k-ico check-draw" viewBox="0 0 24 24" aria-hidden="true"><path pathLength="1" d="M5 12.5 10 17 19 7" /></svg></span>
            {:else if guest.phase === "error"}<span class="k-tile err"><Ico name="x" /></span>
            {:else if lockedReason}<span class="k-tile warn"><Ico name="alert" /></span>
            {:else}<span class="k-tile"><Ico name="slash" /></span>{/if}
            <div>
              {#if guest.phase === "ok"}
                <p class="t-label okl"><Ico name="check" />гость подключён</p>
                <h2>Готово, можно работать</h2>
                <p class="sub">{quotaLine}</p>
              {:else if guest.phase === "error"}
                <p class="t-label">гость · бесплатно</p>
                <h2>Гость не подключился</h2>
                <code class="core" role="alert">{guest.error}</code>
                <p class="sub">Можно повторить или выбрать другой способ ниже.</p>
              {:else if lockedReason}
                <p class="t-label">гость · недоступен</p>
                <h2>Гостевой доступ недоступен</h2>
                <p class="sub">{lockedReason}</p>
              {:else}
                <p class="t-label">гость · бесплатно</p>
                <h2>Гостевой доступ</h2>
                <p class="sub">Квота привязана к этому устройству. Ничего вводить не надо.</p>
              {/if}
            </div>
          </div>
          {#if guest.phase !== "ok" && !lockedReason}
            <ul class="facts"><li><Ico name="clock" /><span>до <b class="num">250&nbsp;000</b> токенов всего</span></li><li><Ico name="clock" /><span>до <b class="num">50&nbsp;000</b> в день</span></li></ul>
          {/if}
          {#if guest.phase === "busy"}
            <div class="k-notice busy" role="status" aria-live="polite">
              <svg class="k-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>
              <span class="n-title">Подключаем гостя…</span>
              <p class="n-body">Получаем квоту для этого устройства. Обычно 1–2 секунды.</p>
            </div>
          {/if}
          <div class="g-acts">
            {#if guest.phase === "ok"}
              <button class="k-btn k-primary k-lg m-press" type="button" data-main onclick={() => finish()}>Открыть рабочее место<span class="k-kbd" aria-hidden="true">↵</span></button>
            {:else if guest.phase === "busy"}
              <button class="k-btn k-primary k-lg" type="button" disabled aria-busy="true"><svg class="k-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>Подключаем…</button>
              <button class="k-btn k-ghost" type="button" onclick={() => { cancelGuest(); void go("computer"); }}>Назад</button>
            {:else}
              {#if !lockedReason}<button class="k-btn k-primary k-lg m-press" type="button" data-main disabled={!system} onclick={() => void connectGuest()}>{guest.phase === "error" ? "Повторить" : "Подключить гостя"}</button>{/if}
              <button class="k-btn k-ghost" type="button" onclick={() => void go("computer")}>Назад</button>
            {/if}
          </div>
        </div>

        <div class="others">
          <button class="k-btn k-ghost more" type="button" aria-expanded={others} aria-controls="others-body" onclick={toggleOthers}>
            Другие способы: свой ключ, локальная модель<Ico name="chevron" class="chev {others ? 'up' : ''}" />
          </button>
          {#if others}
            <div id="others-body" class="o-body m-rise">
              <section class="way" class:on={open === "key"} aria-labelledby="w-key">
                <header>
                  <Ico name="lock" />
                  <div><h3 id="w-key">Свой ключ API</h3><p>Anthropic, OpenAI, OpenRouter или любой совместимый адрес</p></div>
                  {#if open !== "key"}<button class="k-btn k-sm" type="button" onclick={() => { open = "key"; error = ""; }}>Настроить</button>{/if}
                </header>
                {#if open === "key"}
                  <form class="form" onsubmit={(e) => { e.preventDefault(); void saveOwn("key"); }}>
                    <div class="pair">
                      <div class="k-field" role="radiogroup" aria-label="Протокол">
                        <span class="lbl">Протокол</span>
                        <div class="seg">
                          <button type="button" role="radio" aria-checked={keyKind === "anthropic"} onclick={() => chooseKind("anthropic")}>Anthropic</button>
                          <button type="button" role="radio" aria-checked={keyKind === "openai"} onclick={() => chooseKind("openai")}>OpenAI-протокол</button>
                        </div>
                      </div>
                      <label class="k-field"><span class="lbl">Модель</span><input class="k-input mono" bind:value={keyModel} disabled={busy} spellcheck="false" autocomplete="off" placeholder="id модели" /></label>
                    </div>
                    <label class="k-field">
                      <span class="lbl">Адрес API</span>
                      <input class="k-input mono" bind:value={keyUrl} disabled={busy} spellcheck="false" autocomplete="off" aria-invalid={error === URL_INVALID} />
                      {#if error === URL_INVALID}<span class="err-line" role="alert"><Ico name="alert" />{URL_INVALID}</span>{/if}
                    </label>
                    <label class="k-field">
                      <span class="lbl">Ключ</span>
                      <input class="k-input mono" type="password" bind:value={key} disabled={busy} autocomplete="off" spellcheck="false" placeholder="sk-…" aria-invalid={error === KEY_MISSING} aria-describedby="key-note" />
                      {#if error === KEY_MISSING}<span class="err-line" role="alert"><Ico name="alert" />{KEY_MISSING}</span>{/if}
                      <span class="hint" id="key-note">Уходит в ядро один раз и хранится в файле с правами только для вас.</span>
                    </label>
                    <div><button class="k-btn m-press" type="submit" disabled={busy} aria-busy={busy}>{busy ? "Подключаем…" : "Подключить"}</button></div>
                  </form>
                {/if}
              </section>

              <section class="way" class:on={open === "local"} aria-labelledby="w-local">
                <header>
                  <Ico name="box" />
                  <div><h3 id="w-local">Локальная модель</h3><p>Ollama, LM Studio, адрес вида http://localhost:11434</p></div>
                  {#if open !== "local"}<button class="k-btn k-sm" type="button" onclick={() => { open = "local"; error = ""; }}>Настроить</button>{/if}
                </header>
                {#if open === "local"}
                  <form class="form" onsubmit={(e) => { e.preventDefault(); void saveOwn("local"); }}>
                    <div class="pair">
                      <div class="k-field" role="radiogroup" aria-label="Протокол">
                        <span class="lbl">Протокол</span>
                        <div class="seg">
                          <button type="button" role="radio" aria-checked={localProtocol === "ollama"} onclick={() => (localProtocol = "ollama")}>Ollama</button>
                          <button type="button" role="radio" aria-checked={localProtocol === "openai"} onclick={() => (localProtocol = "openai")}>OpenAI-совместимый</button>
                        </div>
                      </div>
                      <label class="k-field"><span class="lbl">Модель</span><input class="k-input mono" bind:value={localModel} disabled={busy} spellcheck="false" autocomplete="off" placeholder="id модели" /></label>
                    </div>
                    <label class="k-field">
                      <span class="lbl">Адрес сервера</span>
                      <input class="k-input mono" bind:value={localUrl} disabled={busy} spellcheck="false" autocomplete="off" aria-invalid={error === URL_INVALID} />
                      {#if error === URL_INVALID}<span class="err-line" role="alert"><Ico name="alert" />{URL_INVALID}</span>{/if}
                      <span class="hint">Ключ не нужен: сервер у вас или в вашей сети.</span>
                    </label>
                    <div><button class="k-btn m-press" type="submit" disabled={busy} aria-busy={busy}>{busy ? "Подключаем…" : "Подключить"}</button></div>
                  </form>
                {/if}
              </section>

              <section class="way soon" aria-labelledby="w-acc">
                <header>
                  <Ico name="user" />
                  <div><h3 id="w-acc">Аккаунт IsoCode</h3><p>квота больше гостевой, не привязана к устройству</p></div>
                  <span class="soon-tag">скоро</span>
                </header>
              </section>

              {#if error && error !== KEY_MISSING && error !== URL_INVALID}
                <div class="k-notice err" role="alert">
                  <Ico name="x-circle" />
                  <span class="n-title">Ядро ответило ошибкой</span>
                  <code class="core">{error}</code>
                </div>
              {/if}
            </div>
          {/if}
        </div>
      </div>
    {/if}
  </div>
  {/key}
  {/if}

  <p class="lock"><Ico name="lock" />Ключи остаются на этом компьютере</p>
</div>

<style>
  .page { width: min(var(--setup-w), 100% - var(--space-6)); margin: 0 auto; padding: var(--space-7) 0 var(--space-7); min-height: calc(100dvh - var(--titlebar-h)); }

  .top { display: flex; align-items: center; gap: var(--space-4); }
  .wordmark { font: 400 var(--fs-2xl) / 1 var(--font-display); letter-spacing: var(--tracking-display); }
  .wordmark span { color: var(--accent); }
  .ink { width: 12rem; height: 3rem; display: flex; align-items: center; overflow: visible; }
  .ink :global(svg) { width: 100%; height: auto; }
  .theme { margin-left: auto; width: var(--control-h); padding: 0; }

  .steps { margin: var(--space-6) 0 0; display: flex; align-items: center; gap: var(--space-3); list-style: none; padding: 0; font-size: var(--fs-sm); }
  .steps li { display: flex; align-items: center; gap: var(--space-2); color: var(--text-muted); }
  .steps .n { width: 1.5rem; height: 1.5rem; display: grid; place-items: center; border: 1px solid var(--border-strong); border-radius: 50%; font: 500 var(--fs-xs) / 1 var(--font-sans); font-variant-numeric: tabular-nums; background: var(--surface); }
  .steps li[aria-current="step"] { color: var(--text); font-weight: 600; }
  .steps li[aria-current="step"] .n { border-color: var(--accent-strong); color: var(--accent-text); box-shadow: 0 0 0 3px var(--accent-soft); }
  .steps li.done .n { border-color: color-mix(in oklab, var(--success) 50%, transparent); background: var(--success-soft); color: var(--success); }
  .steps .n :global(.k-ico) { width: 0.8rem; height: 0.8rem; }
  .steps .line { flex: 0 0 var(--space-7); height: 1px; background: var(--border-strong); padding: 0; }
  .again { margin: var(--space-3) 0 0; font-size: var(--fs-xs); color: var(--text-muted); }

  .swap { animation: m-rise var(--dur-slow) var(--ease-out) both; }
  .head { margin-top: var(--space-5); display: grid; gap: var(--space-2); }
  .head h1 { margin: 0; }
  .head h1:focus-visible { box-shadow: none; }
  .head p { margin: 0; color: var(--text-muted); max-width: 36rem; }
  .stack { margin-top: var(--space-5); display: grid; gap: var(--space-5); }
  .critical-wrap { margin-top: var(--space-5); }

  .list { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-2); }
  .mono { font-family: var(--font-mono); }
  .num { font-variant-numeric: tabular-nums; }

  .card { position: relative; display: grid; gap: var(--space-3); padding: var(--space-5) var(--space-6); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-2); }
  .card:not(.guest) { grid-template-columns: auto 1fr; align-items: center; gap: var(--space-4); }
  .enter { animation: m-rise var(--dur-slow) var(--ease-out) both; }
  .card h2 { margin: 0; font: 400 var(--fs-xl) / var(--lh-snug) var(--font-display); letter-spacing: var(--tracking-tight); }
  .sum { margin: var(--space-1) 0 0; font-size: var(--fs-xs); color: var(--text-muted); }
  .check-draw path { stroke-dasharray: 1 1; animation: m-ink var(--dur-slow) var(--ease-out) both; }

  .grp { display: flex; align-items: baseline; gap: var(--space-2); margin: 0 0 var(--space-2) var(--space-1); }
  .grp .num { color: var(--text-muted); font-family: var(--font-sans); letter-spacing: 0; }
  .grp .opt { color: var(--text-muted); letter-spacing: 0; text-transform: none; font-size: var(--fs-xs); }
  .blocks { display: grid; gap: var(--space-3); }
  .blocks .grp { margin-bottom: 0; }
  .wrap { position: relative; }
  .wrap.block::before { content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 3px; background: var(--danger); border-radius: var(--radius-md) 0 0 var(--radius-md); z-index: 1; }
  .wrap > .pill { position: absolute; top: var(--space-3); right: var(--space-3); z-index: 1; }
  .pill { display: inline-flex; align-items: center; height: 1.375rem; padding: 0 var(--space-2); border: 1px solid var(--border-strong); border-radius: var(--radius-pill); font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); background: var(--surface); white-space: nowrap; }
  .wrap.block > .pill, .finding.block .pill { color: var(--danger); border-color: color-mix(in oklab, var(--danger) 45%, transparent); background: var(--danger-soft); }
  .wrap:not(.block) > .pill { color: var(--success); border-color: color-mix(in oklab, var(--success) 45%, transparent); background: var(--success-soft); }

  .finding { position: relative; display: grid; grid-template-columns: auto 1fr; gap: var(--space-4); padding: var(--space-4) var(--space-5); border: 1px solid var(--border); border-radius: var(--radius-lg); background: var(--surface-raised); box-shadow: var(--shadow-2); margin-bottom: var(--space-3); }
  .blocks .finding { margin-bottom: 0; }
  .finding.block { border-left: 3px solid var(--danger); }
  .finding.improve { background: var(--surface); box-shadow: none; }
  .finding h3 { margin: 0; display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; font-size: var(--fs-md); font-weight: 600; }
  .finding p { margin: var(--space-1) 0 0; color: var(--text-muted); font-size: var(--fs-sm); max-width: 38rem; }
  .finding .acts { margin-top: var(--space-3); display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-3); }
  .finding .core { display: block; margin-top: var(--space-2); font: 400 var(--fs-xs) / 1.45 var(--font-mono); color: var(--danger); overflow-wrap: anywhere; white-space: pre-wrap; }

  .passed { border: 1px solid var(--border); border-radius: var(--radius-lg); background: var(--surface); font-size: var(--fs-sm); }
  .passed summary { display: flex; align-items: center; gap: var(--space-3); padding: var(--space-3) var(--space-4); cursor: pointer; list-style: none; color: var(--text-muted); border-radius: inherit; }
  .passed summary::-webkit-details-marker { display: none; }
  .passed summary:focus-visible { box-shadow: var(--ring); }
  .passed summary :global(.k-ico:first-child) { color: var(--success); }
  .passed summary :global(.chev) { margin-left: auto; transition: transform var(--dur-fast) var(--ease-standard); }
  .passed[open] summary :global(.chev) { transform: rotate(180deg); }
  .passed ul { list-style: none; margin: 0; padding: 0 var(--space-4) var(--space-3); display: grid; gap: var(--space-1); }
  .passed li { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: var(--space-3); padding: var(--space-1) 0; color: var(--text-muted); font-size: var(--fs-xs); }
  .passed li :global(.k-ico) { width: 0.875rem; height: 0.875rem; color: var(--success); }
  .passed li .mono { color: var(--text); text-align: right; overflow-wrap: anywhere; }

  .bar { margin-top: var(--space-6); padding-top: var(--space-4); border-top: 1px solid var(--border); display: flex; align-items: center; gap: var(--space-4); min-height: 4.5rem; }
  .bar .note { margin: 0; flex: 1; display: flex; gap: var(--space-2); align-items: flex-start; font-size: var(--fs-sm); color: var(--text-muted); }
  .bar .note :global(.k-ico) { margin-top: 0.2em; }
  .bar .note :global(.okc) { color: var(--success); }
  .bar .note :global(.warnc) { color: var(--warning); }

  .guest { gap: var(--space-4); }
  .guest.ok { border-color: color-mix(in oklab, var(--success) 40%, var(--border)); }
  .g-head { display: flex; gap: var(--space-4); align-items: flex-start; }
  .g-head > div { min-width: 0; display: grid; gap: var(--space-1); }
  .g-head .t-label { margin: 0; display: inline-flex; align-items: center; gap: var(--space-1); }
  .g-head .okl { color: var(--success); }
  .g-head .okl :global(.k-ico) { width: 0.875rem; height: 0.875rem; }
  .sub { margin: 0; color: var(--text-muted); font-size: var(--fs-sm); }
  .g-head .core { justify-self: start; max-width: 100%; margin: var(--space-1) 0; padding: 2px var(--space-2); border-radius: var(--radius-xs); background: var(--danger-soft); font: 400 var(--fs-xs) / 1.45 var(--font-mono); overflow-wrap: anywhere; white-space: pre-wrap; }
  .facts { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-5); font-size: var(--fs-sm); color: var(--text-muted); }
  .facts li { display: inline-flex; align-items: center; gap: var(--space-2); }
  .facts b { color: var(--text); font-weight: 600; }
  .g-acts { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }

  .more { justify-self: start; margin-left: calc(var(--space-3) * -1); }
  .more :global(.chev) { transition: transform var(--dur-fast) var(--ease-standard); }
  .more :global(.chev.up) { transform: rotate(180deg); }
  .o-body { display: grid; gap: var(--space-2); margin-top: var(--space-2); }
  .way { border: 1px solid var(--border); border-radius: var(--radius-lg); background: var(--surface); }
  .way.on { background: var(--surface-raised); }
  .way header { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: var(--space-3); padding: var(--space-3) var(--space-4); }
  .way header :global(.k-ico) { color: var(--text-muted); }
  .way h3 { margin: 0; font-size: var(--fs-sm); font-weight: 600; }
  .way header p { margin: 0; font-size: var(--fs-sm); color: var(--text-muted); }
  .way.soon { border-style: dashed; }
  .soon-tag { padding: 0 var(--space-2); height: 1.375rem; display: inline-flex; align-items: center; border: 1px solid var(--border-strong); border-radius: var(--radius-pill); font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); }
  .form { display: grid; gap: var(--space-3); padding: 0 var(--space-4) var(--space-4) calc(var(--space-4) + 1rem + var(--space-3)); }
  .pair { display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-3); }
  .seg { display: inline-flex; flex-wrap: wrap; padding: 3px; gap: 2px; border-radius: var(--radius-sm); background: var(--surface-sunken); border: 1px solid var(--border); justify-self: start; }
  .seg button { height: calc(var(--control-h) - 8px); padding: 0 var(--space-3); border: 1px solid transparent; border-radius: var(--radius-xs); background: transparent; color: var(--text-muted); font-size: var(--fs-sm); cursor: pointer; white-space: nowrap; }
  .seg button:hover { color: var(--text); }
  .seg button:focus-visible { box-shadow: var(--ring); }
  .seg button[aria-checked="true"] { background: var(--surface-raised); border-color: var(--border); color: var(--text); box-shadow: var(--shadow-1); font-weight: 600; }

  .lock { display: flex; align-items: center; gap: var(--space-2); margin: var(--space-5) 0 0; font-size: var(--fs-xs); color: var(--text-muted); }
  .lock :global(.k-ico) { width: 0.875rem; height: 0.875rem; }
  .t-small { font-size: var(--fs-xs); color: var(--text-muted); }

  @media (max-width: 560px) {
    .ink { display: none; }
    .pair { grid-template-columns: 1fr; }
    .form { padding-left: var(--space-4); }
    .bar { flex-direction: column; align-items: stretch; }
  }
</style>
