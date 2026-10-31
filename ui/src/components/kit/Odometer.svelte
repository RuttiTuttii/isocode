<script lang="ts">
  // a number that counts to its new value (tween on animation frames, --dur-slower), never swaps in place.
  // the first value shows as is; tabular digits keep the width steady while it counts
  import { untrack } from "svelte";
  import { fmtInt } from "./format";
  import { tween } from "./motion";

  interface Props {
    value: number;
    from?: number; // count up (or down) from this on mount instead of showing value at once
    format?: (n: number) => string;
    dur?: string;
  }
  let { value, from, format = fmtInt, dur = "--dur-slower" }: Props = $props();

  let shown = $state(untrack(() => from ?? value));

  $effect(() => {
    const to = value;
    const from = untrack(() => shown);
    return tween(from, to, (v) => (shown = v), dur);
  });
</script>

<span class="odo"><span aria-hidden="true">{format(shown)}</span><span class="k-sr">{format(value)}</span></span>

<style>
  .odo { font-variant-numeric: tabular-nums; white-space: nowrap; }
</style>
