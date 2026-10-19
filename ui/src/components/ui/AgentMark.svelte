<script lang="ts" module>
  export type { MarkState } from "../../lib/marks";
</script>

<script lang="ts">
  // the agent's living logo. the animation set is chosen in preferences (or forced with `set`), each state can come
  // from a different set. at 20px and below the glyphs switch to their calm small-size variant
  import { preferences } from "../../lib/theme.svelte";
  import type { MarkSetId, MarkState } from "../../lib/marks";
  import Spark from "./marks/Spark.svelte";
  import Ink from "./marks/Ink.svelte";
  import Iso from "./marks/Iso.svelte";
  import Origami from "./marks/Origami.svelte";
  import Flock from "./marks/Flock.svelte";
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
  {#if id === "ink"}<Ink {state} {sm} />
  {:else if id === "iso"}<Iso {state} {sm} />
  {:else if id === "origami"}<Origami {state} {sm} />
  {:else if id === "flock"}<Flock {state} {sm} />
  {:else if id === "slash"}<Slash {state} {sm} />
  {:else}<Spark {state} {sm} />{/if}
</span>

<style>
  .mark { display: inline-grid; place-items: center; flex: none; color: var(--accent-strong); transition: color var(--dur-base) var(--ease-standard); }
  .s-done { color: var(--success); }
  .s-error { color: var(--danger); }
  .s-waiting { color: var(--warning); }
  .s-reviewing { color: var(--info); }
  .s-merging { color: var(--success); }
</style>
