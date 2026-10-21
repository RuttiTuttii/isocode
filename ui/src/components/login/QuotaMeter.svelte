<script lang="ts">
  // the quota of a guest: a ring for the whole quota, a rolling number for what is left, a bar for today.
  // the ring and the bar are meters with a spoken value; level shows in a glyph and a word, never in color alone
  import { onMount, untrack } from "svelte";
  import { dayFraction, dayTotal, formatTokens, quotaLevel, quotaPct, resetLine, type GuestQuota } from "../../lib/guest";
  import Odometer from "./Odometer.svelte";

  let { quota, fromZero = false, now }: { quota: GuestQuota; fromZero?: boolean; now: number } = $props();

  // fromZero: ring and bar start empty and fill on the next frames
  let live = $state(untrack(() => !fromZero));
  onMount(() => {
    if (live) return;
    requestAnimationFrame(() => requestAnimationFrame(() => (live = true)));
  });

  const pct = $derived(quotaPct(quota));
  const level = $derived(quotaLevel(quota));
  const levelText = $derived(level === "empty" ? "○ ничего не осталось" : level === "low" ? "◔ осталось мало" : "осталось");
  const hasDay = $derived(quota.day_remaining !== null);
  const day = $derived(quota.day_remaining ?? 0);
  const dayMax = $derived(dayTotal(quota));
</script>

<div class="quota" data-level={level}>
  <div class="ring" role="meter" aria-label="осталось от всей гостевой квоты" aria-valuemin="0" aria-valuemax="100" aria-valuenow={pct} aria-valuetext="{pct}%, {formatTokens(quota.remaining)} из {formatTokens(quota.total)} токенов">
    <svg viewBox="0 0 36 36" aria-hidden="true">
      <circle class="track" cx="18" cy="18" r="15.9" />
      <circle class="fill" cx="18" cy="18" r="15.9" pathLength="100" style="stroke-dashoffset: {live ? 100 - pct : 100}; visibility: {pct ? 'visible' : 'hidden'}" />
      <circle class="ticks" cx="18" cy="18" r="15.9" pathLength="100" />
    </svg>
    <div class="ring-c" aria-hidden="true"><b>{live ? pct : 0}%</b><small>всего</small></div>
  </div>
  <div class="main">
    <span class="level">{levelText}</span>
    <div class="big">
      <span class="num-big"><Odometer value={quota.remaining} {fromZero} /></span>
      <span class="of">из <span class="tab">{formatTokens(quota.total)}</span> токенов</span>
    </div>
    {#if hasDay}
      <div class="day">
        <div class="day-row"><span>сегодня</span><span>ещё <b>{formatTokens(day)}</b> из <span class="tab">{formatTokens(dayMax)}</span></span></div>
        <div class="bar" data-level={day === 0 ? "empty" : "ok"} role="meter" aria-label="осталось на сегодня" aria-valuemin="0" aria-valuemax={dayMax} aria-valuenow={day} aria-valuetext="сегодня ещё {formatTokens(day)} из {formatTokens(dayMax)}">
          <i style="--v: {live ? dayFraction(quota) : 0}"></i>
        </div>
        <span class="reset">{resetLine(quota, now)}</span>
      </div>
    {:else}
      <span class="reset">{resetLine(quota, now)}</span>
    {/if}
  </div>
</div>

<style>
  .quota { margin-top: var(--space-5); padding: var(--space-4); display: grid; grid-template-columns: auto 1fr; gap: var(--space-5); align-items: center; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); }
  .ring { position: relative; width: var(--quota-ring); height: var(--quota-ring); }
  .ring svg { width: 100%; height: 100%; transform: rotate(-90deg); }
  .ring circle { fill: none; stroke-width: var(--quota-ring-stroke); }
  .track { stroke: var(--surface-sunken); }
  .fill { stroke: var(--accent); stroke-linecap: round; stroke-dasharray: 100 100; transition: stroke-dashoffset var(--dur-slower) var(--ease-out), stroke var(--dur-base) var(--ease-standard); }
  .ticks { stroke: var(--surface-raised); stroke-dasharray: 0.4 24.6; }
  .ring-c { position: absolute; inset: 0; display: grid; place-content: center; text-align: center; }
  .ring-c b { font: 400 var(--fs-xl) / 1 var(--font-display); font-variant-numeric: tabular-nums; }
  .ring-c small { font-size: var(--fs-2xs); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); }
  .main { display: grid; gap: var(--space-1); min-width: 0; }
  .big { display: flex; align-items: baseline; flex-wrap: wrap; gap: 0 var(--space-2); }
  .num-big { font: 400 var(--fs-2xl) / 1 var(--font-display); letter-spacing: var(--tracking-tight); }
  .of { color: var(--text-muted); font-size: var(--fs-sm); }
  .tab { font-variant-numeric: tabular-nums; }
  .level { display: inline-flex; align-items: center; gap: var(--space-1); font-size: var(--fs-2xs); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); }
  .day { margin-top: var(--space-3); display: grid; gap: var(--space-1); }
  .day-row { display: flex; justify-content: space-between; gap: var(--space-3); font-size: var(--fs-xs); color: var(--text-muted); }
  .day-row b { color: var(--text); font-weight: 600; font-variant-numeric: tabular-nums; }
  .bar { position: relative; height: var(--space-2); border-radius: var(--radius-pill); background: var(--surface-sunken); overflow: hidden; }
  .bar[data-level="empty"] { outline: 1px dashed var(--border-strong); outline-offset: 1px; }
  .bar i { position: absolute; inset: 0; background: var(--accent); border-radius: inherit; transform-origin: left center; transform: scaleX(var(--v, 0)); transition: transform var(--dur-slower) var(--ease-out), background-color var(--dur-base) var(--ease-standard); }
  .reset { font-size: var(--fs-xs); color: var(--text-muted); }
  .quota[data-level="low"] .fill { stroke: var(--warning); }
  .quota[data-level="low"] .bar i { background: var(--warning); }
  .quota[data-level="low"] .level { color: var(--warning); }
  .quota[data-level="empty"] .level { color: var(--danger); }
  @media (max-width: 440px) { .quota { grid-template-columns: 1fr; justify-items: center; } .main { justify-self: stretch; } }
</style>
