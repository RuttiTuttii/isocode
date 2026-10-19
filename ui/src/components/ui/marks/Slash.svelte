<script lang="ts">
  // the slash from the isocode/ wordmark, drawn as a pen. every glyph fits the same ~20px ink box so no
  // status looks bigger than another. changing status plays a short exit/enter (turn + scale), then the loop starts
  import type { MarkState } from "../../../lib/marks";

  let { state, sm = false, still = false }: { state: MarkState; sm?: boolean; still?: boolean } = $props();

  const calm = () =>
    typeof window !== "undefined" &&
    (window.matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.dataset.motion === "off");

  // old glyph turns away and shrinks quickly, new one springs in from the opposite side
  function leave(_: Element) {
    return { duration: calm() ? 0 : 170, css: (t: number, u: number) => `transform: rotate(${u * 40}deg) scale(${0.75 + 0.25 * t}); opacity: ${t}` };
  }
  function enter(_: Element) {
    const spring = (t: number) => 1 - Math.pow(1 - t, 3) * Math.cos(t * Math.PI * 1.5);
    return { duration: calm() ? 0 : 420, delay: calm() ? 0 : 120, easing: spring, css: (t: number, u: number) => `transform: rotate(${u * -40}deg) scale(${0.7 + 0.3 * t}); opacity: ${Math.min(1, t * 2.5)}` };
  }
</script>

<span class="stack">
  {#key state}
    <svg viewBox="0 0 32 32" class="glyph slash st-{state}" class:sm class:still in:enter out:leave>
      {#if state === "idle"}
        <line class="sway" x1="10.5" y1="26" x2="21.5" y2="6" />
      {:else if state === "thinking"}
        <line class="spin" x1="10.5" y1="26" x2="21.5" y2="6" />
      {:else if state === "reading"}
        <line class="dim" x1="4" y1="16" x2="9" y2="16" /><line class="dim" x1="12" y1="16" x2="17" y2="16" /><line class="dim" x1="20" y1="16" x2="28" y2="16" />
        <line class="skim" x1="3" y1="22" x2="7.5" y2="10" />
      {:else if state === "running"}
        <path d="M9 9.5l7 6.5-7 6.5" />
        <line class="under" x1="18" y1="23" x2="25.5" y2="23" />
      {:else if state === "reviewing"}
        {#each [9, 16, 23] as y (y)}<line class="dim" x1="12" y1={y} x2="27" y2={y} />{/each}
        <line class="note" x1="4" y1="13" x2="8.5" y2="5" />
      {:else if state === "calling"}
        <line x1="8" y1="25" x2="16" y2="7" />
        <circle class="ping fill" cx="21" cy="16" r="2.4" />
        <path class="dim" d="M27 10.5q3.5 5.5 0 11" />
      {:else if state === "merging"}
        <line class="m-a" x1="10.5" y1="26" x2="21.5" y2="6" />
        <line class="m-b" x1="10.5" y1="26" x2="21.5" y2="6" />
      {:else if state === "waiting"}
        <line class="blink" x1="10.5" y1="26" x2="21.5" y2="6" />
      {:else if state === "done"}
        <line class="short" x1="13" y1="23" x2="7" y2="17" />
        <line x1="13" y1="23" x2="25" y2="8" />
      {:else if state === "error"}
        <g class="nod">
          <line x1="8" y1="8" x2="24" y2="24" />
          <line class="cross" x1="24" y1="8" x2="8" y2="24" />
        </g>
      {/if}
    </svg>
  {/key}
</span>

<style>
  .stack { display: grid; width: 100%; height: 100%; }
  .stack > :global(svg) { grid-area: 1 / 1; }
  .slash { stroke-width: 3; }
  .slash.sm { stroke-width: 3.4; }
  .dim { opacity: 0.5; stroke-width: 2.4; }

  .sway { animation: sway 4s var(--ease-in-out) infinite; }
  @keyframes sway { 0%, 100% { transform: rotate(-4deg); } 50% { transform: rotate(4deg); } }

  /* a slash turned by 180deg is the same slash, so four 45deg steps loop without a seam */
  .spin { animation: spin 3.2s cubic-bezier(0.5, 0, 0.1, 1) infinite; }
  @keyframes spin { 0%, 18% { transform: rotate(0); } 25%, 43% { transform: rotate(45deg); } 50%, 68% { transform: rotate(90deg); } 75%, 93% { transform: rotate(135deg); } 100% { transform: rotate(180deg); } }

  .skim { animation: skim 2.4s var(--ease-in-out) infinite alternate; }
  @keyframes skim { from { transform: translateX(0); } to { transform: translateX(21px); } }

  .under { transform-origin: 18px 23px; animation: under 2.4s var(--ease-in-out) infinite; }
  @keyframes under { 0% { transform: scaleX(0.3); } 66%, 82% { transform: scaleX(1); } 100% { transform: scaleX(0.3); } }

  .ping { animation: ping 1.5s var(--ease-in-out) infinite; }
  @keyframes ping { 0%, 100% { transform: translateX(0) scale(1); } 50% { transform: translateX(4px) scale(0.7); } }

  .note { animation: note 2.4s cubic-bezier(0.5, 0, 0.1, 1) infinite; }
  @keyframes note { 0%, 20% { transform: translateY(0); } 33%, 53% { transform: translateY(7px); } 66%, 86% { transform: translateY(14px); } 100% { transform: translateY(0); } }

  /* merging: two slashes close into one and open again, a full loop with only a short hold when joined */
  .m-a { animation: merge-a 2.2s cubic-bezier(0.6, 0, 0.3, 1) infinite; }
  .m-b { animation: merge-b 2.2s cubic-bezier(0.6, 0, 0.3, 1) infinite; }
  @keyframes merge-a { 0%, 100% { transform: translateX(-6px); } 42%, 58% { transform: translateX(0); } }
  @keyframes merge-b { 0%, 100% { transform: translateX(6px); } 42%, 58% { transform: translateX(0); } }

  /* the slash is the cursor of a line that waits for input: it fades in and out like a caret */
  .blink { animation: blink 1.3s var(--ease-in-out) infinite; }
  @keyframes blink { 0%, 40% { opacity: 1; } 60%, 90% { opacity: 0.1; } 100% { opacity: 1; } }

  /* done: the short leg starts folded along the long one and swings open around the shared vertex */
  .short { transform-origin: 13px 23px; animation: unfold 0.9s cubic-bezier(0.5, 0, 0.1, 1) 0.2s both; }
  @keyframes unfold { from { transform: rotate(83.7deg); } 75% { transform: rotate(-3deg); } to { transform: rotate(0); } }

  /* error: the second stroke starts on top of the first and swings 90deg into a square cross, then one nod */
  .cross { animation: cross 0.6s cubic-bezier(0.5, 0, 0.1, 1) 0.2s both; }
  @keyframes cross { from { transform: rotate(-90deg); } to { transform: rotate(0); } }
  .nod { animation: nod 0.45s var(--ease-out) 0.8s both; }
  @keyframes nod { 40% { transform: rotate(-7deg); } }
  .slash.sm .nod { animation: none; }
</style>
