<script lang="ts">
  // fixes the two git problems of a fresh machine without leaving the app:
  //  (a) git is missing and the gateway publishes a portable one: one button downloads it into the user's folder
  //      (no administrator rights), with stages, progress, the core's error verbatim and a retry;
  //  (b) git has no user.name / user.email: two fields and a save button.
  // self-contained: it only needs the preflight report to decide what to show, so the settings screen can mount it as is.
  // `recheck` re-runs whatever preflight the host uses; the fresh report goes back through `onchanged`
  import { onMount, tick } from "svelte";
  import { runGitIdentityShow, runGitIdentitySet, runGitInstall, runPreflight } from "../../lib/api";
  import { announcement, gitFixState, hasErrors, percent, progressText, stageStates, validateIdentity, type GitProgress, type GitStage, type IdentityErrors } from "../../lib/gitfix";
  import type { PreflightReport } from "../../lib/setup";
  import { isFailure, type FailureEnvelope } from "../../lib/types";
  import AgentMark from "../ui/AgentMark.svelte";
  import Notice from "../onboarding/Notice.svelte";

  interface Props {
    report: PreflightReport | null;
    recheck?: () => Promise<PreflightReport | FailureEnvelope>;
    onchanged?: (report: PreflightReport) => void;
    // all: whatever applies; install / identity: only that block (the wizard shows each in its own place)
    mode?: "all" | "install" | "identity";
  }
  let { report, recheck = () => runPreflight(".", "system"), onchanged, mode = "all" }: Props = $props();

  const fix = $derived(gitFixState(report));

  // ---- (a) download ----
  let phase = $state<"idle" | "running" | "failed" | "rechecking" | "done">("idle");
  let progress = $state<GitProgress | null>(null);
  let stage = $state<GitStage | null>(null);
  let installError = $state("");
  let installedAs = $state("");
  let retry = $state<HTMLButtonElement>();
  const showInstall = $derived(mode !== "identity" && (fix.installable || phase !== "idle"));
  const stages = $derived(stageStates(stage, phase === "rechecking" || phase === "done"));
  const pct = $derived(phase === "rechecking" || phase === "done" ? 100 : progress?.stage === "download" ? percent(progress.done, progress.total) : stage && stage !== "download" ? 100 : 0);
  const announce = $derived(
    phase === "running" ? announcement(progress)
      : phase === "failed" ? `Не удалось установить Git. ${installError}`
      : phase === "done" ? "Git установлен." : ""
  );

  async function adopt(): Promise<boolean> {
    const result = await recheck();
    if (!Array.isArray((result as Partial<PreflightReport>).checks)) return false;
    onchanged?.(result as PreflightReport);
    return true;
  }

  async function install() {
    if (phase === "running" || phase === "rechecking") return;
    phase = "running";
    installError = "";
    progress = null;
    stage = null;
    const result = await runGitInstall((p) => {
      progress = p;
      stage = p.stage;
    });
    if (isFailure(result)) {
      installError = result.error;
      phase = "failed";
      await tick();
      retry?.focus({ preventScroll: true });
      return;
    }
    installedAs = result.version || result.path;
    phase = "rechecking";
    await adopt();
    phase = "done";
  }

  // ---- (b) name and e-mail ----
  let name = $state("");
  let email = $state("");
  let saved = $state({ name: "", email: "" });
  let loaded = $state(false);
  let touched = $state(false);
  let saving = $state(false);
  let identityError = $state("");
  let justSaved = $state(false);
  let nameInput = $state<HTMLInputElement>();
  let emailInput = $state<HTMLInputElement>();
  const errors = $derived<IdentityErrors>(touched ? validateIdentity(name, email) : {});
  const showIdentity = $derived(mode !== "install" && (fix.found || justSaved));

  async function loadIdentity() {
    if (loaded) return;
    loaded = true;
    // the report already knows the values when the name is missing; otherwise the core is asked
    if (fix.identityMissing) {
      saved = { name: fix.name, email: fix.email };
    } else {
      const current = await runGitIdentityShow();
      if (!isFailure(current)) saved = { name: current.name, email: current.email };
    }
    if (!name) name = saved.name;
    if (!email) email = saved.email;
  }

  $effect(() => {
    if (showIdentity) void loadIdentity();
  });

  async function save(event: SubmitEvent) {
    event.preventDefault();
    if (saving) return;
    touched = true;
    identityError = "";
    justSaved = false;
    const problems = validateIdentity(name, email);
    if (hasErrors(problems)) {
      await tick();
      (problems.name ? nameInput : emailInput)?.focus();
      return;
    }
    saving = true;
    const result = await runGitIdentitySet(name, email);
    saving = false;
    if (isFailure(result)) {
      identityError = result.error;
      return;
    }
    saved = { name: result.name, email: result.email };
    name = result.name;
    email = result.email;
    touched = false;
    justSaved = true;
    await adopt();
  }

  onMount(() => {
    if (showIdentity) void loadIdentity();
  });
</script>

{#if showInstall || showIdentity}
  <div class="gitfix">
    <p class="sr-only" aria-live="polite">{announce}</p>

    {#if showInstall}
      <section class="card" aria-labelledby="gitfix-title" aria-busy={phase === "running" || phase === "rechecking"}>
        <div class="top">
          <span class="glyph" aria-hidden="true">
            <AgentMark state={phase === "done" ? "done" : phase === "failed" ? "error" : phase === "idle" ? "waiting" : "running"} size={22} still={phase === "idle"} />
          </span>
          <div class="text">
            <h2 id="gitfix-title">{phase === "done" ? "Git установлен" : "Git не найден"}</h2>
            {#if phase === "done"}
              <p class="sub verbatim">{installedAs}</p>
            {:else}
              <p class="sub">Без прав администратора, из вашего хранилища. Портативная копия ляжет в папку пользователя, систему не трогаем.</p>
            {/if}
          </div>
        </div>

        {#if phase === "idle"}
          <div class="row">
            <button class="primary m-press" type="button" onclick={() => void install()}>Скачать Git (38 МБ)</button>
          </div>
        {:else if phase === "failed"}
          <div class="problem">
            <Notice tone="danger" title="Не удалось установить Git"><p class="verbatim">{installError}</p></Notice>
          </div>
          <div class="row">
            <button bind:this={retry} class="primary m-press" type="button" onclick={() => void install()}>Повторить</button>
          </div>
        {:else}
          <div class="progress">
            <div class="track" role="progressbar" aria-label="Установка Git" aria-valuemin="0" aria-valuemax="100" aria-valuenow={pct} aria-valuetext={phase === "done" ? "готово" : progressText(progress)}>
              <span class="fill" style="width:{pct}%"></span>
            </div>
            <p class="figures">{phase === "done" ? "Готово" : phase === "rechecking" ? "Проверяю, что Git работает…" : progressText(progress)}</p>
            <ol class="stages">
              {#each stages as s (s.id)}
                <li class="stage s-{s.state}" aria-current={s.state === "current" ? "step" : undefined}>
                  <AgentMark state={s.state === "done" ? "done" : s.state === "current" ? "running" : "idle"} size={16} still={s.state === "pending"} label={s.state === "done" ? "готово" : s.state === "current" ? "идёт" : "ждёт"} />
                  {s.label}
                </li>
              {/each}
            </ol>
          </div>
        {/if}
      </section>
    {/if}

    {#if showIdentity}
      <form class="card identity" onsubmit={save} novalidate aria-labelledby="gitfix-id-title">
        <div class="top">
          <span class="glyph" aria-hidden="true"><AgentMark state={saved.name && saved.email ? "done" : "waiting"} size={22} still /></span>
          <div class="text">
            <h2 id="gitfix-id-title">Имя и e-mail для коммитов</h2>
            <p class="sub">Git подписывает ими то, что делают агенты. Сохраняется для всех ваших репозиториев (<code>git config --global</code>).</p>
          </div>
        </div>
        <p class="current" role="status">
          {#if saved.name && saved.email}
            Сейчас: <b>{saved.name}</b> <span class="mono">&lt;{saved.email}&gt;</span>
          {:else if saved.name || saved.email}
            Сейчас задано только: <b>{saved.name || saved.email}</b>
          {:else}
            Сейчас не задано.
          {/if}
        </p>
        <div class="fields">
          <label class="field">
            <span>Имя</span>
            <input bind:this={nameInput} bind:value={name} autocomplete="name" spellcheck="false" placeholder="Анна Иванова" disabled={saving} aria-invalid={!!errors.name} aria-describedby={errors.name ? "gitfix-name-err" : undefined} oninput={() => (justSaved = false)} />
            {#if errors.name}<small id="gitfix-name-err" class="invalid m-rise" role="alert"><AgentMark state="error" size={14} label="ошибка" /> {errors.name}</small>{/if}
          </label>
          <label class="field">
            <span>E-mail</span>
            <input bind:this={emailInput} bind:value={email} type="email" inputmode="email" autocomplete="email" spellcheck="false" placeholder="anna@example.com" disabled={saving} aria-invalid={!!errors.email} aria-describedby={errors.email ? "gitfix-email-err" : undefined} oninput={() => (justSaved = false)} />
            {#if errors.email}<small id="gitfix-email-err" class="invalid m-rise" role="alert"><AgentMark state="error" size={14} label="ошибка" /> {errors.email}</small>{/if}
          </label>
        </div>
        {#if identityError}
          <Notice tone="danger" title="Не удалось сохранить"><p class="verbatim">{identityError}</p></Notice>
        {/if}
        <div class="row">
          <button class="primary m-press" type="submit" disabled={saving} aria-busy={saving}>
            {#if saving}<span class="spin" aria-hidden="true"><AgentMark state="calling" size={16} /></span>{/if}
            {saving ? "Сохраняю…" : "Сохранить"}
          </button>
          {#if justSaved}
            <span class="saved m-fade" role="status"><AgentMark state="done" size={16} label="готово" /> Сохранено</span>
          {/if}
        </div>
      </form>
    {/if}
  </div>
{/if}

<style>
  .gitfix { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .card { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); box-shadow: var(--shadow-1); color: var(--text); animation: m-rise var(--dur-slow) var(--ease-out) both; }
  .top { display: grid; grid-template-columns: 28px minmax(0, 1fr); gap: var(--space-3); }
  .glyph { display: grid; place-items: start center; padding-top: 2px; }
  .text { display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; }
  h2 { margin: 0; font-size: var(--fs-md); font-weight: 600; }
  .sub { margin: 0; font-size: var(--fs-sm); line-height: var(--lh-body); color: var(--text-muted); text-wrap: pretty; }
  .verbatim { font: var(--fs-xs) / 1.5 var(--font-mono); color: var(--text); white-space: pre-wrap; overflow-wrap: anywhere; }
  .sub.verbatim { color: var(--text-muted); }
  code { font: 0.88em var(--font-mono); padding: 1px 6px; background: var(--surface-sunken); border: 1px solid var(--border); border-radius: var(--radius-xs); color: var(--text); overflow-wrap: anywhere; }
  .problem :global(p) { margin: 0; }

  .row { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-3); }
  button { display: inline-flex; align-items: center; justify-content: center; gap: var(--space-2); height: var(--control-h); padding: 0 var(--space-5); border: 0; border-radius: var(--radius-sm); background: var(--text); color: var(--text-inverse); box-shadow: var(--shadow-1); font-size: var(--fs-sm); font-weight: 500; cursor: pointer; white-space: nowrap; }
  button:hover:not(:disabled) { background: color-mix(in srgb, var(--text) 86%, var(--accent)); }
  button:disabled { opacity: 0.5; cursor: default; }
  button[aria-busy="true"] { opacity: 1; cursor: progress; }
  button:focus-visible { outline: none; box-shadow: var(--ring); }
  .spin { display: inline-grid; }
  .spin :global(.mark) { color: inherit; }

  /* the bar is a thin rule that fills left to right; the numbers and the stage words say the same in text */
  .progress { display: flex; flex-direction: column; gap: var(--space-2); }
  .track { height: 6px; background: var(--surface-sunken); border: 1px solid var(--border); border-radius: var(--radius-pill); overflow: hidden; }
  .fill { display: block; height: 100%; background: var(--accent-strong); border-radius: inherit; transition: width var(--dur-base) var(--ease-standard); }
  .figures { margin: 0; font: 500 var(--fs-sm) / 1.3 var(--font-mono); color: var(--text); }
  .stages { list-style: none; display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-4); margin: 0; padding: 0; font-size: var(--fs-xs); color: var(--text-faint); }
  .stage { display: inline-flex; align-items: center; gap: var(--space-1); }
  .s-current { color: var(--text); font-weight: 600; }
  .s-done { color: var(--text-muted); }

  .current { margin: 0; font-size: var(--fs-sm); color: var(--text-muted); overflow-wrap: anywhere; }
  .current b { color: var(--text); font-weight: 600; }
  .mono { font-family: var(--font-mono); font-size: var(--fs-xs); }
  .fields { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-3); }
  .field { display: flex; flex-direction: column; gap: 6px; min-width: 0; font-size: var(--fs-xs); color: var(--text-muted); font-weight: 500; }
  input { height: var(--control-h); min-width: 0; padding: 0 var(--space-3); background: var(--surface); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); color: var(--text); font: var(--fs-sm) var(--font-mono); outline: none; transition: border-color var(--dur-fast) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-standard), background-color var(--dur-fast) var(--ease-standard); }
  input:hover:not(:disabled) { border-color: var(--text-faint); }
  input:focus-visible { border-color: var(--accent-strong); box-shadow: var(--ring); background: var(--surface-raised); }
  input:disabled { opacity: 0.6; }
  input[aria-invalid="true"] { border-color: var(--danger); }
  .invalid { display: flex; align-items: flex-start; gap: var(--space-2); color: var(--danger); font-weight: 500; font-size: var(--fs-2xs); line-height: 1.4; }
  .saved { display: inline-flex; align-items: center; gap: var(--space-2); font-size: var(--fs-sm); color: var(--success); font-weight: 500; }

  .sr-only { position: absolute; width: 1px; height: 1px; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

  @media (max-width: 560px) {
    .fields { grid-template-columns: minmax(0, 1fr); }
  }
</style>
