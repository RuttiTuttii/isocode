<script lang="ts" module>
  import type { FailureEnvelope } from "../lib/types";
  import type { PreflightReport } from "../lib/setup";

  // a blocked report also carries ok:false, so it is told apart from a failure envelope by its checks list
  export function isReport(value: PreflightReport | FailureEnvelope): value is PreflightReport {
    return Array.isArray((value as Partial<PreflightReport>).checks);
  }

  // the core could not even run the check: that alone means the app cannot work, shown as one blocking row
  export function envelopeReport(error: string): PreflightReport {
    return {
      ok: false,
      blocking: ["core"],
      failures: 1,
      warnings: 0,
      checks: [{ id: "core", title: "Ядро приложения", status: "fail", detail: error, hint: "Ядро не ответило на проверку. Переустановите приложение.", blocking: true, ms: 0 }],
    };
  }
</script>

<script lang="ts">
  // the one screen for "this machine cannot run IsoCode": at app start (Root) and inside setup (Onboarding).
  // flat paper, no card: a large error mark, a stroke that is cut short, the blocking checks with the core's text
  // verbatim, everything else folded away. retry stays in place and a fix found on retry hands back calmly
  import { onDestroy, onMount, tick } from "svelte";
  import { attentionChecks, blockingChecks, reportText, rowState } from "../lib/setup";
  import AgentMark from "./ui/AgentMark.svelte";
  import Ink from "./onboarding/Ink.svelte";
  import CheckRow from "./onboarding/CheckRow.svelte";
  import Notice from "./onboarding/Notice.svelte";
  import GitFix from "./git/GitFix.svelte";

  interface Props {
    report: PreflightReport;
    retry: () => Promise<PreflightReport | FailureEnvelope>;
    onresolved: (report: PreflightReport) => void;
    onback?: () => void;
    fullscreen?: boolean;
  }
  let { report, retry, onresolved, onback, fullscreen = false }: Props = $props();

  let latest = $state<PreflightReport | null>(null);
  const current = $derived(latest ?? report);
  let phase = $state<"blocked" | "checking" | "resolved">("blocked");
  let leaving = $state(false);
  let retryError = $state("");
  // how many times the user retried and it still blocks: shown so a retry visibly happened
  let attempts = $state(0);
  let copied = $state<"" | "done" | "manual">("");
  let root = $state<HTMLElement>();
  let primary = $state<HTMLButtonElement>();
  let manual = $state<HTMLTextAreaElement>();
  let timers: ReturnType<typeof setTimeout>[] = [];

  const blockers = $derived(blockingChecks(current));
  const others = $derived(current.checks.filter((c) => !(c.status === "fail" && c.blocking)));
  const warnings = $derived(attentionChecks(current).filter((c) => !(c.status === "fail" && c.blocking)));
  const text = $derived(reportText(current));

  const announce = $derived(
    phase === "checking"
      ? "Проверяю ещё раз…"
      : phase === "resolved"
        ? "Проверка прошла, приложение может работать."
        : `Приложение не может работать. Блокирующих проверок: ${blockers.length}.${attempts ? " Проблема осталась." : ""}`
  );

  // a missing git that can be downloaded: the card stays on screen after the download, even once the row is gone
  let gitFixOffered = $state(false);
  $effect(() => {
    if (blockers.some((c) => c.id === "git" && c.data?.installable === true)) gitFixOffered = true;
  });

  // the download fixed something: take over the fresh report exactly like a manual retry would
  async function adopt(result: PreflightReport) {
    if (phase !== "blocked") return;
    latest = result;
    if (blockingChecks(result).length) return;
    phase = "resolved";
    later(handBack, 1400);
    await tick();
    primary?.focus({ preventScroll: true });
  }

  function later(fn: () => void, ms: number) {
    timers.push(setTimeout(fn, ms));
  }

  async function check() {
    if (phase !== "blocked") return;
    phase = "checking";
    retryError = "";
    copied = "";
    // a check that answers in a few milliseconds would only flicker: keep "checking" readable for a moment
    const [result] = await Promise.all([retry(), new Promise((r) => setTimeout(r, 450))]);
    if (!isReport(result)) {
      retryError = result.error;
      attempts += 1;
      phase = "blocked";
    } else if (blockingChecks(result).length) {
      latest = result;
      attempts += 1;
      phase = "blocked";
    } else {
      latest = result;
      phase = "resolved";
      later(handBack, 1400);
    }
    await tick();
    primary?.focus({ preventScroll: true });
  }

  // fade the screen out, then let the caller show what comes next; the timer covers motion turned off
  function handBack() {
    if (leaving) return;
    leaving = true;
    const done = () => onresolved(current);
    const el = root;
    if (!el) return done();
    let fired = false;
    const once = () => {
      if (fired) return;
      fired = true;
      done();
    };
    el.addEventListener("transitionend", once, { once: true });
    later(once, 600);
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      copied = "done";
      later(() => {
        if (copied === "done") copied = "";
      }, 2400);
    } catch {
      // no clipboard access (permissions, insecure context): show the text selected so Ctrl+C works
      copied = "manual";
      await tick();
      manual?.focus();
      manual?.select();
      if (manual) manual.scrollTop = 0;
    }
  }

  onMount(() => {
    void tick().then(() => {
      if (!root?.contains(document.activeElement)) primary?.focus({ preventScroll: true });
    });
  });
  onDestroy(() => timers.forEach(clearTimeout));
</script>

<section class="critical" class:full={fullscreen} class:leaving bind:this={root} aria-labelledby="critical-title" aria-describedby="critical-lead">
  <p class="sr-only" aria-live="polite">{announce}</p>
  <div class="column">
    <div class="head">
      <span class="seal" class:ok={phase === "resolved"} aria-hidden="true">
        {#key phase === "resolved"}
          <span class="m-pop"><AgentMark state={phase === "resolved" ? "done" : phase === "checking" ? "reading" : "error"} size={64} /></span>
        {/key}
      </span>
      <div class="ink-wrap"><Ink name={phase === "resolved" ? "done" : "critical"} /></div>
    </div>

    {#if phase === "resolved"}
      <p class="t-label m-rise" style="--i:1">проверка прошла</p>
      <h1 id="critical-title" class="m-rise" style="--i:2" tabindex="-1">Всё в порядке</h1>
      <p id="critical-lead" class="lead m-rise" style="--i:3">Блокирующих проблем больше нет. Возвращаю к работе…</p>
      <div class="actions m-rise" style="--i:4">
        <button bind:this={primary} class="primary m-press" type="button" disabled={leaving} onclick={handBack}>Продолжить <span class="arrow" aria-hidden="true">→</span></button>
      </div>
    {:else}
      <p class="t-label kicker">
        <AgentMark state="error" size={14} label="ошибка" still />
        критическая ошибка
      </p>
      <h1 id="critical-title" tabindex="-1">Приложение не может работать</h1>
      <p id="critical-lead" class="lead">
        {blockers.length === 1 ? "Одна проверка не прошла, а без неё" : `Не прошли проверки (${blockers.length}), а без них`} IsoCode не сможет запустить агента. Исправьте то, что ниже, и проверьте ещё раз.
      </p>

      {#key attempts}
        <ol class="blockers" aria-busy={phase === "checking"}>
          {#each blockers as c, i (c.id)}
            <li class="blocker m-rise" style="--i:{i}">
              <span class="glyph"><AgentMark state={phase === "checking" ? "reading" : "error"} size={22} label={phase === "checking" ? "проверяю" : "блокирует"} /></span>
              <div class="what">
                <b>{c.title}</b>
                <p class="verbatim">{c.detail}</p>
                {#if c.hint}<p class="fix"><span class="t-label">что сделать</span>{c.hint}</p>{/if}
              </div>
            </li>
          {/each}
        </ol>
      {/key}

      {#if gitFixOffered}
        <GitFix report={current} mode="install" recheck={retry} onchanged={(r) => void adopt(r)} />
      {/if}

      {#if attempts && phase === "blocked" && !retryError}
        <p class="again m-fade" role="status">Проверено ещё раз{attempts > 1 ? ` (${attempts})` : ""}: проблема осталась.</p>
      {/if}
      {#if retryError}
        <Notice tone="danger" title="Проверка не выполнилась"><p class="verbatim">{retryError}</p></Notice>
      {/if}

      {#if others.length}
        <details class="others">
          <summary>
            <span class="chev" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M6 4l4 4-4 4" /></svg></span>
            Остальные проверки
            <span class="count">{warnings.length ? `предупреждений: ${warnings.length}, ` : ""}всего {others.length}</span>
          </summary>
          <ul class="rows">
            {#each others as c, i (c.id)}
              <CheckRow {i} state={rowState(c)} title={c.title} value={c.detail} />
            {/each}
          </ul>
          {#if warnings.some((c) => c.hint)}
            <ul class="hints">
              {#each warnings.filter((c) => c.hint) as c (c.id)}
                <li><b>{c.title}.</b> {c.hint}</li>
              {/each}
            </ul>
          {/if}
        </details>
      {/if}

      <div class="actions">
        {#if onback}<button class="ghost m-press" type="button" disabled={phase === "checking"} onclick={onback}>Назад</button>{/if}
        <button class="ghost m-press" type="button" onclick={() => void copy()}>
          {#if copied === "done"}
            <AgentMark state="done" size={16} label="готово" /> Скопировано
          {:else}
            Скопировать отчёт
          {/if}
        </button>
        <button bind:this={primary} class="primary m-press end" type="button" data-autofocus disabled={phase === "checking"} aria-busy={phase === "checking"} onclick={() => void check()}>
          {#if phase === "checking"}<span class="spin" aria-hidden="true"><AgentMark state="reading" size={16} /></span>{/if}
          {phase === "checking" ? "Проверяю…" : "Проверить ещё раз"}
        </button>
      </div>

      {#if copied === "manual"}
        <label class="manual m-rise">
          <span>Буфер обмена недоступен. Текст выделен, скопируйте его вручную (Ctrl+C или ⌘C).</span>
          <textarea bind:this={manual} readonly rows="6" spellcheck="false">{text}</textarea>
        </label>
      {/if}
    {/if}
  </div>
</section>

<style>
  /* flat paper in one colour, like the setup rail: no card, no frame */
  .critical { display: grid; place-items: center; width: 100%; padding: var(--space-6) 0; background: var(--bg); color: var(--text); opacity: 1; transition: opacity var(--dur-slow) var(--ease-standard); animation: m-fade var(--dur-slow) var(--ease-out) both; }
  .critical.full { min-height: calc(100vh - var(--titlebar-h)); min-height: calc(100dvh - var(--titlebar-h)); padding: var(--space-7) var(--space-6); }
  .critical.leaving { opacity: 0; }
  .column { display: flex; flex-direction: column; gap: var(--space-4); width: min(640px, 100%); }

  .head { display: flex; align-items: flex-end; gap: var(--space-4); margin-bottom: calc(var(--space-2) * -1); }
  .seal { display: grid; place-items: center; width: 88px; height: 88px; flex: none; border-radius: 50%; background: var(--danger-soft); color: var(--danger); transition: background-color var(--dur-slow) var(--ease-standard); }
  .seal.ok { background: var(--success-soft); }
  .seal > span { display: grid; }
  .ink-wrap { flex: 1 1 auto; min-width: 0; height: 88px; display: flex; align-items: flex-end; }
  .ink-wrap :global(svg) { width: 260px; }

  .kicker { display: flex; align-items: center; gap: var(--space-2); margin: var(--space-2) 0 0; color: var(--danger); }
  h1 { margin: 0; font: 400 var(--fs-3xl) / var(--lh-tight) var(--font-display); letter-spacing: var(--tracking-display); text-wrap: balance; }
  h1:focus-visible { box-shadow: none; }
  .lead { margin: 0; color: var(--text-muted); line-height: var(--lh-body); text-wrap: pretty; }

  /* the blocking checks: hairlines between them, the cross and the word carry the state, not the tint */
  .blockers { list-style: none; margin: var(--space-2) 0 0; padding: 0; border-top: 1px solid var(--border); }
  .blocker { display: grid; grid-template-columns: 28px minmax(0, 1fr); gap: var(--space-3); padding: var(--space-4) 0; border-bottom: 1px solid var(--border); }
  .glyph { display: grid; place-items: start center; padding-top: 2px; }
  .what { display: flex; flex-direction: column; gap: var(--space-2); min-width: 0; }
  .what b { font-size: var(--fs-md); font-weight: 600; }
  .verbatim { margin: 0; font: var(--fs-sm) / 1.5 var(--font-mono); color: var(--danger); white-space: pre-wrap; overflow-wrap: anywhere; }
  .fix { display: flex; flex-direction: column; gap: var(--space-1); margin: 0; font-size: var(--fs-sm); line-height: var(--lh-body); color: var(--text); }
  .fix .t-label { color: var(--text-faint); }

  .again { margin: 0; font-size: var(--fs-xs); color: var(--text-muted); }

  .others { border-bottom: 1px solid var(--border); padding-bottom: var(--space-2); }
  summary { display: flex; align-items: center; gap: var(--space-2); padding: var(--space-2) 0; list-style: none; cursor: pointer; font-size: var(--fs-sm); font-weight: 500; color: var(--text-muted); border-radius: var(--radius-sm); }
  summary::-webkit-details-marker { display: none; }
  summary:hover { color: var(--text); }
  summary:focus-visible { outline: none; box-shadow: var(--ring); }
  .count { margin-left: auto; font: var(--fs-2xs) var(--font-mono); color: var(--text-faint); }
  .chev { display: grid; }
  .chev svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-fast) var(--ease-out); }
  .others[open] .chev svg { transform: rotate(90deg); }
  .rows { list-style: none; margin: var(--space-2) 0 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-2); }
  .hints { margin: var(--space-3) 0 0; padding-left: var(--space-4); display: flex; flex-direction: column; gap: var(--space-1); font-size: var(--fs-xs); line-height: 1.5; color: var(--text-muted); }
  .hints b { color: var(--text); font-weight: 600; }

  .actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); margin-top: var(--space-2); }
  .end { margin-left: auto; }
  button { display: inline-flex; align-items: center; justify-content: center; gap: var(--space-2); height: var(--control-h); border-radius: var(--radius-sm); font-size: var(--fs-sm); font-weight: 500; cursor: pointer; white-space: nowrap; }
  .primary { padding: 0 var(--space-5); background: var(--text); color: var(--text-inverse); border: 0; box-shadow: var(--shadow-1); }
  .primary:hover:not(:disabled) { background: color-mix(in srgb, var(--text) 86%, var(--accent)); }
  .ghost { padding: 0 var(--space-4); background: none; border: 1px solid var(--border-strong); color: var(--text-muted); }
  .ghost:hover:not(:disabled) { color: var(--text); border-color: var(--text-faint); }
  button:disabled { opacity: 0.5; cursor: default; }
  button[aria-busy="true"] { opacity: 1; cursor: progress; }
  button:focus-visible { box-shadow: var(--ring); }
  .arrow { display: inline-block; transition: transform var(--dur-fast) var(--ease-out); }
  button:hover:not(:disabled) .arrow { transform: translateX(3px); }
  .spin { display: inline-grid; }
  .primary .spin :global(.mark) { color: inherit; }

  .manual { display: flex; flex-direction: column; gap: var(--space-2); font-size: var(--fs-xs); color: var(--text-muted); }
  textarea { width: 100%; padding: var(--space-3); resize: vertical; background: var(--surface-sunken); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); color: var(--text); font: var(--fs-xs) / 1.5 var(--font-mono); outline: none; }
  textarea:focus-visible { border-color: var(--accent-strong); box-shadow: var(--ring); }

  .sr-only { position: absolute; width: 1px; height: 1px; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

  @media (max-width: 560px) {
    .critical.full { padding: var(--space-5) var(--space-4); }
    .seal { width: 64px; height: 64px; }
    .seal :global(svg) { width: 44px; height: 44px; }
    .ink-wrap { height: 64px; }
    .ink-wrap :global(svg) { width: 180px; }
    .actions .end { margin-left: 0; }
  }
</style>
