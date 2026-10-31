<script lang="ts">
  // the settings card: raised surface, 1px border, rows inside are split by lines
  import type { Snippet } from "svelte";

  interface Props {
    flush?: boolean; // rows go edge to edge, no inner padding
    dashed?: boolean;
    children: Snippet;
  }
  let { flush = false, dashed = false, children }: Props = $props();
</script>

<div class="card" class:flush class:dashed>{@render children()}</div>

<style>
  .card {
    min-width: 0;
    padding: var(--space-4) var(--space-5);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface-raised);
  }
  .flush { padding: 0; overflow: hidden; }
  .dashed { border-style: dashed; background: transparent; }
</style>
