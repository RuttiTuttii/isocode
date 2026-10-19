<script lang="ts" module>
  export type { MarkState } from "../../lib/marks";
</script>

<script lang="ts">
  // the agent's living logo: the slash from the wordmark, one glyph family for all nine statuses.
  // at 20px and below the glyphs switch to a calmer, heavier small-size variant
  import type { MarkState } from "../../lib/marks";
  import Slash from "./marks/Slash.svelte";

  interface Props {
    state?: MarkState;
    size?: number;
    label?: string;
    // calm static pose for dense lists where nothing should move
    still?: boolean;
  }

  let { state = "idle", size = 32, label = "", still = false }: Props = $props();
</script>

<span class="mark s-{state}" style="width:{size}px;height:{size}px" role="img" aria-label={label || state}>
  <Slash {state} sm={size <= 20} {still} />
</span>

<style>
  .mark { display: inline-grid; place-items: center; flex: none; color: var(--mark-accent); transition: color var(--dur-base) var(--ease-standard); }
  .s-done, .s-merging { color: var(--mark-ok); }
  .s-error { color: var(--mark-err); }
  .s-waiting { color: var(--mark-warn); }
  .s-reviewing { color: var(--mark-info); }
</style>
