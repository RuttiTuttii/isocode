<script lang="ts">
  // a number as rolling digit columns: each digit is a column 0-9 shifted with transform, lower digits land later.
  // fromZero: the columns sit at zero for two frames, then roll to the value (the quota just issued)
  import { onMount, untrack } from "svelte";
  import { formatTokens } from "../../lib/guest";

  let { value, fromZero = false }: { value: number; fromZero?: boolean } = $props();

  let live = $state(untrack(() => !fromZero));
  onMount(() => {
    if (live) return;
    requestAnimationFrame(() => requestAnimationFrame(() => (live = true)));
  });

  const text = $derived(formatTokens(value));
  const cells = $derived.by(() => {
    let n = 0;
    return [...text].map((ch) => (/\d/.test(ch) ? { digit: Number(ch), rank: n++ } : { digit: -1, rank: -1 }));
  });
</script>

<span class="odo" role="img" aria-label="{text} токенов">
  {#each cells as cell, k (k)}
    {#if cell.digit >= 0}
      <span class="d" aria-hidden="true">
        <span class="col" style="transform: translateY(-{live ? cell.digit * 10 : 0}%); transition-delay: calc({cell.rank} * var(--stagger))">
          {#each [0, 1, 2, 3, 4, 5, 6, 7, 8, 9] as n (n)}<span>{n}</span>{/each}
        </span>
      </span>
    {:else}
      <span class="sep" aria-hidden="true"></span>
    {/if}
  {/each}
</span>

<style>
  .odo { display: inline-flex; font-variant-numeric: tabular-nums; }
  .d { display: inline-block; height: 1em; overflow: hidden; line-height: 1; }
  .col { display: flex; flex-direction: column; transition: transform var(--dur-slower) var(--ease-out); }
  .col span { height: 1em; line-height: 1; }
  .sep { display: inline-block; width: 0.28em; }
</style>
