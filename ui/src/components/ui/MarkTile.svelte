<script lang="ts">
  // the mark inside a rounded frame. the frame gives the slash a stable silhouette, its border tints with the status
  import AgentMark from "./AgentMark.svelte";
  import type { MarkState } from "../../lib/marks";

  let { state, size = 40 }: { state: MarkState; size?: number } = $props();
</script>

<span class="tile t-{state}" style="--size:{size}px">
  <AgentMark {state} size={Math.round(size * 0.68)} />
</span>

<style>
  .tile { --mk: var(--mark-accent); display: inline-grid; place-items: center; width: var(--size); height: var(--size); flex: none; background: var(--surface-raised); border: 1px solid color-mix(in srgb, var(--mk) 35%, var(--border)); border-radius: calc(var(--size) * 0.3); box-shadow: var(--shadow-1); transition: border-color var(--dur-slow) var(--ease-standard), box-shadow var(--dur-slow) var(--ease-standard); }
  .t-done, .t-merging { --mk: var(--mark-ok); }
  .t-error { --mk: var(--mark-err); }
  .t-waiting { --mk: var(--mark-warn); }
  .t-reviewing { --mk: var(--mark-info); }
  .t-done, .t-error, .t-waiting { box-shadow: var(--shadow-1), 0 0 0 3px color-mix(in srgb, var(--mk) 14%, transparent); }
</style>
