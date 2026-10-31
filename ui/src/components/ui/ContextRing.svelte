<script lang="ts">
  // how full the model's context window is. the ring fills smoothly and shifts pastel -> amber -> red
  let { used, size: windowSize, notip = false }: { used: number; size: number; notip?: boolean } = $props();

  const R = 8.5;
  const C = 2 * Math.PI * R;
  const pct = $derived(Math.min(1, used / windowSize));
  const tone = $derived(pct > 0.9 ? "hot" : pct > 0.7 ? "warm" : "calm");
  const fmt = (n: number) => n.toLocaleString("ru-RU");
</script>

<button type="button" class="ctx {tone}" aria-label="контекст заполнен на {Math.round(pct * 100)}%">
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <circle class="track" cx="12" cy="12" r={R} />
    <circle class="fillring" cx="12" cy="12" r={R} stroke-dasharray={C} stroke-dashoffset={C * (1 - pct)} />
  </svg>
  <b class="t-num">{Math.round(pct * 100)}%</b>
  {#if !notip}
  <span class="tip">
    <strong>Контекст</strong>
    <span>{fmt(Math.round(used))} из {fmt(windowSize)} токенов</span>
    <small>{pct > 0.9 ? "почти заполнен, история будет сжата" : pct > 0.7 ? "скоро потребуется сжатие истории" : "места достаточно"}</small>
  </span>
  {/if}
</button>

<style>
  .ctx { --c: var(--mark-ok); position: relative; display: inline-flex; align-items: center; gap: 6px; padding: 3px 8px 3px 4px; border: 0; background: none; border-radius: var(--radius-pill); color: var(--text-muted); font-size: var(--fs-xs); cursor: default; transition: background-color var(--dur-fast) var(--ease-standard); }
  .ctx:hover, .ctx:focus-visible { background: var(--surface-sunken); }
  .ctx.warm { --c: var(--mark-warn); }
  .ctx.hot { --c: var(--mark-err); }
  svg { width: 22px; height: 22px; transform: rotate(-90deg); fill: none; stroke-width: 3; }
  .track { stroke: var(--border); }
  .fillring { stroke: var(--c); stroke-linecap: round; transition: stroke-dashoffset var(--dur-slower) var(--ease-out), stroke var(--dur-slow) var(--ease-standard); }
  b { font-weight: 500; min-width: 2.4em; }
  .tip { position: absolute; right: 0; bottom: calc(100% + 8px); display: flex; flex-direction: column; gap: 2px; width: max-content; max-width: 230px; padding: var(--space-3) var(--space-4); background: var(--text); color: var(--text-inverse); border-radius: var(--radius-md); box-shadow: var(--shadow-3); opacity: 0; transform: translateY(4px) scale(0.97); transform-origin: bottom right; pointer-events: none; transition: opacity var(--dur-fast) var(--ease-standard), transform var(--dur-base) var(--ease-out); z-index: var(--z-popover); }
  .tip small { opacity: 0.7; }
  .ctx:hover .tip, .ctx:focus-visible .tip { opacity: 1; transform: none; }
</style>
