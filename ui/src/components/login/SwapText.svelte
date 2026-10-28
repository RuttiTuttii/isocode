<script lang="ts">
  // a line of text that changes with a 3D flip, letter by letter: the old letters tip away and blur out one after another,
  // the new ones tip in from below (the textSwap3D of the reference, drawn with the web animations api).
  // at rest it is a plain text node (kerning, selection, screen readers); the letters exist only while they move.
  // reduced and off levels change the text at once
  import { tick, untrack } from "svelte";
  import { motionLevel, play, settle } from "../../lib/motion";

  let { text }: { text: string } = $props();

  let shown = $state(untrack(() => text));
  let split = $state(false);
  let box = $state<HTMLElement>();
  let token = 0;

  // words stay whole, so a line breaks between words and never inside one
  const words = $derived(shown.split(" ").map((w) => [...w]));

  const OUT: Keyframe[] = [
    { transform: "rotateX(0) skewY(0) translateY(0)", opacity: 1, filter: "blur(0)" },
    { transform: "rotateX(-90deg) skewY(10deg) translateY(-20px)", opacity: 0, filter: "blur(12px)" },
  ];
  const IN: Keyframe[] = [
    { transform: "rotateX(90deg) skewY(-10deg) translateY(20px)", opacity: 0, filter: "blur(12px)" },
    { transform: "rotateX(0) skewY(0) translateY(0)", opacity: 1, filter: "blur(0)" },
  ];
  // back.in(2) and back.out(2) as bezier curves
  const BACK_IN = "cubic-bezier(0.36, 0, 0.66, -0.6)";
  const BACK_OUT = "cubic-bezier(0.34, 1.7, 0.64, 1)";
  // the letters start one after another and the last one starts 300 ms after the first
  const spread = (i: number, n: number) => (n > 1 ? (i / (n - 1)) * 300 : 0);

  const letters = () => (box ? [...box.querySelectorAll<HTMLElement>(".ch")] : []);

  async function swap(next: string) {
    const mine = ++token;
    if (motionLevel() !== "full") {
      shown = next;
      return;
    }
    split = true;
    await tick();
    const old = letters();
    await Promise.all(old.map((el, i) => play(el, OUT, { duration: 500, delay: spread(i, old.length), easing: BACK_IN, fill: "forwards" })));
    // a newer swap took over: it owns the letters now
    if (mine !== token) return;
    shown = next;
    await tick();
    const fresh = letters();
    // unkeyed letters are reused by the next text: drop what the exit left on them
    fresh.forEach(settle);
    await Promise.all(fresh.map((el, i) => play(el, IN, { duration: 600, delay: spread(i, fresh.length), easing: BACK_OUT, fill: "backwards" })));
    if (mine === token) split = false;
  }

  $effect(() => {
    const next = text;
    untrack(() => {
      if (next !== shown) void swap(next);
    });
  });
</script>

<span class="swap" bind:this={box}>
  {#if split}
    <span class="sr">{shown}</span>
    <span class="letters" aria-hidden="true">{#each words as word, w (w)}{#if w > 0}{" "}{/if}<span class="word">{#each word as ch, c (c)}<span class="ch">{ch}</span>{/each}</span>{/each}</span>
  {:else}{shown}{/if}
</span>

<style>
  .swap { display: inline-block; perspective: 1000px; }
  .letters { display: inline; }
  .word { display: inline-block; white-space: nowrap; }
  .ch { display: inline-block; transform-origin: center bottom; }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
</style>
