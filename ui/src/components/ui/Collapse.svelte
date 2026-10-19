<script lang="ts">
  // height-animated disclosure using the 0fr -> 1fr grid trick, no measuring needed
  import type { Snippet } from "svelte";

  interface Props {
    open: boolean;
    children: Snippet;
  }

  let { open, children }: Props = $props();
</script>

<div class="collapse" class:open>
  <div class="inner" inert={!open}>{@render children()}</div>
</div>

<style>
  .collapse { display: grid; grid-template-rows: 0fr; opacity: 0; transition: grid-template-rows var(--dur-slow) var(--ease-out), opacity var(--dur-base) var(--ease-standard); }
  .collapse.open { grid-template-rows: 1fr; opacity: 1; }
  .inner { min-height: 0; overflow: hidden; }
</style>
