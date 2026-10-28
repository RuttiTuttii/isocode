<script lang="ts">
  // «Скачать модель» for an ollama provider: a name, then a bar with percent and bytes, cancel, and an end state of its own
  // (success or the server's text). progress comes from `harness models pull` as ndjson (lib/modelsApi.ts)
  import { onDestroy, onMount } from "svelte";
  import { modelsPull, type PullHandle } from "../../lib/modelsApi";
  import { pullAnnouncement, pullPercent, pullStatus, pullText, reasonText, validateModelName, type PullProgress } from "../../lib/models";

  interface Props {
    root: string;
    provider: string;
    // browser preview: fill in a name and start at once
    demo?: boolean;
    // called after a model arrived, so the lists can be read again
    ondone: (model: string) => void;
    // "make it the default of this provider"
    onuse: (model: string) => void;
    onclose: () => void;
  }
  let { root, provider, demo = false, ondone, onuse, onclose }: Props = $props();

  let name = $state("");
  let phase = $state<"idle" | "running" | "done" | "failed">("idle");
  let progress = $state<PullProgress | null>(null);
  let touched = $state(false);
  let failure = $state("");
  let cancelled = $state(false);
  let got = $state("");
  let said = $state("");
  let input = $state<HTMLInputElement>();
  let handle: PullHandle | null = null;

  const clean = $derived(name.trim());
  const problem = $derived(validateModelName(clean));
  // an empty field is not scolded until the first press of the button
  const shown = $derived(clean || touched ? problem : "");
  const pct = $derived(pullPercent(progress));

  async function start() {
    touched = true;
    if (problem || phase === "running") return;
    phase = "running";
    progress = null;
    failure = "";
    cancelled = false;
    said = "Начинаю скачивание.";
    handle = modelsPull(root, provider, clean, (p) => {
      progress = p;
      const next = pullAnnouncement(p);
      if (next !== said) said = next;
    });
    const result = await handle.done;
    handle = null;
    if (result.ok) {
      phase = "done";
      got = result.model;
      said = `Модель ${result.model} скачана.`;
      ondone(result.model);
    } else if (result.reason === "cancelled") {
      phase = "idle";
      cancelled = true;
      said = "Скачивание отменено.";
    } else {
      phase = "failed";
      failure = result.reason === "pull_failed" ? result.error : `${reasonText(result.reason)}${result.error && result.error !== reasonText(result.reason) ? `: ${result.error}` : ""}`;
      said = "Скачивание не удалось.";
    }
  }

  function cancel() {
    handle?.cancel();
  }

  function again() {
    phase = "idle";
    name = "";
    touched = false;
    void Promise.resolve().then(() => input?.focus());
  }

  onMount(() => {
    if (demo) {
      name = "qwen2.5:7b";
      void start();
    } else input?.focus({ preventScroll: true });
  });
  // leaving the screen stops a download that nobody watches any more
  onDestroy(() => handle?.cancel());
</script>

<section class="pull m-rise" aria-label="Скачать модель в {provider}" data-keep-open={phase === "running" ? "" : undefined}>
  <p class="sr" role="status" aria-live="polite">{said}</p>

  {#if phase === "running"}
    <div class="run">
      <div class="top">
        <span class="stat muted"><svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg><b class="mono">{clean}</b></span>
        <span class="stage">{pullStatus(progress?.status ?? "")}</span>
      </div>
      <div class="bar" class:indet={pct === null} role="progressbar" aria-label="Скачивание {clean}" aria-valuemin="0" aria-valuemax="100" aria-valuenow={pct ?? undefined} aria-valuetext={pullText(progress)} style="--v:{pct === null ? 0 : pct / 100}">
        <i></i>
      </div>
      <div class="bottom">
        <span class="num count">{pullText(progress)}</span>
        <button class="btn btn-sm btn-ghost" type="button" onclick={cancel}>Отмена</button>
      </div>
    </div>
  {:else if phase === "done"}
    <div class="snote ok" role="status">
      <svg class="ico check" viewBox="0 0 24 24" aria-hidden="true"><path pathLength="1" d="M5 12.5 10 17 19 7" /></svg>
      <span class="n-title">Модель скачана</span>
      <span class="n-body mono">{got}</span>
      <div class="n-act">
        <button class="btn btn-sm" type="button" onclick={() => onuse(got)}>Сделать моделью по умолчанию</button>
        <button class="btn btn-sm btn-ghost" type="button" onclick={again}>Скачать ещё</button>
        <button class="btn btn-sm btn-ghost" type="button" onclick={onclose}>Готово</button>
      </div>
    </div>
  {:else}
    {#if phase === "failed"}
      <div class="snote err" role="alert">
        <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
        <span class="n-title">Не скачалось</span>
        <code class="core">{failure}</code>
      </div>
    {:else if cancelled}
      <p class="desc m-fade" role="status">Скачивание отменено. Начатое Ollama обычно докачивает при повторной попытке.</p>
    {/if}
    <form class="ask" onsubmit={(e) => { e.preventDefault(); void start(); }}>
      <label class="field">
        <span class="lbl">Название модели в каталоге Ollama</span>
        <input class="input mono" bind:this={input} bind:value={name} spellcheck="false" autocomplete="off" placeholder="qwen2.5:7b" aria-invalid={!!shown} aria-describedby="pull-hint" />
      </label>
      <div class="acts">
        <button class="btn btn-sm btn-primary m-press" type="submit"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11M7 10l5 5 5-5M5 20h14" /></svg>{phase === "failed" ? "Повторить" : "Скачать"}</button>
        <button class="btn btn-sm btn-ghost" type="button" onclick={onclose}>Закрыть</button>
      </div>
      <span class="hint" id="pull-hint" class:bad={!!shown} role={shown ? "alert" : undefined}>{shown || "Имя и тег, например qwen2.5:7b или llama3.2:3b. Файл большой: идёт через сервер Ollama."}</span>
    </form>
  {/if}
</section>

<style>
  .pull { margin-top: var(--space-3); padding: var(--space-4); border: 1px dashed var(--border-strong); border-radius: var(--radius-md); background: var(--surface); display: grid; gap: var(--space-3); }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
  .ask { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: var(--space-2) var(--space-3); align-items: end; }
  .field { display: grid; gap: var(--space-1); font-size: var(--fs-sm); min-width: 0; }
  .lbl { font-weight: 500; }
  .acts { display: flex; gap: var(--space-1); }
  .hint { grid-column: 1 / -1; font-size: var(--fs-xs); color: var(--text-muted); }
  .hint.bad { color: var(--danger); }
  .input:focus-visible { border-color: var(--accent-strong); box-shadow: var(--ring); outline: none; }
  .btn:focus-visible { box-shadow: var(--ring); }

  .run { display: grid; gap: var(--space-2); }
  .top { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); min-width: 0; }
  .top b { font-weight: 600; color: var(--text); overflow: hidden; text-overflow: ellipsis; }
  .stage { font-size: var(--fs-xs); color: var(--text-muted); animation: m-fade var(--dur-base) var(--ease-standard) both; }
  .bottom { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
  .count { font-size: var(--fs-sm); font-weight: 500; }
  .num { font-variant-numeric: tabular-nums; }

  .bar { position: relative; height: 8px; border-radius: var(--radius-pill); background: var(--surface-sunken); overflow: hidden; }
  .bar i { position: absolute; inset: 0; border-radius: inherit; background: var(--accent-strong); transform-origin: left center; transform: scaleX(var(--v, 0)); transition: transform 320ms var(--ease-out); overflow: hidden; }
  /* a light sweep runs along the filled part while the download is alive */
  .bar i::after { content: ""; position: absolute; inset: 0; background: linear-gradient(100deg, transparent 30%, color-mix(in oklab, var(--text-inverse) 55%, transparent) 50%, transparent 70%); background-size: 200% 100%; animation: m-shimmer 1.4s linear infinite; }
  .bar.indet i { width: 35%; transform: none; animation: sweep 1.4s var(--ease-in-out) infinite; }
  @keyframes sweep { from { transform: translateX(-100%); } to { transform: translateX(300%); } }
  :root[data-motion="off"] .bar i::after, :root[data-motion="reduced"] .bar i::after { animation: none; opacity: 0; }
  :root[data-motion="off"] .bar.indet i, :root[data-motion="reduced"] .bar.indet i { animation: none; width: 100%; opacity: 0.4; }
  :root[data-motion="off"] .bar i, :root[data-motion="reduced"] .bar i { transition: none; }
  @media (prefers-reduced-motion: reduce) {
    :root:not([data-motion="full"]) .bar i::after { animation: none; opacity: 0; }
    :root:not([data-motion="full"]) .bar.indet i { animation: none; width: 100%; opacity: 0.4; }
    :root:not([data-motion="full"]) .bar i { transition: none; }
  }

  .check path { stroke-dasharray: 1 1; animation: m-ink var(--dur-slow) var(--ease-out) both; }
  @media (max-width: 560px) { .ask { grid-template-columns: minmax(0, 1fr); } }
</style>
