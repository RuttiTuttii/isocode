<script lang="ts">
  // analog-style number: every digit is a wheel that rolls to its new value, lower wheels land first
  import { untrack } from "svelte";
  import OdoDigit from "./OdoDigit.svelte";

  let { value, label = "" }: { value: number; label?: string } = $props();

  const text = $derived(Math.max(0, Math.round(value)).toLocaleString("ru-RU").replaceAll(" ", " "));
  const items = $derived(
    [...text].map((ch, i, all) => ({ ch, rank: all.length - 1 - i }))
  );

  let prev = untrack(() => value);
  let dir = $state<1 | -1>(1);
  $effect.pre(() => {
    const v = value;
    dir = v >= prev ? 1 : -1;
    prev = v;
  });
</script>

<span class="odo" role="img" aria-label="{label} {text}">
  {#each items as item (item.rank)}
    {#if /\d/.test(item.ch)}
      <OdoDigit digit={Number(item.ch)} {dir} delay={item.rank * 45} />
    {:else}
      <span class="sep" aria-hidden="true">{item.ch}</span>
    {/if}
  {/each}
</span>

<style>
  .odo { --odo-h: 1.3em; display: inline-flex; align-items: center; font-family: var(--font-mono); font-variant-numeric: tabular-nums; line-height: var(--odo-h); }
  .sep { width: 0.3em; text-align: center; }
</style>
