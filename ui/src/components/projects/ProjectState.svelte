<script lang="ts">
  // what the main area shows instead of the chat when there is nothing to chat in: no project yet (first run lands here),
  // the open project's folder is gone, or the core could not read the list. one component, three states
  import { tick } from "svelte";
  import { tildePath } from "../../lib/projects";
  import { projects, projectUi } from "../../lib/projectStore.svelte";
  import Ico from "./Ico.svelte";

  const mac = typeof navigator !== "undefined" && /mac|iphone|ipad/i.test(navigator.platform || navigator.userAgent);
  const dir = $derived(tildePath(projects.projectsDir || `${projects.home}/IsoCode`, projects.home));
  const current = $derived(projects.current);

  let finding = $state(false);
  let target = $state("");
  let busy = $state(false);
  let error = $state("");
  let input = $state<HTMLInputElement>();
  let findButton = $state<HTMLButtonElement>();

  async function startFind() {
    finding = true;
    target = "";
    error = "";
    await tick();
    input?.focus();
  }

  async function relocate() {
    if (!current || !target.trim() || busy) return;
    busy = true;
    error = "";
    const failed = await projects.relocate(current.id, target.trim());
    busy = false;
    if (failed) error = failed.error;
    else finding = false;
  }

  async function forget() {
    if (!current) return;
    const gone = await projects.forget(current.id);
    if (gone) projectUi.showToast("Проект убран из списка", () => void projects.restore(gone));
  }
</script>

{#if projects.status === "loading"}
  <div class="state" role="status"><span class="k-sr">Читаем список проектов…</span></div>
{:else if projects.status === "error"}
  <div class="state">
    <div class="card enter" role="alert">
      <span class="k-tile err"><Ico name="alert" /></span>
      <h2>Список проектов не прочитался</h2>
      <code class="core">{projects.error}</code>
      <p class="t-small">Папки проектов на диске не тронуты. Можно повторить чтение.</p>
      <div class="btns"><button class="k-btn k-primary m-press" type="button" onclick={() => void projects.load()}>Повторить</button></div>
    </div>
  </div>
{:else if current && !current.available}
  <div class="state">
    <div class="card enter" role="alert">
      <span class="k-tile warn"><Ico name="folder-off" /></span>
      <h2>Папка проекта не найдена</h2>
      <div class="pathbox" title={current.path}>{tildePath(current.path, projects.home)}</div>
      <p class="t-small">Её переместили, переименовали или удалили. История задач осталась в IsoCode: укажите новое место, и всё продолжится.</p>
      {#if finding}
        <form class="find" onsubmit={(e) => { e.preventDefault(); void relocate(); }}>
          <label class="k-field">
            <span class="lbl">Новое место папки</span>
            <input class="k-input mono" bind:this={input} bind:value={target} disabled={busy} spellcheck="false" autocomplete="off" aria-invalid={!!error} aria-describedby={error ? "find-err" : undefined}
              placeholder={current.path} oninput={() => (error = "")} />
            {#if error}<span class="err-line" id="find-err" role="alert"><Ico name="alert" />{error}</span>{/if}
          </label>
          <div class="btns">
            <button class="k-btn k-primary m-press" type="submit" disabled={!target.trim() || busy} aria-busy={busy}>{busy ? "Привязываем…" : "Привязать папку"}</button>
            <button class="k-btn k-ghost" type="button" disabled={busy} onclick={() => { finding = false; void tick().then(() => findButton?.focus()); }}>Отмена</button>
          </div>
        </form>
      {:else}
        <div class="btns">
          <button bind:this={findButton} class="k-btn k-primary m-press" type="button" onclick={() => void startFind()}><Ico name="search" />Найти папку…</button>
          <button class="k-btn m-press" type="button" onclick={() => void forget()}>Убрать из списка</button>
          <button class="k-btn k-ghost" type="button" onclick={() => (projectUi.switcher = true)}>Открыть другой проект</button>
        </div>
      {/if}
    </div>
  </div>
{:else}
  <div class="state">
    <div class="empty">
      <svg class="art" viewBox="0 0 180 90" aria-hidden="true">
        <path class="dash" d="M8 78 H 172" />
        <path class="ink m-ink" pathLength="1" d="M10 70 C 30 40, 60 30, 74 48 C 84 62, 62 70, 58 56 C 54 42, 82 36, 110 46" />
        <path class="slash m-ink" style="--i:6" pathLength="1" d="M128 82 L 150 18" />
      </svg>
      <h1 class="t-title">Создайте первый проект</h1>
      <p>Проект это папка с git-репозиторием. Агенты работают в своих ветках, основная меняется только после «Влить».</p>
      <div class="row-btns">
        <button class="k-btn k-primary k-lg m-press" type="button" onclick={(e) => projectUi.openDialog(e.currentTarget)}><Ico name="plus" />Новый проект</button>
        <button class="k-btn k-lg m-press" type="button" onclick={(e) => projectUi.openDialog(e.currentTarget, "folder")}><Ico name="folder" />Открыть папку…</button>
        <span class="hint k-kbds" aria-hidden="true"><span class="k-kbd">{mac ? "⌘" : "Ctrl"}</span><span class="k-kbd">{mac ? "⇧" : "Shift"}</span><span class="k-kbd">N</span></span>
      </div>
      <p class="where">Новые проекты ложатся в <code>{dir}</code>. Поменять можно в настройках.</p>
    </div>
  </div>
{/if}

<style>
  .state { flex: 1; min-height: 0; display: grid; place-items: center; padding: var(--space-6); overflow: auto; }
  .empty { width: min(40rem, 100%); display: grid; gap: var(--space-4); justify-items: start; }
  .empty p { margin: 0; color: var(--text-muted); }
  .empty h1 { margin: 0; }
  .art { width: 9rem; height: 4.5rem; overflow: visible; }
  .art path { fill: none; stroke-linecap: round; stroke-linejoin: round; }
  .art .ink { stroke: var(--text); stroke-width: 2; }
  .art .slash { stroke: var(--accent); stroke-width: 3; }
  .art .dash { stroke: var(--border-strong); stroke-width: 1.5; stroke-dasharray: 4 5; }
  .row-btns { display: flex; flex-wrap: wrap; gap: var(--space-2); align-items: center; }
  .row-btns .hint { margin-left: var(--space-2); }
  .where { font-size: var(--fs-xs); }
  .where code { color: var(--text); font: 400 0.95em var(--font-mono); }

  .card {
    width: min(36rem, 100%); display: grid; gap: var(--space-3); padding: var(--space-5) var(--space-6);
    background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-2);
  }
  .enter { animation: m-rise var(--dur-slow) var(--ease-out) both; }
  h2 { margin: 0; font: 400 var(--fs-xl) / var(--lh-snug) var(--font-display); letter-spacing: var(--tracking-tight); }
  .card p { margin: 0; color: var(--text-muted); }
  .pathbox { padding: var(--space-2) var(--space-3); border: 1px dashed var(--border-strong); border-radius: var(--radius-sm); background: var(--surface); font: 400 var(--fs-sm) / 1.4 var(--font-mono); overflow-wrap: anywhere; text-decoration: line-through; text-decoration-color: var(--text-faint); color: var(--text-muted); }
  .core { font: 400 var(--fs-xs) / 1.45 var(--font-mono); padding: var(--space-2) var(--space-3); border-radius: var(--radius-xs); background: var(--surface); overflow-wrap: anywhere; white-space: pre-wrap; }
  .btns { display: flex; flex-wrap: wrap; gap: var(--space-2); }
  .find { display: grid; gap: var(--space-3); }
</style>
