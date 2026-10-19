<script lang="ts">
  // one clarifying question at a time. picking an option lifts it, dims the rest and locks the card
  import type { ChoiceBlock } from "../../lib/chat";

  interface Props {
    block: ChoiceBlock;
    onpick: (id: string) => void;
  }

  let { block, onpick }: Props = $props();
</script>

<div class="choice" class:locked={block.picked !== null}>
  <div class="head">
    <span class="t-label">уточнение</span>
    <span class="steps" aria-label="вопрос {block.step} из {block.total}">
      {#each Array.from({ length: block.total }, (_, i) => i) as i (i)}<i class:on={i < block.step}></i>{/each}
    </span>
  </div>
  <p class="q">{block.question}</p>
  <div class="options">
    {#each block.options as option, i (option.id)}
      <button
        class="opt m-rise m-press"
        class:picked={block.picked === option.id}
        class:dim={block.picked !== null && block.picked !== option.id}
        style="--i:{i}"
        disabled={block.picked !== null}
        onclick={() => onpick(option.id)}
      >
        <span class="radio"><svg viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" pathLength="1" /></svg></span>
        <span class="copy"><b>{option.label}</b><small>{option.hint}</small></span>
      </button>
    {/each}
  </div>
</div>

<style>
  .choice { padding: var(--space-4) var(--space-5) var(--space-5); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-2); }
  .head { display: flex; align-items: center; justify-content: space-between; }
  .steps { display: inline-flex; gap: 5px; }
  .steps i { width: 18px; height: 3px; border-radius: 2px; background: var(--border-strong); transition: background-color var(--dur-slow) var(--ease-standard); }
  .steps i.on { background: var(--accent-strong); }
  .q { margin: var(--space-3) 0 var(--space-4); font: var(--fs-lg) / var(--lh-snug) var(--font-display); letter-spacing: var(--tracking-tight); }
  .options { display: grid; gap: var(--space-2); }
  .opt { display: flex; align-items: flex-start; gap: var(--space-3); padding: var(--space-3) var(--space-4); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); text-align: left; cursor: pointer; transition: border-color var(--dur-fast) var(--ease-standard), background-color var(--dur-base) var(--ease-standard), opacity var(--dur-slow) var(--ease-standard), transform var(--dur-base) var(--ease-out); }
  .opt:hover:not(:disabled) { border-color: var(--accent-strong); transform: translateX(3px); background: var(--accent-soft); }
  .opt:disabled { cursor: default; }
  .opt.picked { border-color: var(--accent-strong); background: var(--accent-soft); }
  .opt.dim { opacity: 0.4; transform: scale(0.985); }
  .radio { display: grid; place-items: center; width: 20px; height: 20px; flex: none; margin-top: 1px; border: 1.5px solid var(--border-strong); border-radius: 50%; transition: background-color var(--dur-base) var(--ease-standard), border-color var(--dur-base) var(--ease-standard); }
  .radio svg { width: 12px; height: 12px; fill: none; stroke: var(--on-accent); stroke-width: 2.4; stroke-linecap: round; stroke-linejoin: round; }
  .radio path { stroke-dasharray: 1; stroke-dashoffset: 1; transition: stroke-dashoffset var(--dur-base) var(--ease-out) 80ms; }
  .opt.picked .radio { background: var(--accent); border-color: var(--accent); }
  .opt.picked .radio path { stroke-dashoffset: 0; }
  .copy { display: flex; flex-direction: column; gap: 2px; }
  .copy b { font-weight: 600; font-size: var(--fs-sm); }
  .copy small { color: var(--text-muted); font-size: var(--fs-xs); }
</style>
