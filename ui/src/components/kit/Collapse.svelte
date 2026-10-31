<script lang="ts">
  // height folds through grid rows 0fr -> 1fr; the content fades in a beat later. with a summary snippet
  // it draws its own header button with a turning chevron
  import type { Snippet } from "svelte";
  import Icon from "./Icon.svelte";

  interface Props {
    open?: boolean;
    summary?: Snippet;
    id?: string;
    ontoggle?: (open: boolean) => void;
    children: Snippet;
  }
  let { open = $bindable(false), summary, id = `c-${Math.random().toString(36).slice(2, 8)}`, ontoggle, children }: Props = $props();

  function toggle() {
    open = !open;
    ontoggle?.(open);
  }
</script>

{#if summary}
  <button type="button" class="sum" aria-expanded={open} aria-controls={id} onclick={toggle}>
    <span class="chev" class:open><Icon name="chevron-right" size={14} /></span>
    {@render summary()}
  </button>
{/if}
<div class="fold" class:open {id} inert={!open}>
  <div class="inner">{@render children()}</div>
</div>

<style>
  .fold {
    display: grid;
    grid-template-rows: 0fr;
    transition: grid-template-rows var(--dur-base) var(--ease-in);
  }
  .fold.open { grid-template-rows: 1fr; transition: grid-template-rows var(--dur-slow) var(--ease-out); }
  .inner {
    min-height: 0;
    overflow: hidden;
    opacity: 0;
    transform: translateY(-4px);
    transition: opacity var(--dur-fast) var(--ease-in), transform var(--dur-fast) var(--ease-in);
  }
  .open > .inner {
    opacity: 1;
    transform: none;
    transition: opacity var(--dur-base) var(--ease-out) var(--dur-instant), transform var(--dur-slow) var(--ease-out) var(--dur-instant);
  }
  .sum {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    width: 100%;
    min-width: 0;
    padding: 0;
    border: 0;
    background: transparent;
    color: inherit;
    font: inherit;
    text-align: left;
    cursor: pointer;
  }
  .sum:focus-visible { box-shadow: var(--ring); }
  .chev { display: inline-flex; color: var(--text-muted); transition: transform var(--dur-base) var(--ease-out); }
  .chev.open { transform: rotate(90deg); }
</style>
