<script lang="ts">
  // set "Стая": five filled bodies. a status is a formation, switching status physically moves the same dots (spring),
  // so this component is never re-keyed. filled dots are the steadiest shape at 18px
  import type { MarkState } from "../AgentMark.svelte";

  let { state, sm = false }: { state: MarkState; sm?: boolean } = $props();

  type P = [number, number];
  const pent: P[] = [[16, 9], [22.7, 13.8], [20.1, 21.7], [11.9, 21.7], [9.3, 13.8]];
  const formations: Record<MarkState, P[]> = {
    idle: pent,
    thinking: pent,
    reading: [[6, 16], [11, 16], [16, 16], [21, 16], [26, 16]],
    running: [[24, 16], [23.1, 12.2], [20.5, 9.4], [16.8, 8], [13, 8.6]],
    reviewing: [[7, 21], [13, 21], [19, 21], [25, 21], [7, 11]],
    merging: [[8, 8], [8, 24], [16, 16], [22, 16], [27, 16]],
    waiting: [[10, 17], [16, 17], [22, 17], [10, 17], [22, 17]],
    done: [[9.5, 16.5], [13, 20], [16.3, 16.4], [19.7, 12.6], [23, 9]],
    error: [[16, 7], [16, 11], [16, 15], [16, 19], [16, 25.5]],
  };
  const scales: Partial<Record<MarkState, number[]>> = {
    running: [1, 0.9, 0.8, 0.7, 0.6],
    reviewing: [1, 1, 1, 1, 1.45],
  };

  const pos = $derived(formations[state]);
  const scale = $derived(scales[state] ?? [1, 1, 1, 1, 1]);
</script>

<svg viewBox="0 0 32 32" class="glyph st-{state}" class:sm style="animation: none">
  <g class="rot">
    {#each pos as p, i (i)}
      <g class="d" style="--x:{p[0]}; --y:{p[1]}; --s:{scale[i]}; --i:{i}">
        <g class="s" style="--i:{i}">
          <circle class="fill" r="2.5" />
        </g>
      </g>
    {/each}
  </g>
</svg>

<style>
  .d { transform: translate(calc(var(--x) * 1px), calc(var(--y) * 1px)) scale(var(--s)); transform-origin: 0 0; transition: transform 0.7s cubic-bezier(0.34, 1.45, 0.64, 1); }
  .s { transform-origin: 0 0; }
  .rot { transform-origin: 16px 16px; }

  .st-error .d { transition: transform 0.6s cubic-bezier(0.55, 0, 1, 0.45) calc(var(--i) * 60ms); }
  .st-done .d { transition-delay: calc(var(--i) * 50ms); }

  .st-idle .s { animation: breathe 3.2s var(--ease-in-out) infinite; animation-delay: calc(var(--i) * -0.64s); }
  @keyframes breathe { 0%, 100% { transform: scale(0.78); } 50% { transform: scale(1); } }

  .st-thinking .rot { animation: orbit 4.8s linear infinite; }
  .st-thinking .s { animation: breathe 1.6s var(--ease-in-out) infinite; animation-delay: calc(var(--i) * -0.32s); }
  @keyframes orbit { to { transform: rotate(360deg); } }

  .st-reading .s { animation: wave 1.6s var(--ease-in-out) infinite; animation-delay: calc(var(--i) * 0.2s); }
  @keyframes wave { 0%, 40%, 100% { transform: translateY(0); } 20% { transform: translateY(-3px); } }

  .st-running .rot { animation: orbit 1.2s linear infinite; }

  .st-reviewing .d:nth-child(5) .s { animation: sweep 3.2s var(--ease-in-out) infinite alternate; }
  @keyframes sweep { from { transform: translateX(0); } to { transform: translateX(18px); } }

  .st-merging .d:nth-child(1) .s { --mx: 8; --my: 8; animation: absorb 2.4s cubic-bezier(0.5, 0, 0.5, 1) infinite; }
  .st-merging .d:nth-child(2) .s { --mx: 8; --my: -8; animation: absorb 2.4s cubic-bezier(0.5, 0, 0.5, 1) 1.2s infinite; }
  .st-merging .d:nth-child(3) .s { animation: arrive 1.2s var(--ease-in-out) infinite; }
  .st-merging .d:nth-child(4) .s, .st-merging .d:nth-child(5) .s { animation: arrive 1.2s var(--ease-in-out) infinite; animation-delay: calc(var(--i) * 0.15s); }
  @keyframes absorb { 0% { transform: translate(0, 0) scale(0); } 12% { transform: translate(0, 0) scale(1); } 55%, 100% { transform: translate(calc(var(--mx) * 1px), calc(var(--my) * 1px)) scale(0.5); } }
  @keyframes arrive { 50% { transform: scale(1.3); } }

  .st-waiting .d:nth-child(-n + 3) .s { animation: nudge 2.4s var(--ease-in-out) infinite; animation-delay: calc(var(--i) * 0.8s); }
  @keyframes nudge { 0%, 33%, 100% { transform: scale(1); } 16% { transform: scale(1.3); } }

  /* done: dots fly into the check, then swell until the beads merge into one solid stroke */
  .st-done .s { animation: swell 0.5s var(--ease-out) 0.6s both; }
  @keyframes swell { to { transform: scale(1.2); } }
  .st-error .d:nth-child(5) .s { animation: bounce 0.3s var(--ease-out) 0.7s both; }
  @keyframes bounce { 50% { transform: translateY(-1.5px); } }
  .glyph.sm.st-error .s { animation: none; }
</style>
