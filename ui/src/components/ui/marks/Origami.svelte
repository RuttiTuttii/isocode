<script lang="ts">
  // set "Оригами": a sheet of paper folds into a book, a plane, an envelope, a card. every move is a fold across an edge
  import type { MarkState } from "../AgentMark.svelte";

  let { state, sm = false }: { state: MarkState; sm?: boolean } = $props();
</script>

{#key state}
  <svg viewBox="0 0 32 32" class="glyph st-{state}" class:sm>
    {#if state === "idle"}
      <rect class="sheet" x="8" y="8" width="16" height="16" rx="1.5" />
      <path class="corner breathe" d="M18 8L24 14H18Z" />
    {:else if state === "thinking"}
      <rect class="sheet" x="8" y="8" width="16" height="16" rx="1.5" />
      <g transform="translate(21 11) rotate(45)"><path class="corner flap" d="M-4.24 0H4.24L0 4.24Z" /></g>
      <g transform="translate(11 21) rotate(225)"><path class="corner flap f2" d="M-4.24 0H4.24L0 4.24Z" /></g>
    {:else if state === "reading"}
      <rect class="sheet" x="5" y="8" width="11" height="16" rx="1.5" />
      <rect class="sheet page" x="16" y="8" width="11" height="16" rx="1.5" />
      <line class="hide-sm" x1="9" y1="13" x2="13" y2="13" /><line class="hide-sm" x1="9" y1="17" x2="13" y2="17" />
    {:else if state === "running"}
      <g class="glide">
        <path class="sheet" d="M5 15L27 7L18 26L14 18Z" />
        <path d="M14 18L27 7" />
      </g>
      <path class="tail hide-sm" d="M3 21h5M5 25h4" />
    {:else if state === "reviewing"}
      <rect class="sheet" x="7" y="5" width="16" height="22" rx="2" />
      {#each [11, 16, 21] as y (y)}<line x1="11" x2="19" y1={y} y2={y} />{/each}
      <path class="mark-tri fill" d="M23 5L28 5L23 10Z" />
    {:else if state === "merging"}
      <path class="rail" d="M9 12C9 17 16 16 16 19" /><path class="rail" d="M23 12C23 17 16 16 16 19" />
      <rect class="sheet solid target" x="12" y="18" width="8" height="8" rx="2" />
      <rect class="sheet tile ta" x="5" y="4" width="8" height="8" rx="2" />
      <rect class="sheet tile tb" x="19" y="4" width="8" height="8" rx="2" />
    {:else if state === "waiting"}
      <rect class="sheet" x="7" y="5" width="18" height="22" rx="2.5" />
      <line x1="11" y1="12" x2="21" y2="12" /><line x1="11" y1="17" x2="16" y2="17" />
      <line class="caret" x1="19.5" y1="14.5" x2="19.5" y2="20" />
    {:else if state === "done"}
      <g class="back card"><rect class="sheet solid" x="8" y="8" width="16" height="16" rx="3" /><path d="M12 16.5l3 3 5.5-6.5" /></g>
      <rect class="front sheet" x="8" y="8" width="16" height="16" rx="3" />
    {:else if state === "error"}
      <g class="drop"><g class="back card"><rect class="sheet solid" x="8" y="8" width="16" height="16" rx="3" /><path d="M12.5 12.5l7 7M19.5 12.5l-7 7" /></g></g>
      <rect class="front sheet" x="8" y="8" width="16" height="16" rx="3" />
    {/if}
  </svg>
{/key}

<style>
  .sheet { fill: color-mix(in srgb, currentColor 12%, transparent); stroke-width: 2; }
  .sheet.solid { fill: color-mix(in srgb, currentColor 28%, transparent); }
  .corner { fill: color-mix(in srgb, currentColor 30%, transparent); stroke-width: 1.8; }
  .breathe { transform-origin: 21px 11px; animation: breathe 3.2s cubic-bezier(0.3, 0.7, 0.2, 1) infinite; }
  @keyframes breathe { 50% { transform: scale(0.8); } }

  /* thinking: corners fold across their diagonal creases, passing through edge-on */
  .flap { transform-box: fill-box; transform-origin: 50% 0; animation: fold 2.4s cubic-bezier(0.6, 0, 0.4, 1) infinite; }
  .flap.f2 { animation-delay: 1.2s; }
  @keyframes fold { 0%, 40% { transform: scaleY(1); } 55%, 90% { transform: scaleY(-1); } 100% { transform: scaleY(1); } }

  .page { animation: turn-page 2.4s cubic-bezier(0.6, 0, 0.4, 1) infinite; transform-origin: 16px 16px; }
  @keyframes turn-page { 0%, 12% { transform: scaleX(1); } 45%, 100% { transform: scaleX(-1); } }

  .glide { animation: glide 1.6s var(--ease-in-out) infinite alternate; }
  @keyframes glide { from { transform: translate(-1.5px, 1px) rotate(-4deg); } to { transform: translate(1.5px, -1px) rotate(3deg); } }
  .tail { stroke-dasharray: 3 3; animation: tail 0.7s linear infinite; }
  @keyframes tail { to { stroke-dashoffset: -6; } }

  .mark-tri { animation: bookmark 2.4s cubic-bezier(0.3, 0.7, 0.2, 1) infinite; }
  @keyframes bookmark { 0%, 20% { transform: translateY(0); } 33%, 53% { transform: translateY(6px); } 66%, 86% { transform: translateY(12px); } 100% { transform: translateY(0); } }

  /* merging: two paper tiles slide down the rails and land on the target tile, which answers with a small pulse */
  .rail { opacity: 0.3; stroke-width: 1.6; }
  .tile { animation: slide 3s cubic-bezier(0.6, 0, 0.3, 1) infinite; }
  .ta { --dx: 7px; }
  .tb { --dx: -7px; }
  .target { transform-origin: 16px 22px; animation: catch 3s var(--ease-in-out) infinite; }
  @keyframes slide { 0% { transform: translate(0, 0) scale(0); } 12% { transform: translate(0, 0) scale(1); } 45%, 100% { transform: translate(var(--dx), 14px) scale(1); } }
  @keyframes catch { 0%, 42% { transform: scale(1); } 52% { transform: scale(1.14); } 65%, 100% { transform: scale(1); } }

  /* waiting: a sheet with a line of text and a caret that fades in and out, the line is waiting for your input */
  .caret { stroke-width: 2.4; animation: caret 1.4s var(--ease-in-out) infinite; }
  @keyframes caret { 0%, 40% { opacity: 1; } 60%, 90% { opacity: 0.1; } 100% { opacity: 1; } }

  /* done / error: the blank sheet turns edge-on and the finished card swings in. content swaps at zero width, never crossfades */
  .front { animation: front 0.35s cubic-bezier(0.5, 0, 0.9, 0.5) both; }
  @keyframes front { to { transform: scaleX(0); } }
  .back { animation: back 0.6s cubic-bezier(0.3, 0.7, 0.2, 1) 0.35s both; }
  @keyframes back { from { transform: scaleX(0); } 70% { transform: scaleX(1.05); } }
  .glyph.sm .front { animation: none; display: none; }
  .glyph.sm .back { animation: land 0.8s var(--ease-out) both; }
  @keyframes land { from { transform: scale(0.85); } }
  .drop { animation: drop 0.6s var(--ease-out) 0.9s both; }
  @keyframes drop { 0% { transform: rotate(0); } 50% { transform: rotate(-8deg); } 100% { transform: rotate(-5deg); } }
  .glyph.sm .drop { animation: none; }
  @media (prefers-reduced-motion: reduce) { .front { display: none; } }
  :global(:root[data-motion="off"]) .front { display: none; }
</style>
