<script lang="ts">
  // app update: a quiet version line with «Проверить обновления» in the sidebar footer and, when a new version
  // exists, a non-modal card in the sidebar footer («Обновить» / «Позже», progress, retry). nothing for portable copies.
  import { onMount, untrack } from "svelte";
  import AgentMark from "./ui/AgentMark.svelte";
  import { inTauri } from "../lib/env";
  import {
    autoCheckEnabled, bannerVisible, browserFlagStore, createUpdater, initialState, previewMode, progressPercent, progressText, shortNotes, stubPort, tauriPort,
    type PreviewMode, type UpdaterState,
  } from "../lib/update";

  // variant "section" is the same updater drawn as rows of the settings screen («Обновления»): it only asks for the state and
  // checks on the button, the background checks stay with the bar in the sidebar. `stub` feeds the browser preview there
  interface Props { variant?: "bar" | "section"; stub?: PreviewMode | null; onupdate?: (version: string | null) => void }
  let { variant = "bar", stub = null, onupdate }: Props = $props();
  const section = untrack(() => variant === "section");

  let s = $state<UpdaterState>(initialState());
  let checkedAt = $state<Date | null>(null);

  const preview = untrack(() => stub) ?? previewMode(location.hash);
  // no core in a plain browser tab: stubs, and only when the address asks for them
  const port = inTauri() ? tauriPort() : preview ? stubPort(preview) : null;
  const updater = port ? createUpdater(port, (next) => (s = next)) : null;

  async function check() {
    await updater?.checkNow(true);
    checkedAt = new Date();
  }

  onMount(() => {
    if (!updater) return;
    if (section) {
      void updater.init().then(() => {
        if (stub === "available" || stub === "none") return check();
        // one quiet look when the screen opens (not in a preview), so the contents list can show a new version
        if (!stub && autoCheckEnabled(browserFlagStore())) return updater.checkNow();
      });
      return () => updater.stop();
    }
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

  $effect(() => onupdate?.(s.update?.version ?? null));

  const percent = $derived(progressPercent(s.downloaded, s.total));
  const busy = $derived(s.phase === "downloading" || s.phase === "installing");
  // screen readers hear every tenth of the download, not every chunk
  const announce = $derived.by(() => {
    if (s.phase === "installing") return "Установка обновления";
    if (s.phase === "downloading") return percent === null ? "Загрузка обновления" : `Загрузка обновления: ${Math.floor(percent / 10) * 10}%`;
    if (s.phase === "error") return s.error;
    return "";
  });
  const notes = $derived(shortNotes(s.update?.notes, 140));
  const verdict = $derived(
    s.phase === "checking" ? "Проверяю…"
      : s.verdict === "current" ? `У вас последняя версия ${s.version}`
      : s.verdict === "available" && s.update ? `Доступна версия ${s.update.version}`
      : s.verdict === "failed" ? "Не удалось проверить, попробуйте позже"
      : "",
  );
</script>

{#if section}
  {#if !updater}
    <span class="desc">Обновления приходят в приложение. В окне браузера их нет.</span>
  {:else if s.portable === null}
    <span class="desc" role="status">Смотрим, как установлено приложение…</span>
  {:else if s.portable}
    <span class="desc">Портативная копия не обновляется сама. Новую версию скачайте и положите на место старой.</span>
  {:else}
    <div class="line">
      <code class="ver-now">{s.version || "—"}</code>
      {#if s.update}
        <span class="stat warn">есть {s.update.version}</span>
      {:else if s.verdict === "current"}
        <span class="stat ok"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7" /></svg>последняя</span>
      {/if}
    </div>
    {#if s.update && s.phase !== "error"}
      <div class="notice ok" role="status">
        <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11M7 10l5 5 5-5M5 20h14" /></svg>
        <span class="n-title">Есть {s.update.version}</span>
        {#if notes}<span class="n-body">{notes}</span>{/if}
        {#if busy}
          <div class="n-body">
            <div class="progress" role="progressbar" aria-label="Загрузка обновления" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent ?? undefined} aria-valuetext={progressText(s.downloaded, s.total)}><i style:--v={(percent ?? 100) / 100}></i></div>
            <span class="desc">{s.phase === "installing" ? "Устанавливаю, приложение перезапустится само" : progressText(s.downloaded, s.total)}</span>
          </div>
        {:else}
          <div class="n-act"><button class="btn btn-sm btn-primary" type="button" onclick={() => updater.install()}>Установить и перезапустить</button></div>
        {/if}
      </div>
    {:else if s.phase === "error"}
      <div class="notice err" role="alert">
        <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
        <span class="n-title">Обновление не установлено</span>
        <span class="n-body">{s.error}</span>
        <div class="n-act"><button class="btn btn-sm btn-primary" type="button" onclick={() => updater.install()}>Повторить</button></div>
      </div>
    {/if}
    {#if s.verdict === "failed"}<span class="desc" role="status">Не удалось проверить, попробуйте позже.</span>
    {:else if checkedAt && !s.update}<span class="desc">Проверено сегодня в {checkedAt.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", hour12: false })}.</span>{/if}
    {#if !s.update && !busy}
      <div class="line">
        <button class="btn btn-sm" type="button" disabled={s.phase === "checking"} onclick={check}>
          {#if s.phase === "checking"}<svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>Проверяем…{:else}Проверить{/if}
        </button>
      </div>
    {/if}
    <p class="sr-only" role="status" aria-live="polite">{announce}</p>
  {/if}
{:else if s.portable === false}
  {#if bannerVisible(s) && s.update}
    <section class="card m-rise t-{s.phase === 'error' ? 'danger' : 'info'}" aria-label="Обновление приложения">
      <div class="body">
        <b class="head"><AgentMark state={s.phase === "error" ? "error" : "idle"} size={20} still={s.phase !== "error"} label={s.phase === "error" ? "ошибка" : "обновление"} /><span>{s.phase === "error" ? "Обновление не установлено" : `Доступна версия ${s.update.version}`}</span></b>

        {#if s.phase === "available"}
          {#if notes}<p class="notes clamp" title={notes}>{notes}</p>{/if}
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

  <div class="line">
    <span class="ver">версия <code>{s.version || "—"}</code></span>
    <button type="button" class="link" disabled={s.phase === "checking" || busy} onclick={() => updater?.checkNow(true)}>Проверить обновления</button>
    <span class="verdict" role="status" aria-live="polite">{verdict}</span>
  </div>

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

  .card { --tone: var(--info); --tone-soft: var(--info-soft); display: block; padding: var(--space-3); background: color-mix(in srgb, var(--tone-soft) 70%, var(--surface-raised)); border: 1px solid color-mix(in srgb, var(--tone) 30%, var(--border)); border-left: 3px solid var(--tone); border-radius: var(--radius-md); }
  .t-danger { --tone: var(--danger); --tone-soft: var(--danger-soft); }
  .head { display: flex; align-items: center; gap: var(--space-2); }
  .body { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; font-size: var(--fs-sm); line-height: var(--lh-body); color: var(--text-muted); }
  b { color: var(--tone); font-weight: 600; }
  p { margin: 0; }
  .notes { overflow-wrap: anywhere; }
  .clamp { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; line-clamp: 3; overflow: hidden; }

  .actions { display: flex; flex-wrap: wrap; gap: var(--space-2); margin-top: var(--space-1); }
  .card .btn { min-height: 30px; padding: 0 var(--space-3); background: var(--surface-raised); color: var(--text); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: 500; cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard), border-color var(--dur-fast) var(--ease-standard); }
  .card .btn:hover { background: var(--surface-sunken); }
  .card .btn.primary { background: var(--accent-strong); border-color: var(--accent-strong); color: var(--text-inverse); }
  .card .btn.primary:hover { background: var(--accent-text); border-color: var(--accent-text); }
  .card .btn:focus-visible, .link:focus-visible { outline: none; box-shadow: var(--ring); }

  .bar { position: relative; height: 6px; overflow: hidden; background: var(--surface-sunken); border-radius: var(--radius-pill); }
  .bar i { position: absolute; inset: 0 auto 0 0; display: block; background: var(--tone); border-radius: inherit; transition: width var(--dur-base) var(--ease-standard); }
  .bar.indeterminate i { width: 35%; animation: slide 1.4s var(--ease-in-out) infinite; }
  .meter { font: var(--fs-xs) var(--font-mono); color: var(--text-muted); }
  @keyframes slide { from { transform: translateX(-100%); } to { transform: translateX(290%); } }
  @media (prefers-reduced-motion: reduce) { .bar.indeterminate i { animation: none; } }
  :global(:root[data-motion="off"]) .bar.indeterminate i { animation: none; }

  .ver-now { font-size: var(--fs-md); }
  .sr-only { position: absolute; width: 1px; height: 1px; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
</style>
