<script lang="ts">
  // one wheel of an analog counter. the strip holds 0-9 three times so the wheel can keep turning
  // in one direction through the 9 -> 0 carry, then silently rewinds by a full turn
  import { onMount, untrack } from "svelte";

  let { digit, dir = 1, delay = 0 }: { digit: number; dir?: 1 | -1; delay?: number } = $props();

  const strip = Array.from({ length: 30 }, (_, i) => i % 10);
  let idx = $state(10);
  let snap = $state(true);
  let ready = $state(false);
  let current = 0;

  function go(next: number) {
    const forward = (next - current + 10) % 10;
    const steps = dir === 1 ? forward : -((10 - forward) % 10);
    if (steps === 0) return;
    idx += steps;
    current = next;
  }

  // mount at zero, then spin up to the real digit
  onMount(() => {
    requestAnimationFrame(() => {
      snap = false;
      ready = true;
    });
  });

  $effect(() => {
    const next = digit;
    if (ready) untrack(() => go(next));
  });

  function settled() {
    if (idx >= 10 && idx < 20) return;
    snap = true;
    idx = 10 + (((idx % 10) + 10) % 10);
    requestAnimationFrame(() => (snap = false));
  }
</script>

<span class="digit" style="--delay:{delay}ms" aria-hidden="true">
  <span class="strip" class:snap style="transform: translateY(calc({idx} * var(--odo-h) * -1))" ontransitionend={settled}>
    {#each strip as n, i (i)}<span>{n}</span>{/each}
  </span>
</span>

<style>
  .digit { display: inline-block; height: var(--odo-h); width: 0.62em; overflow: hidden; -webkit-mask-image: linear-gradient(transparent, #000 26%, #000 74%, transparent); mask-image: linear-gradient(transparent, #000 26%, #000 74%, transparent); }
  .strip { display: flex; flex-direction: column; transition: transform calc(var(--dur-slower) * 1.4) cubic-bezier(0.2, 1.15, 0.35, 1) var(--delay); will-change: transform; }
  .strip.snap { transition: none; }
  .strip span { height: var(--odo-h); line-height: var(--odo-h); text-align: center; }
</style>
