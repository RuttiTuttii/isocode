<script lang="ts">
  // calm empty state: a drawn icon in a tile, a serif line, one sentence, maybe one action
  import type { Snippet } from "svelte";
  import Icon from "./Icon.svelte";
  import type { IconName } from "./icons";

  interface Props {
    icon?: IconName;
    title: string;
    text?: string;
    compact?: boolean;
    action?: Snippet;
  }
  let { icon = "spark", title, text, compact = false, action }: Props = $props();
</script>

<div class="empty" class:compact>
  <span class="x-tile m-pop"><Icon name={icon} size={compact ? 16 : 20} ink /></span>
  <p class="title m-rise" style:--i={1}>{title}</p>
  {#if text}<p class="text m-rise" style:--i={2}>{text}</p>{/if}
  {#if action}<div class="act m-rise" style:--i={3}>{@render action()}</div>{/if}
</div>

<style>
  .empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-7) var(--space-5);
    text-align: center;
  }
  .compact { padding: var(--space-5) var(--space-4); }
  .x-tile {
    display: grid;
    place-items: center;
    width: 44px;
    height: 44px;
    margin-bottom: var(--space-2);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface-raised);
    color: var(--accent-text);
  }
  .compact .x-tile { width: 34px; height: 34px; margin-bottom: var(--space-1); }
  .title {
    margin: 0;
    font: 400 var(--fs-lg) / var(--lh-snug) var(--font-display);
    letter-spacing: var(--tracking-tight);
  }
  .compact .title { font-size: var(--fs-md); }
  .text { margin: 0; max-width: 42ch; color: var(--text-muted); font-size: var(--fs-sm); line-height: var(--lh-body); text-wrap: pretty; }
  .act { margin-top: var(--space-3); }
</style>
