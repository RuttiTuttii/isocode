<script lang="ts">
  // "Новый проект": name, folder (text with a suggested path), git. the folder is checked by the core while you type
  // (250 ms after the last key); an existing folder turns the dialog into "Открыть проект". the workspace under it is inert,
  // the focus is held inside, Esc closes (not while the core works), the opener gets the focus back.
  // states and texts: docs/design/settings-projects/SPEC.md, screen B
  import { onDestroy, onMount, tick } from "svelte";
  import { gitDownload } from "../../lib/gitDownload.svelte";
  import { percent, progressText } from "../../lib/gitfix";
  import {
    dialogModel, failureView, folderName, joinPath, nameFromFolder, stepRows, tildePath, NAME_MAX,
    type Probe, type ProjectFailure, type StepId,
  } from "../../lib/projects";
  import { projects, projectUi } from "../../lib/projectStore.svelte";
  import { runProjectCreate, runProjectOpen, runProjectProbe } from "../../lib/projectsApi";
  import Ico from "./Ico.svelte";

  let dialog = $state<HTMLElement>();
  let nameInput = $state<HTMLInputElement>();
  let pathInput = $state<HTMLInputElement>();

  let name = $state("");
  let nameTouched = $state(false);
  let folderText = $state("");
  let folderPicked = $state(false);
  let editing = $state(projectUi.dialogMode === "folder");
  let initGit = $state(true);
  let probe = $state<Probe | null>(null);
  let probing = $state(false);
  let phase = $state<"edit" | "busy" | "error">("edit");
  let done = $state<StepId[]>([]);
  let failure = $state<ProjectFailure | null>(null);
  let copied = $state(false);

  const baseDir = $derived(projects.projectsDir || (projects.home ? joinPath(projects.home, "IsoCode") : "IsoCode"));
  const suggested = $derived(joinPath(baseDir, folderName(name).folder));
  const path = $derived((folderPicked ? folderText.trim() : name.trim() ? suggested : ""));
  const busy = $derived(phase === "busy");
  const model = $derived(dialogModel({ name, folderPicked, probe, probing, initGit, gitFound: projects.gitFound, busy }));
  const withGit = $derived(model.mode === "open" ? !probe?.isRepo : initGit);
  const rows = $derived(stepRows(done, withGit));
  const fail = $derived(failure ? failureView(failure, model.mode) : null);
  const show = (p: string) => tildePath(p, projects.home);
  const mac = typeof navigator !== "undefined" && /mac|iphone|ipad/i.test(navigator.platform || navigator.userAgent);

  // ---- the folder check: 250 ms after the last change, newest answer wins ----
  let ticket = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  function recheck(immediate = false) {
    clearTimeout(timer);
    const target = path;
    if (!target) {
      probe = null;
      probing = false;
      return;
    }
    probing = true;
    const mine = ++ticket;
    timer = setTimeout(async () => {
      const result = await runProjectProbe(target);
      if (mine !== ticket) return;
      probing = false;
      if (!result.ok) {
        probe = null;
        failure = result;
        phase = "error";
        return;
      }
      probe = result;
      // an opened folder lends its name until the person types their own
      if ((result.state === "repo" || result.state === "not_empty") && !nameTouched) name = nameFromFolder(result.path || target);
    }, immediate ? 0 : 250);
  }

  // anything the person changes after a failure takes them back to editing
  function edited() {
    if (phase === "error") {
      phase = "edit";
      failure = null;
    }
  }

  $effect(() => {
    void path;
    recheck();
  });

  // git arrived through the download: the check runs again, the button turns on by itself
  $effect(() => {
    if (gitDownload.phase === "done") recheck(true);
  });

  async function submit() {
    if (!model.canSubmit || busy) return;
    phase = "busy";
    failure = null;
    done = [];
    const onStep = (s: { step: StepId; ok: boolean }) => {
      if (s.ok) done = [...done, s.step];
    };
    const trimmed = name.trim();
    const result = model.mode === "open"
      ? await runProjectOpen({ path, name: trimmed }, onStep)
      : await runProjectCreate(trimmed, path, initGit, onStep);
    if (result.ok) {
      projects.adopt(result.project);
      projectUi.closeDialog();
      return;
    }
    failure = result;
    // the folder changed under us: look again, the dialog may now be an "open" one
    if (result.code === "not_empty" || result.code === "is_repo") {
      phase = "edit";
      failure = null;
      recheck(true);
      return;
    }
    if (result.needGit) {
      projects.gitFound = false;
      phase = "edit";
      failure = null;
      recheck(true);
      return;
    }
    phase = "error";
  }

  function close() {
    if (!busy) projectUi.closeDialog();
  }

  async function copyError() {
    try {
      await navigator.clipboard.writeText(failure?.error ?? "");
      copied = true;
      setTimeout(() => (copied = false), 2000);
    } catch {
      // no clipboard in this webview: the text is selectable on screen
    }
  }

  function settingsGit() {
    projectUi.closeDialog();
    location.hash = "#/settings/git";
  }

  async function editFolder() {
    editing = true;
    if (!folderPicked && !folderText) folderText = suggested;
    await tick();
    pathInput?.focus();
    pathInput?.select();
  }

  // ---- keys: Esc closes, Enter is the main button, Tab stays inside ----
  function focusable(): HTMLElement[] {
    return Array.from(dialog?.querySelectorAll<HTMLElement>("button:not(:disabled), input:not(:disabled), a[href], [tabindex]:not([tabindex='-1'])") ?? []).filter((el) => el.offsetParent !== null);
  }
  function onkeydown(e: KeyboardEvent) {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close();
    } else if (e.key === "Enter" && !(e.target instanceof HTMLButtonElement) && !(e.target instanceof HTMLAnchorElement) && !e.isComposing) {
      e.preventDefault();
      void submit();
    } else if (e.key === "Tab") {
      const items = focusable();
      if (!items.length) return;
      const first = items[0]!;
      const last = items[items.length - 1]!;
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    }
  }

  onMount(() => {
    void tick().then(() => (editing && projectUi.dialogMode === "folder" ? pathInput : nameInput)?.focus());
  });
  onDestroy(() => {
    clearTimeout(timer);
    ticket++;
    const back = projectUi.returnTo;
    projectUi.returnTo = null;
    void tick().then(() => back?.isConnected && back.focus());
  });

  const phaseText = $derived(
    phase === "busy" ? `Создаём проект. ${rows.filter((r) => r.state === "done").map((r) => r.label).join(", ")}` : ""
  );
</script>

<!-- the scrim is only a picture: closing happens through the button, Esc or Cancel, never by a stray click -->
<div class="scrim" aria-hidden="true"></div>
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div class="dialog" role="dialog" tabindex="-1" aria-modal="true" aria-labelledby="dlg-h" bind:this={dialog} {onkeydown}>
  <header>
    <span class="k-tile"><Ico name="folder-plus" /></span>
    <div>
      <h2 id="dlg-h">{model.title}</h2>
      <p>{model.subtitle}</p>
    </div>
    <button class="icon-btn" type="button" aria-label="Закрыть" disabled={busy} onclick={close}><Ico name="x" /></button>
  </header>

  <div class="body">
    {#if model.needGit}
      <div class="k-notice warn" role="alert">
        <Ico name="alert" />
        <span class="n-title">Git не найден</span>
        <p class="n-body">Без него проект не создать. Портативный Git ставится в папку приложения, без прав администратора.</p>
        {#if gitDownload.phase === "running"}
          <div class="n-act dl">
            <div class="k-progress" role="progressbar" aria-label="Установка Git" aria-valuemin="0" aria-valuemax="100"
              aria-valuenow={gitDownload.progress?.stage === "download" ? percent(gitDownload.progress.done, gitDownload.progress.total) : undefined}
              aria-valuetext={progressText(gitDownload.progress)}
              class:indet={gitDownload.progress?.stage !== "download"}
              style="--v:{gitDownload.progress?.stage === 'download' ? gitDownload.progress.done / (gitDownload.progress.total || 1) : 0}">
              <i></i>
            </div>
            <span class="t-small num">{progressText(gitDownload.progress)}</span>
          </div>
        {:else}
          {#if gitDownload.phase === "failed"}
            <code class="core" role="alert">{gitDownload.error}</code>
          {/if}
          <div class="n-act">
            <button class="k-btn k-primary k-sm m-press" type="button" onclick={() => void gitDownload.start()}><Ico name="download" />{gitDownload.phase === "failed" ? "Повторить" : "Скачать Git"}</button>
            <span class="t-small num">38 МБ</span>
          </div>
        {/if}
      </div>
    {/if}

    <label class="name-row k-field">
      <span class="top"><span class="lbl">Название</span>{#if model.counter}<span class="count" aria-live="polite">{model.counter}</span>{/if}</span>
      <input class="k-input" bind:this={nameInput} bind:value={name} disabled={busy} spellcheck="false" autocomplete="off" aria-describedby="name-hint"
        oninput={() => { nameTouched = true; edited(); }} />
      <span class="hint" id="name-hint">{model.nameHint}</span>
    </label>

    <div class="k-field" role="group" aria-labelledby="folder-lbl">
      <span class="lbl" id="folder-lbl">Папка</span>
      <div class="where-box" class:bad={model.folderBad}>
        {#if editing}
          <input class="k-input mono" bind:this={pathInput} bind:value={folderText} disabled={busy} spellcheck="false" autocomplete="off" aria-label="Путь к папке"
            aria-invalid={model.folderBad} aria-describedby={model.folderBad ? "folder-err" : undefined}
            placeholder={suggested} oninput={() => { folderPicked = true; edited(); }} />
        {:else}
          <div class="where-line">
            <Ico name="folder" />
            <span class="k-path path" title={path || suggested}><bdi>{show(path || suggested)}</bdi></span>
            {#if !folderPicked}<span class="default">по умолчанию</span>{/if}
          </div>
        {/if}
        <div class="where-line">
          <span class="tag" aria-live="polite">{model.tag}</span>
          {#if !editing}<button class="k-btn k-sm" type="button" style="margin-left:auto" disabled={busy} onclick={() => void editFolder()}>Указать другую…</button>{/if}
        </div>
      </div>
      {#if model.folderBad}
        <div class="where-err" id="folder-err" role="alert">
          <Ico name={probe?.state === "no_permission" ? "lock" : "alert"} />
          <span>{model.folderError}</span>
        </div>
      {/if}
    </div>

    {#if model.gitOption !== "hidden"}
      <div class="gitopt">
        <label class="k-check"><input type="checkbox" bind:checked={initGit} disabled={busy || model.gitOption === "disabled"} />
          <span>Инициализировать git<small>{model.gitOption === "disabled" ? "станет доступно, когда git будет установлен" : "создадим репозиторий, ветку main и первый пустой коммит"}</small></span>
        </label>
      </div>
    {/if}

    {#if model.repoNote}
      <p class="repo-note"><Ico name="check" /><span>{model.repoNote}</span></p>
    {/if}
    {#if model.notEmpty}
      <div class="k-notice warn">
        <Ico name="alert" />
        <span class="n-title">Папка не пуста</span>
        <p class="n-body">{model.notEmpty}</p>
      </div>
    {/if}

    {#if busy}
      <div class="k-notice busy" role="status" aria-live="polite">
        <svg class="k-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>
        <span class="n-title">{model.mode === "open" ? "Открываем проект…" : "Создаём проект…"}</span>
        <ul class="steps n-body">
          {#each rows as r (r.id)}
            <li class:pending={r.state === "pending"} class="m-rise">
              {#if r.state === "done"}<Ico name="check" class="okc" />{:else if r.state === "current"}<svg class="k-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>{:else}<span class="wait"></span>{/if}
              {r.label}{#if r.code}<code>{r.code}</code>{/if}
            </li>
          {/each}
        </ul>
        <span class="k-sr" aria-live="polite">{phaseText}</span>
      </div>
    {/if}

    {#if fail && failure}
      <div class="k-notice err" role="alert">
        <Ico name="x-circle" />
        <span class="n-title">{fail.title}</span>
        <code class="core">{fail.text}</code>
        {#if fail.leftFolder}<p class="n-body">Папка <code>{show(path)}</code> осталась, повтор её подхватит.</p>{/if}
        <div class="n-act">
          {#if fail.identity}<button class="k-btn k-sm" type="button" onclick={settingsGit}>Указать имя и e-mail</button>{/if}
          <button class="k-link t-small" type="button" onclick={() => void copyError()}>{copied ? "Скопировано" : "Скопировать текст ошибки"}</button>
        </div>
      </div>
    {/if}
  </div>

  <footer>
    <span class="hint">{#if !busy}<span class="k-kbd">esc</span> закрыть{/if}</span>
    <button class="k-btn k-ghost" type="button" disabled={busy} onclick={close}>Отмена</button>
    {#if busy}
      <button class="k-btn k-primary" type="button" disabled aria-busy="true"><svg class="k-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>{model.mode === "open" ? "Открываем…" : "Создаём…"}</button>
    {:else}
      <button class="k-btn k-primary m-press" type="button" disabled={!model.canSubmit} onclick={() => void submit()} aria-keyshortcuts="Enter">
        <span>{phase === "error" ? "Повторить" : model.primary}</span>{#if model.canSubmit}<span class="k-kbd" aria-hidden="true">↵</span>{/if}
      </button>
    {/if}
  </footer>
</div>

<style>
  .scrim { position: fixed; inset: 0; z-index: var(--z-modal); background: var(--overlay); animation: m-fade var(--dur-base) var(--ease-standard) both; }
  .dialog {
    position: fixed; z-index: var(--z-modal); left: 0; right: 0; top: var(--dialog-top); margin: 0 auto; width: min(var(--dialog-w), 100% - var(--space-6));
    max-height: calc(100dvh - var(--dialog-top) - var(--space-5)); display: flex; flex-direction: column;
    background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-3);
    animation: m-scale var(--dur-base) var(--ease-out) both;
  }
  header { padding: var(--space-5) var(--space-5) 0; display: flex; gap: var(--space-3); align-items: flex-start; }
  header h2 { margin: 0; font: 400 var(--fs-xl) / var(--lh-snug) var(--font-display); letter-spacing: var(--tracking-tight); }
  header p { margin: var(--space-1) 0 0; font-size: var(--fs-sm); color: var(--text-muted); }
  .icon-btn { margin-left: auto; width: var(--control-h); height: var(--control-h); flex: none; display: grid; place-items: center; border: 1px solid transparent; border-radius: var(--radius-sm); background: transparent; color: var(--text-muted); cursor: pointer; }
  .icon-btn:hover:not(:disabled) { color: var(--text); border-color: var(--border); background: var(--surface); }
  .icon-btn:focus-visible { box-shadow: var(--ring); }
  .icon-btn:disabled { opacity: 0.5; cursor: not-allowed; }
  .body { padding: var(--space-5); display: grid; gap: var(--space-4); overflow-y: auto; min-height: 0; }
  footer { padding: var(--space-3) var(--space-5); display: flex; align-items: center; gap: var(--space-2); border-top: 1px solid var(--border); background: var(--surface); border-radius: 0 0 var(--radius-lg) var(--radius-lg); }
  footer .hint { margin-right: auto; font-size: var(--fs-xs); color: var(--text-muted); display: inline-flex; align-items: center; gap: var(--space-1); }

  .name-row .top { display: flex; justify-content: space-between; align-items: baseline; }
  .count { font-size: var(--fs-xs); color: var(--text-muted); font-variant-numeric: tabular-nums; }
  .where-box { display: grid; gap: var(--space-2); padding: var(--space-3); border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface); }
  .where-box.bad { border-color: var(--danger); }
  .where-line { display: flex; align-items: center; gap: var(--space-2); min-width: 0; }
  .where-line :global(.k-ico) { color: var(--text-muted); }
  .where-line .path { flex: 1; font-size: var(--fs-sm); color: var(--text); }
  .tag { font-size: var(--fs-xs); color: var(--text-muted); white-space: nowrap; font-variant-numeric: tabular-nums; }
  .default { font-size: var(--fs-2xs); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); white-space: nowrap; }
  .where-err { display: flex; gap: var(--space-2); font-size: var(--fs-xs); color: var(--danger); align-items: flex-start; }
  .where-err :global(.k-ico) { width: 0.875rem; height: 0.875rem; margin-top: 2px; flex: none; }
  .gitopt { padding-top: var(--space-1); }
  .repo-note { margin: 0; display: flex; gap: var(--space-2); align-items: flex-start; font-size: var(--fs-sm); color: var(--text-muted); }
  .repo-note :global(.k-ico) { color: var(--success); margin-top: 3px; }
  .dl { align-items: stretch; flex-direction: column; gap: var(--space-1); }

  .steps { margin: 0; padding: 0; list-style: none; display: grid; gap: var(--space-2); font-size: var(--fs-sm); }
  .steps li { display: flex; gap: var(--space-3); align-items: center; }
  .steps li :global(.okc) { color: var(--success); }
  .steps li .k-spin { color: var(--accent-strong); }
  .steps li .wait { width: 1rem; height: 1rem; border: 1px dashed var(--border-strong); border-radius: 50%; flex: none; }
  .steps li.pending { color: var(--text-muted); }
  .steps code { color: var(--text-muted); font-size: var(--fs-xs); margin-left: auto; }
  .num { font-variant-numeric: tabular-nums; }
</style>
