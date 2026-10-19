<script lang="ts">
  // plan checklist: pending ring, active spinner, done check that draws itself, rail fills as steps finish
  import type { PlanBlock } from "../../lib/chat";

  let { block }: { block: PlanBlock } = $props();

  const doneCount = $derived(block.steps.filter((s) => s.state === "done").length);
  const progress = $derived(block.steps.length > 1 ? Math.min(1, doneCount / (block.steps.length - 1)) : 0);
</script>

<div class="plan">
  <div class="head"><span class="t-label">план</span><span class="count t-num">{doneCount}/{block.steps.length}</span></div>
  <ol style="--progress:{progress}">
    {#each block.steps as step, i (i)}
      <li class="step {step.state} m-rise" style="--i:{i}">
        <span class="marker">
          {#if step.state === "done"}
            <svg viewBox="0 0 16 16"><path d="M4 8.5l3 3 5-6" pathLength="1" /></svg>
          {:else if step.state === "active"}
            <i class="arc m-spin"></i>
          {/if}
        </span>
        <span class="text">{step.text}</span>
      </li>
    {/each}
  </ol>
</div>

<style>
  .plan { padding: var(--space-4) var(--space-5); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-md); box-shadow: var(--shadow-1); }
  .head { display: flex; justify-content: space-between; margin-bottom: var(--space-3); }
  .count { color: var(--text-faint); font-size: var(--fs-xs); }
  ol { position: relative; list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-3); }
  ol::before, ol::after { content: ""; position: absolute; left: 9px; top: 10px; width: 2px; border-radius: 1px; }
  ol::before { bottom: 10px; background: var(--border); }
  ol::after { height: calc((100% - 20px) * var(--progress)); background: var(--success); transition: height var(--dur-slower) var(--ease-out); }
  .step { position: relative; display: flex; align-items: center; gap: var(--space-3); font-size: var(--fs-sm); color: var(--text-muted); transition: color var(--dur-base) var(--ease-standard); }
  .step.active { color: var(--text); font-weight: 500; }
  .step.done { color: var(--text-muted); }
  .marker { position: relative; z-index: 1; display: grid; place-items: center; width: 20px; height: 20px; flex: none; background: var(--surface-raised); border: 2px solid var(--border-strong); border-radius: 50%; transition: background-color var(--dur-base) var(--ease-standard), border-color var(--dur-base) var(--ease-standard), transform var(--dur-slow) var(--ease-spring); }
  .step.active .marker { border-color: var(--accent-strong); }
  .step.done .marker { background: var(--success); border-color: var(--success); animation: m-pop var(--dur-slow) var(--ease-spring); }
  .marker svg { width: 12px; height: 12px; fill: none; stroke: var(--surface-raised); stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round; }
  .marker path { stroke-dasharray: 1; stroke-dashoffset: 1; animation: tick 0.4s var(--ease-out) 0.1s forwards; }
  .arc { width: 10px; height: 10px; border: 2px solid transparent; border-top-color: var(--accent-strong); border-radius: 50%; }
  @keyframes tick { to { stroke-dashoffset: 0; } }
  @media (prefers-reduced-motion: reduce) { .marker path { animation: none; stroke-dashoffset: 0; } }
</style>
