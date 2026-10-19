<script lang="ts">
  // set "Слэш": the slash from the isocode/ wordmark as a pen. heavy straight strokes that rotate around their ends,
  // so the check and the cross are born out of the same stroke
  import type { MarkState } from "../AgentMark.svelte";

  let { state, sm = false }: { state: MarkState; sm?: boolean } = $props();
</script>

{#key state}
  <svg viewBox="0 0 32 32" class="glyph slash st-{state}" class:sm>
    {#if state === "idle"}
      <line class="pen sway accent" x1="11" y1="25" x2="21" y2="7" />
    {:else if state === "thinking"}
      <line class="pen spin accent" x1="11" y1="25" x2="21" y2="7" />
    {:else if state === "reading"}
      <line class="dim" x1="4" y1="16" x2="9" y2="16" /><line class="dim" x1="12" y1="16" x2="17" y2="16" /><line class="dim" x1="20" y1="16" x2="28" y2="16" />
      <line class="pen skim" x1="3" y1="21" x2="7" y2="11" />
    {:else if state === "running"}
      <path d="M8 10l6 6-6 6" />
      <line class="under" x1="17" y1="22" x2="25" y2="22" />
    {:else if state === "reviewing"}
      {#each [10, 16, 22] as y (y)}<line class="dim" x1="12" y1={y} x2="26" y2={y} />{/each}
      <line class="pen note" x1="4" y1="13" x2="8" y2="7" />
    {:else if state === "merging"}
      <line class="pen m-a" x1="11" y1="25" x2="21" y2="7" />
      <line class="pen m-b" x1="11" y1="25" x2="21" y2="7" />
    {:else if state === "waiting"}
      <line class="pen" x1="7" y1="24" x2="15" y2="9" />
      <line class="caret" x1="24" y1="10" x2="24" y2="22" />
    {:else if state === "done"}
      <line class="short" x1="13" y1="22" x2="8" y2="17" />
      <line x1="13" y1="22" x2="24" y2="9" />
    {:else if state === "error"}
      <g class="nod">
        <line x1="11" y1="25" x2="21" y2="7" />
        <line class="cross" x1="11" y1="7" x2="21" y2="25" />
      </g>
    {/if}
  </svg>
{/key}

<style>
  .slash { stroke-width: 3; }
  .slash.sm { stroke-width: 3.2; }
  .accent { color: var(--accent-strong); }
  .dim { opacity: 0.5; stroke-width: 2.4; }

  .sway { animation: sway 4s var(--ease-in-out) infinite; }
  @keyframes sway { 0%, 100% { transform: rotate(-4deg); } 50% { transform: rotate(4deg); } }

  /* a slash turned by 180deg is the same slash, so four 45deg steps loop without a seam */
  .spin { animation: spin 3.2s cubic-bezier(0.5, 0, 0.1, 1) infinite; }
  @keyframes spin { 0%, 18% { transform: rotate(0); } 25%, 43% { transform: rotate(45deg); } 50%, 68% { transform: rotate(90deg); } 75%, 93% { transform: rotate(135deg); } 100% { transform: rotate(180deg); } }

  .skim { animation: skim 2.4s var(--ease-in-out) infinite alternate; }
  @keyframes skim { from { transform: translateX(0); } to { transform: translateX(22px); } }

  .under { transform-origin: 17px 22px; animation: under 2.4s var(--ease-in-out) infinite; }
  @keyframes under { 0% { transform: scaleX(0.3); } 66% { transform: scaleX(1); } 82% { transform: scaleX(1); } 100% { transform: scaleX(0.3); } }

  .note { animation: note 2.4s cubic-bezier(0.5, 0, 0.1, 1) infinite; }
  @keyframes note { 0%, 20% { transform: translateY(0); } 33%, 53% { transform: translateY(6px); } 66%, 86% { transform: translateY(12px); } 100% { transform: translateY(0); } }

  .m-a { animation: merge-a 3.2s var(--ease-in-out) infinite alternate; }
  .m-b { animation: merge-b 3.2s var(--ease-in-out) infinite alternate; }
  @keyframes merge-a { from { transform: translateX(-5px); } 60%, to { transform: translateX(0); } }
  @keyframes merge-b { from { transform: translateX(5px); } 60%, to { transform: translateX(0); } }

  /* the caret breathes instead of blinking: no on/off flashing */
  .caret { transform-origin: 24px 16px; animation: breathe 1.6s var(--ease-in-out) infinite; }
  @keyframes breathe { 50% { transform: scaleY(0.55); } }

  /* done: the short leg starts folded along the long one and swings open around the shared vertex */
  .short { transform-origin: 13px 22px; animation: unfold 0.9s cubic-bezier(0.5, 0, 0.1, 1) both; }
  @keyframes unfold { from { transform: rotate(85.3deg); } 75% { transform: rotate(-3deg); } to { transform: rotate(0); } }

  /* error: the second stroke starts on top of the slash and swings into the cross, then one nod */
  .cross { animation: cross 0.6s cubic-bezier(0.5, 0, 0.1, 1) both; }
  @keyframes cross { from { transform: rotate(-121.8deg); } to { transform: rotate(0); } }
  .nod { animation: nod 0.45s var(--ease-out) 0.6s both; }
  @keyframes nod { 40% { transform: rotate(-7deg); } }
  .slash.sm .nod { animation: none; }
</style>
