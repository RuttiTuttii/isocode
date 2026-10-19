<script lang="ts">
  // set "Тушь": one filled ink core that soaks, ripples, merges and spreads. everything surfaces from under the core
  import type { MarkState } from "../AgentMark.svelte";

  let { state, sm = false }: { state: MarkState; sm?: boolean } = $props();
</script>

{#key state}
  <svg viewBox="0 0 32 32" class="glyph st-{state}" class:sm>
    {#if state === "idle"}
      <circle class="ring" cx="16" cy="16" r="9" />
      <circle class="core fill" cx="16" cy="16" r="4.5" />
    {:else if state === "thinking"}
      <circle class="wave" cx="16" cy="16" r="11" />
      <circle class="wave w2" cx="16" cy="16" r="11" />
      <circle class="still" cx="16" cy="16" r="11" />
      <circle class="core fill" cx="16" cy="16" r="4.5" />
    {:else if state === "reading"}
      {#each [11, 16, 21] as y, i (y)}<line class="sip" style="--i:{i}; transform-origin: 6.5px {y}px" x1="4" x2="9" y1={y} y2={y} />{/each}
      <circle class="core fill" cx="16" cy="16" r="4.5" />
    {:else if state === "running"}
      <line class="track hide-sm" x1="6" y1="26" x2="26" y2="26" />
      <circle class="roll fill" cx="16" cy="16" r="5" />
    {:else if state === "reviewing"}
      {#each [11, 16, 21] as y (y)}<line class="line" x1="6" x2="26" y1={y} y2={y} />{/each}
      <g class="lens"><circle cx="14" cy="14" r="6" /><path d="M18.5 18.5L24 24" /></g>
    {:else if state === "merging"}
      <circle class="drop dl fill" cx="7" cy="16" r="3.5" />
      <circle class="drop dr fill" cx="25" cy="16" r="3.5" />
      <circle class="core fill" cx="16" cy="16" r="4.5" />
    {:else if state === "waiting"}
      <line x1="16" y1="3" x2="16" y2="9" />
      <path class="tear fill" d="M16 9C16 9 10.5 15 10.5 19a5.5 5.5 0 0 0 11 0C21.5 15 16 9 16 9Z" />
    {:else if state === "done"}
      <mask id="ink-done"><rect width="32" height="32" fill="#fff" /><path d="M10.5 16.5l4 4 7.5-9" stroke="#000" stroke-width="3" fill="none" /></mask>
      <circle class="disc fill" cx="16" cy="16" r="10.5" mask="url(#ink-done)" />
    {:else if state === "error"}
      <mask id="ink-err"><rect width="32" height="32" fill="#fff" /><path d="M12 12l8 8M20 12l-8 8" stroke="#000" stroke-width="3" fill="none" /></mask>
      <circle class="disc fill" cx="16" cy="16" r="10" mask="url(#ink-err)" />
      {#each [0, 120, 240] as a (a)}<circle class="splash fill hide-sm" style="--a:{a}deg" cx="16" cy="3" r="1.6" />{/each}
    {/if}
  </svg>
{/key}

<style>
  .core { transform-origin: 16px 16px; }
  .st-idle .core { animation: breathe 3.2s var(--ease-in-out) infinite; }
  .st-idle .ring { animation: breathe-rev 3.2s var(--ease-in-out) infinite; }
  @keyframes breathe { 50% { transform: scale(1.1, 0.94); } }
  @keyframes breathe-rev { 50% { transform: scale(0.94, 1.06); } }

  /* waves are born under the core (scale .35 of r11 stays inside r4.5) and end exactly on the still ring */
  .still { opacity: 0.35; }
  .wave { animation: wave 2.4s cubic-bezier(0.45, 0, 0.2, 1) infinite; }
  .wave.w2 { animation-delay: 1.2s; }
  .st-thinking .core { animation: pulse 2.4s var(--ease-in-out) infinite; }
  @keyframes wave { from { transform: scale(0.35); } to { transform: scale(1); } }
  @keyframes pulse { 0%, 100% { transform: scale(1); } 15% { transform: scale(1, 0.9); } }

  .sip { animation: sip 2.4s cubic-bezier(0.45, 0, 0.2, 1) infinite; animation-delay: calc(var(--i) * 0.4s); }
  @keyframes sip { 0% { transform: translateX(0) scaleX(0); } 15% { transform: translateX(0) scaleX(1); } 60%, 100% { transform: translateX(7px) scaleX(0.3); } }
  .st-reading .core { animation: gulp 2.4s var(--ease-in-out) infinite; }
  @keyframes gulp { 40%, 60% { transform: scale(1.1); } }

  .roll { animation: roll 0.8s cubic-bezier(0.45, 0, 0.2, 1) infinite; transform-origin: 16px 21px; }
  .track { stroke-dasharray: 5 5; stroke-width: 1.8; animation: track 0.8s linear infinite; }
  @keyframes roll { 0%, 100% { transform: translateY(0) scale(0.92, 1.08); } 50% { transform: translateY(-2px) scale(1.08, 0.92); } }
  @keyframes track { to { stroke-dashoffset: -10; } }

  .line { opacity: 0.45; stroke-width: 1.8; }
  .lens { animation: scan 3.2s var(--ease-in-out) infinite alternate; }
  @keyframes scan { from { transform: translateX(-3px); } to { transform: translateX(5px); } }

  .drop { transform-box: fill-box; transform-origin: center; }
  .dl { animation: drop-l 3.2s cubic-bezier(0.45, 0, 0.2, 1) infinite; }
  .dr { animation: drop-r 3.2s cubic-bezier(0.45, 0, 0.2, 1) infinite; }
  @keyframes drop-l { 0% { transform: translateX(0) scale(0); } 12% { transform: translateX(0) scale(1); } 50%, 100% { transform: translateX(7px) scale(0.6); } }
  @keyframes drop-r { 0% { transform: translateX(0) scale(0); } 12% { transform: translateX(0) scale(1); } 50%, 100% { transform: translateX(-7px) scale(0.6); } }
  .st-merging .core { animation: absorb 3.2s var(--ease-in-out) infinite; }
  @keyframes absorb { 0%, 40% { transform: scale(1); } 55% { transform: scale(1.25, 0.85); } 75%, 100% { transform: scale(1); } }

  .tear { transform-origin: 16px 9px; animation: swell 3.2s var(--ease-in-out) infinite; }
  @keyframes swell { 50% { transform: scaleY(1.12); } }

  /* done/error: the drop falls and spreads into the final solid disc, symbol is a mask cut-out so nothing fades */
  .disc { animation: spread 1.1s cubic-bezier(0.45, 0, 0.2, 1) both; }
  .glyph.sm .disc { animation: land 0.8s var(--ease-out) both; }
  @keyframes spread { 0% { transform: translateY(-8px) scale(0.45); } 30% { transform: translateY(0) scale(0.45); } 65% { transform: scale(1.07); } 100% { transform: scale(1); } }
  @keyframes land { from { transform: scale(0.7); } 60% { transform: scale(1.04); } }
  .splash { transform-origin: 16px 16px; transform: rotate(var(--a)); animation: splash 0.9s var(--ease-out) 0.4s both; }
  @keyframes splash { from { transform: rotate(var(--a)) scale(0.2); } }
</style>
