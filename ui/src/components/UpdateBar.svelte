<script lang="ts">
  // app update: a quiet version line with «Проверить обновления» in the sidebar footer and, when a new version
  // exists, a non-modal card in the corner («Обновить» / «Позже», progress, retry). nothing for portable copies.
  import { onMount } from "svelte";
  import AgentMark from "./ui/AgentMark.svelte";
  import { inTauri } from "../lib/env";
  import {
    bannerVisible, createUpdater, initialState, previewMode, progressPercent, progressText, shortNotes, stubPort, tauriPort,
    type UpdaterState,
  } from "../lib/update";

  let s = $state<UpdaterState>(initialState());

  const preview = previewMode(location.hash);
  // no core in a plain browser tab: stubs, and only when the address asks for them
  const port = inTauri() ? tauriPort() : preview ? stubPort(preview) : null;
  const updater = port ? createUpdater(port, (next) => (s = next)) : null;

  onMount(() => {
    if (!updater) return;
    updater.start(preview ? 800 : undefined);
    // «progress» is for looking at the bar: begin the download without a click
    if (preview === "progress") {
      const t = setTimeout(async () => {
        await updater.checkNow(true);
        void updater.install();
      }, 1200);
      return () => (clearTimeout(t), updater.stop());
    }
    return () => updater.stop();
  });

  const percent = $derived(progressPercent(s.downloaded, s.total));
  const busy = $derived(s.phase === "downloading" || s.phase === "installing");
  // screen readers hear every tenth of the download, not every chunk
  const announce = $derived.by(() => {
    if (s.phase === "installing") return "Установка обновления";
    if (s.phase === "downloading") return percent === null ? "Загрузка обновления" : `Загрузка обновления: ${Math.floor(percent / 10) * 10}%`;
    if (s.phase === "error") return s.error;
    return "";
  });
  const notes = $derived(shortNotes(s.update?.notes));
  const verdict = $derived(
    s.phase === "checking" ? "Проверяю…"
      : s.verdict === "current" ? `У вас последняя версия ${s.version}`
      : s.verdict === "available" && s.update ? `Доступна версия ${s.update.version}`
      : s.verdict === "failed" ? "Не удалось проверить, попробуйте позже"
      : "",
  );
</script>

{#if s.portable === false}
  <div class="line">
    <span class="ver">версия <code>{s.version || "—"}</code></span>
    <button type="button" class="link" disabled={s.phase === "checking" || busy} onclick={() => updater?.checkNow(true)}>Проверить обновления</button>
    <span class="verdict" role="status" aria-live="polite">{verdict}</span>
  </div>

  {#if bannerVisible(s) && s.update}
    <section class="card m-rise t-{s.phase === 'error' ? 'danger' : 'info'}" aria-label="Обновление приложения">
      <span class="icon"><AgentMark state={s.phase === "error" ? "error" : busy ? "reading" : "idle"} size={20} still={!busy} label={s.phase === "error" ? "ошибка" : "обновление"} /></span>
      <div class="body">
        <b>{s.phase === "error" ? "Обновление не установлено" : `Доступна версия ${s.update.version}`}</b>

        {#if s.phase === "available"}
          {#if notes}<p class="notes">{notes}</p>{/if}
          <div class="actions">
            <button type="button" class="btn primary" onclick={() => updater?.install()}>Обновить</button>
            <button type="button" class="btn" onclick={() => updater?.later()}>Позже</button>
          </div>
        {:else if busy}
          <div class="bar" class:indeterminate={percent === null} role="progressbar" aria-label="Загрузка обновления" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent ?? undefined} aria-valuetext={progressText(s.downloaded, s.total)}>
            <i style:width={percent === null ? undefined : `${percent}%`}></i>
          </div>
          <p class="meter">{s.phase === "installing" ? "Устанавливаю, приложение перезапустится само" : progressText(s.downloaded, s.total)}</p>
        {:else if s.phase === "error"}
          <p class="notes">{s.error}</p>
          <div class="actions">
            <button type="button" class="btn primary" onclick={() => updater?.install()}>Повторить</button>
            <button type="button" class="btn" onclick={() => updater?.later()}>Закрыть</button>
          </div>
        {/if}
      </div>
    </section>
  {/if}

  <p class="sr-only" role="status" aria-live="polite">{announce}</p>
{/if}

<style>
  .line { display: flex; flex-wrap: wrap; align-items: baseline; gap: var(--space-1) var(--space-3); font-size: var(--fs-xs); color: var(--text-muted); }
  .ver code { font: var(--fs-xs) var(--font-mono); color: var(--text); }
  .link { padding: 0; background: none; border: 0; color: var(--text-muted); font-size: var(--fs-xs); cursor: pointer; text-decoration: none; transition: color var(--dur-fast) var(--ease-standard); }
  .link:hover:not(:disabled) { color: var(--accent-text); text-decoration: underline; }
  .link:disabled { color: var(--text-faint); cursor: default; }
  .verdict { flex-basis: 100%; min-height: 1.2em; color: var(--text-muted); }
  .verdict:empty { display: none; }

  .card { --tone: var(--info); --tone-soft: var(--info-soft); position: fixed; right: var(--space-5); bottom: var(--space-5); z-index: var(--z-toast); width: min(23rem, calc(100vw - 2 * var(--space-4))); display: grid; grid-template-columns: 24px minmax(0, 1fr); gap: var(--space-3); padding: var(--space-3) var(--space-4); background: color-mix(in srgb, var(--tone-soft) 70%, var(--surface-raised)); border: 1px solid color-mix(in srgb, var(--tone) 30%, var(--border)); border-left: 3px solid var(--tone); border-radius: var(--radius-md); box-shadow: var(--shadow-2); }
  .t-danger { --tone: var(--danger); --tone-soft: var(--danger-soft); }
  .icon { display: grid; place-items: start center; padding-top: 1px; }
  .body { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; font-size: var(--fs-sm); line-height: var(--lh-body); color: var(--text-muted); }
  b { color: var(--tone); font-weight: 600; }
  p { margin: 0; }
  .notes { overflow-wrap: anywhere; }

  .actions { display: flex; gap: var(--space-2); margin-top: var(--space-1); }
  .btn { min-height: 30px; padding: 0 var(--space-4); background: var(--surface-raised); color: var(--text); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: 500; cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard), border-color var(--dur-fast) var(--ease-standard); }
  .btn:hover { background: var(--surface-sunken); }
  .btn.primary { background: var(--accent-strong); border-color: var(--accent-strong); color: var(--text-inverse); }
  .btn.primary:hover { background: var(--accent-text); border-color: var(--accent-text); }
  .btn:focus-visible, .link:focus-visible { outline: none; box-shadow: var(--ring); }

  .bar { position: relative; height: 6px; overflow: hidden; background: var(--surface-sunken); border-radius: var(--radius-pill); }
  .bar i { position: absolute; inset: 0 auto 0 0; display: block; background: var(--tone); border-radius: inherit; transition: width var(--dur-base) var(--ease-standard); }
  .bar.indeterminate i { width: 35%; animation: slide 1.4s var(--ease-in-out) infinite; }
  .meter { font: var(--fs-xs) var(--font-mono); color: var(--text-muted); }
  @keyframes slide { from { transform: translateX(-100%); } to { transform: translateX(290%); } }
  @media (prefers-reduced-motion: reduce) { .bar.indeterminate i { animation: none; } }
  :global(:root[data-motion="off"]) .bar.indeterminate i { animation: none; }

  .sr-only { position: absolute; width: 1px; height: 1px; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
</style>
