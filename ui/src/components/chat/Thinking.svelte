<script lang="ts">
  // reasoning trace: shimmering title while active, folds into a one-line summary when finished
  import { segments, type ThinkingBlock } from "../../lib/chat";
  import Collapse from "../ui/Collapse.svelte";

  let { block }: { block: ThinkingBlock } = $props();

  let userOpen = $state<boolean | null>(null);
  const open = $derived(userOpen ?? block.active);
</script>

<div class="think" class:active={block.active}>
  <button class="head m-press" onclick={() => (userOpen = !open)} aria-expanded={open}>
    <svg class="chev" class:open viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4l4 4-4 4" /></svg>
    {#if block.active}
      <span class="title m-shimmer-text">Размышляю</span>
    {:else}
      <span class="title">Рассуждение</span>
    {/if}
    <span class="secs">{block.seconds}с</span>
  </button>
  <Collapse {open}>
    <ul class="lines">
      {#each block.lines as line, i (i)}
        <li class="m-rise" style="--i:{Math.min(i, 4)}">{#each segments(line) as seg, j (j)}{#if seg.code}<code>{seg.text}</code>{:else}{seg.text}{/if}{/each}</li>
      {/each}
    </ul>
  </Collapse>
</div>

<style>
  .think { color: var(--text-muted); font-size: var(--fs-sm); }
  .head { display: inline-flex; align-items: center; gap: var(--space-2); padding: 2px var(--space-2) 2px 0; background: none; border: 0; border-radius: var(--radius-sm); color: inherit; cursor: pointer; }
  .head:hover .title { color: var(--text); }
  .chev { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-base) var(--ease-out); }
  .chev.open { transform: rotate(90deg); }
  .title { font-weight: 500; transition: color var(--dur-fast) var(--ease-standard); }
  .m-shimmer-text { background: linear-gradient(100deg, var(--text-muted) 35%, var(--text) 50%, var(--text-muted) 65%) 0 0 / 220% 100%; -webkit-background-clip: text; background-clip: text; -webkit-text-fill-color: transparent; animation: m-shimmer 1.8s linear infinite; }
  .secs { font: var(--fs-xs) var(--font-mono); color: var(--text-faint); }
  .lines { list-style: none; margin: var(--space-2) 0 0 7px; padding: 0 0 0 var(--space-4); border-left: 2px solid var(--border); display: flex; flex-direction: column; gap: var(--space-2); }
  .lines li { line-height: var(--lh-body); }
  .lines :global(code) { font: 0.86em var(--font-mono); padding: 1px 5px; background: var(--surface-sunken); border-radius: var(--radius-xs); }
  @media (prefers-reduced-motion: reduce) { .m-shimmer-text { animation: none; -webkit-text-fill-color: currentColor; background: none; } }
  :global(:root[data-motion="off"]) .m-shimmer-text { animation: none; -webkit-text-fill-color: currentColor; background: none; }
</style>
