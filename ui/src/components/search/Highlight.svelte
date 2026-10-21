<script lang="ts">
  // text with the matched parts in <mark>. the segments are built from ranges, never from html
  import { highlight, type Range } from "../../lib/search";

  let { text, ranges, from = 0, to = text.length }: { text: string; ranges: Range[]; from?: number; to?: number } = $props();
  const parts = $derived(highlight(text, ranges, from, to));
</script>

{#each parts as part, i (i)}{#if part.hit}<mark>{part.text}</mark>{:else}{part.text}{/if}{/each}

<style>
  mark { background: var(--accent-soft); color: var(--text); font-weight: 600; border-radius: 2px; box-shadow: inset 0 -2px 0 var(--accent); padding: 0 1px; }
  :global([aria-selected="true"]) mark { background: var(--surface-raised); }
</style>
