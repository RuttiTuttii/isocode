<script lang="ts" generics="T extends string">
  // tabs with a sliding underline. with a panel snippet the content crossfades: the old one leaves left, the new one comes from the right
  import type { Snippet } from "svelte";
  import { enter, glide, leave } from "./motion";
  import Odometer from "./Odometer.svelte";

  interface Tab {
    value: T;
    label: string;
    badge?: number | string;
  }
  interface Props {
    tabs: Tab[];
    value?: T;
    label: string;
    id?: string;
    onchange?: (value: T) => void;
    panel?: Snippet<[T]>;
  }
  let { tabs, value = $bindable(), label, id = "tabs", onchange, panel }: Props = $props();

  let bar: HTMLSpanElement | undefined = $state();
  let buttons: HTMLButtonElement[] = $state([]);
  let root: HTMLDivElement | undefined = $state();
  let placed = false;

  function place(animate: boolean) {
    const btn = buttons[tabs.findIndex((t) => t.value === value)];
    if (!bar || !btn) return;
    const from = animate && placed ? bar.getBoundingClientRect() : null;
    bar.style.left = `${btn.offsetLeft}px`;
    bar.style.width = `${btn.offsetWidth}px`;
    bar.style.opacity = "1";
    placed = true;
    glide(bar, from, "--ease-out");
  }

  $effect(() => {
    void value;
    place(true);
  });
  $effect(() => {
    if (!root) return;
    const ro = new ResizeObserver(() => place(false));
    ro.observe(root);
    return () => ro.disconnect();
  });

  function pick(v: T) {
    if (v === value) return;
    value = v;
    onchange?.(v);
  }

  function key(e: KeyboardEvent, i: number) {
    const step = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const n = (i + step + tabs.length) % tabs.length;
    const t = tabs[n];
    if (!t) return;
    buttons[n]?.focus();
    pick(t.value);
  }
</script>

<div class="tabs">
  <div bind:this={root} class="list" role="tablist" aria-label={label}>
    {#each tabs as t, i (t.value)}
      <button
        bind:this={buttons[i]}
        type="button"
        role="tab"
        class="tab"
        id="{id}-tab-{t.value}"
        aria-selected={t.value === value}
        aria-controls="{id}-panel"
        tabindex={t.value === value ? 0 : -1}
        onclick={() => pick(t.value)}
        onkeydown={(e) => key(e, i)}
      >
        {t.label}
        {#if t.badge !== undefined && t.badge !== 0}<span class="x-badge">{#if typeof t.badge === "number"}<Odometer value={t.badge} />{:else}{t.badge}{/if}</span>{/if}
      </button>
    {/each}
    <span bind:this={bar} class="bar" aria-hidden="true"></span>
  </div>
  {#if panel && value !== undefined}
    <div class="stage" id="{id}-panel" role="tabpanel" aria-labelledby="{id}-tab-{value}">
      {#key value}
        <div class="pane" in:enter={{ x: 8, dur: "--dur-base" }} out:leave={{ x: -8 }}>
          {@render panel(value)}
        </div>
      {/key}
    </div>
  {/if}
</div>

<style>
  .tabs { display: flex; flex-direction: column; min-width: 0; }
  .list {
    position: relative;
    display: flex;
    gap: var(--space-4);
    border-bottom: 1px solid var(--border);
  }
  .tab {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 36px;
    padding: 0;
    border: 0;
    background: transparent;
    color: var(--text-muted);
    font: 500 var(--fs-sm) / 1 var(--font-sans);
    white-space: nowrap;
    cursor: pointer;
    transition: color var(--dur-base) var(--ease-standard);
  }
  .tab:hover, .tab[aria-selected="true"] { color: var(--text); }
  .tab:focus-visible { box-shadow: var(--ring); }
  .x-badge {
    min-width: 18px;
    height: 18px;
    padding: 0 5px;
    border-radius: var(--radius-pill);
    background: var(--accent-soft);
    color: var(--accent-text);
    font: 600 var(--fs-2xs) / 18px var(--font-sans);
    font-variant-numeric: tabular-nums;
    text-align: center;
  }
  .bar {
    position: absolute;
    bottom: -1px;
    left: 0;
    height: 2px;
    border-radius: 2px;
    background: var(--text);
    transform-origin: left center;
    opacity: 0;
  }
  .stage { display: grid; min-width: 0; }
  .pane { grid-area: 1 / 1; min-width: 0; }
</style>
