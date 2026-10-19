<script lang="ts" module>
  export type { MarkState } from "../../lib/marks";
</script>

<script lang="ts">
  // the agent's living logo. the animation set is chosen in preferences (or forced with `set`), each state can come
  // from a different set. at 20px and below the glyphs switch to their calm small-size variant
  import { preferences } from "../../lib/theme.svelte";
  import type { MarkSetId, MarkState } from "../../lib/marks";
  import Origami from "./marks/Origami.svelte";
  import Slash from "./marks/Slash.svelte";

  interface Props {
    state?: MarkState;
    size?: number;
    label?: string;
    set?: MarkSetId;
  }

  let { state = "idle", size = 32, label = "", set }: Props = $props();

  const id = $derived(set ?? preferences.markFor(state));
  const sm = $derived(size <= 20);
</script>

<span class="mark s-{state}" style="width:{size}px;height:{size}px" role="img" aria-label={label || state}>
  {#if id === "slash"}<Slash {state} {sm} />
  {:else}<Origami {state} {sm} />{/if}
</span>

<style>
  .mark { display: inline-grid; place-items: center; flex: none; color: var(--mark-accent); transition: color var(--dur-base) var(--ease-standard); }
  .s-done { color: var(--mark-ok); }
  .s-error { color: var(--mark-err); }
  .s-waiting { color: var(--mark-warn); }
  .s-reviewing { color: var(--mark-info); }
  .s-merging { color: var(--mark-ok); }
</style>
