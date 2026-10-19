<script lang="ts">
  // set "Лучи": the original rays, a book, a console, a scan beam. done/error rebuilt without dash drawing
  import type { MarkState } from "../AgentMark.svelte";

  let { state, sm = false }: { state: MarkState; sm?: boolean } = $props();
  const rays = Array.from({ length: 8 }, (_, i) => i);
</script>

{#key state}
  <svg viewBox="0 0 32 32" class="glyph st-{state}" class:sm>
    {#if state === "idle" || state === "thinking"}
      <g class="spark">
        {#each rays as i (i)}
          <g transform="rotate({i * 45} 16 16)"><line class="ray" style="--i:{i}" x1="16" y1="13" x2="16" y2="3.5" /></g>
        {/each}
      </g>
    {:else if state === "reading"}
      <path class="cover" d="M16 9.5C12 7.5 7.5 7.5 4 8.8V24.5C7.5 23.2 12 23.2 16 25.2C20 23.2 24.5 23.2 28 24.5V8.8C24.5 7.5 20 7.5 16 9.5Z" />
      <path class="spine" d="M16 9.5V25.2" />
      {#each [0, 1, 2] as p (p)}<path class="page" style="--p:{p}" d="M16 9.5C20 7.5 24.5 7.5 28 8.8V24.5C24.5 23.2 20 23.2 16 25.2Z" />{/each}
    {:else if state === "running"}
      <rect class="base" x="4" y="6" width="24" height="20" rx="6" />
      <rect class="chase" x="4" y="6" width="24" height="20" rx="6" pathLength="100" />
      <path d="M10.5 12.5l4.5 3.5-4.5 3.5" />
      <line class="cursor" x1="17.5" y1="20" x2="22" y2="20" />
    {:else if state === "reviewing"}
      <rect x="7" y="4.5" width="18" height="23" rx="4" />
      {#each [0, 1, 2, 3] as l (l)}<line class="dl" style="--l:{l}" x1="11" y1={10 + l * 4.2} x2={l === 3 ? 17 : 21} y2={10 + l * 4.2} />{/each}
      <rect class="beam fill" x="7" y="6" width="18" height="3" rx="1.5" />
    {:else if state === "merging"}
      <path class="base" d="M7 6.5C7 17 16 14 16 24.5" />
      <path class="base" d="M25 6.5C25 17 16 14 16 24.5" />
      <path class="flow" style="--b:0" d="M7 6.5C7 17 16 14 16 24.5" pathLength="1" />
      <path class="flow" style="--b:1" d="M25 6.5C25 17 16 14 16 24.5" pathLength="1" />
      <circle class="fill" cx="7" cy="6" r="2.6" /><circle class="fill" cx="25" cy="6" r="2.6" />
      <circle class="fill end" cx="16" cy="25" r="3.2" />
    {:else if state === "waiting"}
      {#each [0, 1, 2] as d (d)}<circle class="dot fill" style="--d:{d}" cx={7 + d * 9} cy="16" r="2.7" />{/each}
    {:else if state === "done"}
      <g class="settle">
        <circle cx="16" cy="16" r="11.5" />
        <path d="M10.5 16.5l4 4 7.5-9" />
      </g>
    {:else if state === "error"}
      <g class="settle"><g class="shake">
        <circle cx="16" cy="16" r="11.5" />
        <path d="M11.5 11.5l9 9M20.5 11.5l-9 9" />
      </g></g>
    {/if}
  </svg>
{/key}

<style>
  .st-idle .ray { animation: ray-idle 4.8s var(--ease-in-out) infinite; animation-delay: calc(var(--i) * 0.25s); }
  .st-thinking .spark { animation: spark-turn 3.2s var(--ease-in-out) infinite; }
  .st-thinking .ray { animation: ray-think 1.6s var(--ease-in-out) infinite; animation-delay: calc(var(--i) * 0.14s); }
  @keyframes ray-idle { 50% { transform: scaleY(0.78); } }
  @keyframes ray-think { 0%, 100% { transform: scaleY(0.4); } 50% { transform: scaleY(1.1); } }
  @keyframes spark-turn { 0%, 15% { transform: rotate(0); } 50%, 65% { transform: rotate(45deg); } 100% { transform: rotate(90deg); } }

  .cover { stroke-width: 2; fill: color-mix(in srgb, currentColor 8%, transparent); }
  .spine { stroke-width: 1.6; opacity: 0.6; }
  .page { stroke-width: 1.4; fill: color-mix(in srgb, currentColor 22%, var(--surface-raised)); animation: page-flip 2.1s var(--ease-in-out) infinite; animation-delay: calc(var(--p) * 0.38s); }
  @keyframes page-flip { 0% { transform: scaleX(1); } 45%, 100% { transform: scaleX(-1); } }

  .base { stroke-width: 1.8; opacity: 0.28; }
  .chase { stroke-width: 2.4; stroke-dasharray: 22 78; animation: chase 1.4s linear infinite; }
  .cursor { animation: blink 0.9s steps(1) infinite; }
  @keyframes chase { to { stroke-dashoffset: -100; } }
  @keyframes blink { 50% { transform: scaleX(0); } }

  .dl { stroke-width: 1.8; animation: line-lit 2.2s var(--ease-in-out) infinite; animation-delay: calc(var(--l) * 0.42s); }
  .beam { opacity: 0.35; animation: beam 2.2s var(--ease-in-out) infinite; }
  @keyframes beam { 50% { transform: translateY(15px); } }
  @keyframes line-lit { 0%, 45%, 100% { stroke-width: 1.8; } 20% { stroke-width: 3; } }

  .flow { stroke-width: 2.6; stroke-dasharray: 0.22 0.78; animation: flow 1.5s linear infinite; animation-delay: calc(var(--b) * 0.2s); }
  .end { transform-box: fill-box; transform-origin: center; animation: node-pulse 1.5s var(--ease-in-out) infinite; }
  @keyframes flow { to { stroke-dashoffset: -1; } }
  @keyframes node-pulse { 60%, 100% { transform: scale(1.25); } 80% { transform: scale(0.9); } }

  .dot { animation: dot-bounce 1.2s var(--ease-in-out) infinite; animation-delay: calc(var(--d) * 0.16s); }
  @keyframes dot-bounce { 0%, 60%, 100% { transform: translateY(0); } 30% { transform: translateY(-6px); } }

  /* one-shot: whole glyph settles in, symbol stays fully visible the entire time */
  .settle { animation: settle 0.8s var(--ease-out) both; }
  .shake { animation: shake 0.5s var(--ease-out) 0.7s both; }
  @keyframes settle { from { transform: scale(0.72); } 60% { transform: scale(1.04); } }
  @keyframes shake { 20% { transform: translateX(-3px); } 40% { transform: translateX(3px); } 60% { transform: translateX(-2px); } 80% { transform: translateX(1.5px); } }
  :global(.glyph.sm) .shake { animation: none; }
</style>
