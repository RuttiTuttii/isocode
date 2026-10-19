<script lang="ts">
  // model picker: a chip that opens an upward menu. the menu stays in the DOM so open and close can animate
  import { models, type ModelInfo } from "../../lib/models";

  let { model = $bindable("opus-5-5") }: { model?: string } = $props();

  let open = $state(false);
  let root = $state<HTMLDivElement>();
  const current = $derived(models.find((m) => m.id === model) ?? models[0]!);

  function pick(item: ModelInfo) {
    model = item.id;
    open = false;
  }
</script>

<svelte:window
  onpointerdown={(e) => {
    if (open && root && !root.contains(e.target as Node)) open = false;
  }}
  onkeydown={(e) => {
    if (e.key === "Escape") open = false;
  }}
/>

<div class="wrap" bind:this={root}>
  <button class="chip m-press" onclick={() => (open = !open)} aria-haspopup="listbox" aria-expanded={open}>
    <b>{current.name}</b>
    {#if current.local}<em class="local">локально</em>{/if}
    <svg class="chev" class:open viewBox="0 0 16 16" aria-hidden="true"><path d="M4 6l4 4 4-4" /></svg>
  </button>
  <div class="menu" class:open role="listbox" inert={!open}>
    <p class="t-label">модель</p>
    {#each models as item, i (item.id)}
      <button class="item" class:on={item.id === model} role="option" aria-selected={item.id === model} style="--i:{i}" onclick={() => pick(item)}>
        <span class="copy"><b>{item.name}</b><small>{item.blurb}</small></span>
        <span class="side">
          {#if item.local}<em>локально</em>{/if}
          <span class="win t-num">{item.window >= 1_000_000 ? "1M" : `${item.window / 1000}K`}</span>
          <svg class="tick" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7" /></svg>
        </span>
      </button>
    {/each}
  </div>
</div>

<style>
  .wrap { position: relative; }
  .chip { display: inline-flex; align-items: center; gap: 6px; height: 28px; padding: 0 var(--space-2) 0 var(--space-3); background: none; border: 1px solid var(--border); border-radius: var(--radius-pill); color: var(--text); font-size: var(--fs-xs); cursor: pointer; transition: border-color var(--dur-fast) var(--ease-standard), background-color var(--dur-fast) var(--ease-standard); }
  .chip:hover { border-color: var(--accent); background: var(--surface-sunken); }
  .chip b { font-weight: 500; }
  .local { font-style: normal; font-size: var(--fs-2xs); padding: 0 6px; border-radius: var(--radius-pill); background: var(--success-soft); color: var(--success); }
  .chev { width: 14px; height: 14px; fill: none; stroke: var(--text-muted); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-base) var(--ease-out); }
  .chev.open { transform: rotate(180deg); }

  .menu { position: absolute; left: 0; bottom: calc(100% + 8px); width: 300px; padding: var(--space-2); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-3); z-index: var(--z-popover); opacity: 0; visibility: hidden; transform: translateY(8px) scale(0.96); transform-origin: bottom left; transition: opacity var(--dur-fast) var(--ease-standard), transform var(--dur-base) var(--ease-out), visibility 0s linear var(--dur-base); }
  .menu.open { opacity: 1; visibility: visible; transform: none; transition-delay: 0s; }
  .menu .t-label { margin: var(--space-2) var(--space-3) var(--space-2); }
  .item { width: 100%; display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); padding: var(--space-2) var(--space-3); background: none; border: 0; border-radius: var(--radius-md); text-align: left; cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard); }
  .menu.open .item { animation: m-rise var(--dur-base) var(--ease-out) both; animation-delay: calc(var(--i) * 30ms); }
  .item:hover { background: var(--surface-sunken); }
  .item.on { background: var(--accent-soft); }
  .copy { display: flex; flex-direction: column; min-width: 0; }
  .copy b { font-size: var(--fs-sm); font-weight: 600; }
  .copy small { color: var(--text-muted); font-size: var(--fs-xs); }
  .side { display: flex; align-items: center; gap: var(--space-2); flex: none; color: var(--text-muted); font-size: var(--fs-2xs); }
  .side em { font-style: normal; padding: 1px 6px; border-radius: var(--radius-pill); background: var(--success-soft); color: var(--success); }
  .tick { width: 14px; height: 14px; fill: none; stroke: var(--accent-text); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; transform: scale(0); transition: transform var(--dur-base) var(--ease-spring); }
  .item.on .tick { transform: scale(1); }
</style>
