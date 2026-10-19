<script lang="ts">
  // set "Изометрия": the sandbox as an isometric cube. ratchet physics: sharp start, hard stop, pause, 60 degree steps
  import type { MarkState } from "../AgentMark.svelte";

  let { state, sm = false }: { state: MarkState; sm?: boolean } = $props();

  const HEX = "M16 4L26.4 10V22L16 28L5.6 22V10Z";
  const TOP = "16,4 26.4,10 16,16 5.6,10";
  const LEFT = "5.6,10 16,16 16,28 5.6,22";
  const RIGHT = "26.4,10 16,16 16,28 26.4,22";
</script>

{#key state}
  <svg viewBox="0 0 32 32" class="glyph st-{state}" class:sm>
    {#if state === "idle" || state === "thinking"}
      <path d={HEX} />
      <path class="y" d="M16 16L5.6 10M16 16L26.4 10M16 16V28" />
    {:else if state === "reading"}
      <path d={HEX} />
      <path class="y" d="M16 16L5.6 10M16 16L26.4 10M16 16V28" />
      <path class="text" d="M5.6 14.5L16 20.5" />
      <path class="text t2 hide-sm" d="M5.6 19L16 25" />
    {:else if state === "running"}
      <path class="base" d={HEX} />
      <path class="chase" d={HEX} pathLength="1" />
      <path class="y base" d="M16 16L5.6 10M16 16L26.4 10M16 16V28" />
    {:else if state === "reviewing"}
      <path d={HEX} />
      <path class="y" d="M16 16L5.6 10M16 16L26.4 10M16 16V28" />
      <polygon class="scan fill" points="16,9 22,12.5 16,16 10,12.5" />
    {:else if state === "merging"}
      <polygon class="face f-top" points={TOP} />
      <polygon class="face f-left" points={LEFT} />
      <polygon class="face f-right" points={RIGHT} />
    {:else if state === "waiting"}
      <polygon class="face" points={LEFT} />
      <polygon class="face" points={RIGHT} />
      <polygon class="face lid" points={TOP} />
    {:else if state === "done"}
      <g class="turn">
        <path d={HEX} />
        <path d="M10.5 16.5l4 4 7.5-9" />
      </g>
    {:else if state === "error"}
      <g class="jam">
        <path d={HEX} />
        <path d="M12 12l8 8M20 12l-8 8" />
      </g>
    {/if}
  </svg>
{/key}

<style>
  /* flipping the Y by 60deg swaps top and bottom view, a 120deg turn lands on the same picture so loops are seamless */
  .st-idle .y { animation: flip 6s cubic-bezier(0.7, 0, 0.3, 1) infinite; }
  .st-thinking .y { animation: flip 2.4s cubic-bezier(0.7, 0, 0.3, 1) infinite; }
  @keyframes flip { 0%, 38% { transform: rotate(0); } 50%, 88% { transform: rotate(60deg); } 100% { transform: rotate(120deg); } }

  .text { stroke-width: 2; stroke-dasharray: 3 2.5 5 2.5; animation: read 2.4s linear infinite; opacity: 0.8; }
  .text.t2 { animation-delay: -0.9s; }
  @keyframes read { to { stroke-dashoffset: -13; } }

  .base { opacity: 0.3; }
  .chase { stroke-width: 3; stroke-dasharray: 0.28 0.72; animation: chase 1.6s linear infinite; }
  @keyframes chase { to { stroke-dashoffset: -1; } }

  .scan { opacity: 0.3; animation: scan 2.4s cubic-bezier(0.7, 0, 0.3, 1) infinite alternate; }
  @keyframes scan { from { transform: translateY(-5px); } to { transform: translateY(8px); } }

  .face { fill: color-mix(in srgb, currentColor 10%, transparent); stroke-width: 2; }
  .f-top { animation: gather-top 3.6s cubic-bezier(0.7, 0, 0.3, 1) infinite; }
  .f-left { animation: gather-left 3.6s cubic-bezier(0.7, 0, 0.3, 1) 0.1s infinite; }
  .f-right { animation: gather-right 3.6s cubic-bezier(0.7, 0, 0.3, 1) 0.25s infinite; }
  @keyframes gather-top { 0% { transform: translate(0, -4.6px); } 33%, 55% { transform: none; } 75%, 100% { transform: translate(0, -2.3px); } }
  @keyframes gather-left { 0% { transform: translate(-4px, 2.3px); } 33%, 55% { transform: none; } 75%, 100% { transform: translate(-2px, 1.1px); } }
  @keyframes gather-right { 0% { transform: translate(4px, 2.3px); } 33%, 55% { transform: none; } 75%, 100% { transform: translate(2px, 1.1px); } }

  .lid { animation: lid 2.4s var(--ease-in-out) infinite; transform: translateY(-4.5px); }
  @keyframes lid { 0%, 100% { transform: translateY(-5.5px); } 50% { transform: translateY(-3.5px); } }

  /* done: a bolt tightens, the hex is symmetric under 60deg so the outline never jumps */
  .turn { animation: turn 1s cubic-bezier(0.7, 0, 0.3, 1) both; }
  @keyframes turn { from { transform: rotate(-60deg); } 80% { transform: rotate(0) scale(1); } 90% { transform: scale(1.05); } 100% { transform: scale(1); } }
  .glyph.sm .turn { animation: turn-sm 0.8s cubic-bezier(0.7, 0, 0.3, 1) both; }
  @keyframes turn-sm { from { transform: rotate(-30deg) scale(0.9); } }
  .jam { animation: jam 0.9s var(--ease-out) both; }
  @keyframes jam { 0% { transform: rotate(0); } 38% { transform: rotate(-18deg); } 65% { transform: rotate(6deg); } 100% { transform: rotate(0); } }
  .glyph.sm .jam { animation: jam-sm 0.8s var(--ease-out) both; }
  @keyframes jam-sm { from { transform: rotate(-12deg); } }
</style>
