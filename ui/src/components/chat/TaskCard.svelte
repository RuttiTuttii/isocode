<script lang="ts">
  // a task the orchestrator created. the lifecycle (clarify, sandbox, review, merge) lives here, with the task,
  // not in the global header: a conversation with the orchestrator can hold many tasks and plain talk too
  import type { TaskBlock } from "../../lib/chat";
  import { phases } from "../../lib/chat";

  let { block }: { block: TaskBlock } = $props();
</script>

<div class="task">
  <div class="head">
    <div class="titles">
      <span class="t-label">задача {block.taskId}</span>
      <strong>{block.title}</strong>
    </div>
    <code>{block.branch}</code>
  </div>
  <ol class="phases">
    {#each phases as item, i (item.id)}
      <li class:done={block.phase > i} class:now={block.phase === i}>
        <span class="bar"><i></i></span>
        <span class="name">{item.label}</span>
      </li>
    {/each}
  </ol>
</div>

<style>
  .task { padding: var(--space-4) var(--space-5); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-1); }
  .head { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-4); margin-bottom: var(--space-4); }
  .titles { display: flex; flex-direction: column; gap: 4px; }
  strong { font: var(--fs-xl) / 1.1 var(--font-display); font-weight: 400; letter-spacing: var(--tracking-tight); }
  code { font: var(--fs-xs) var(--font-mono); color: var(--text-muted); padding: 2px 8px; background: var(--surface-sunken); border-radius: var(--radius-pill); white-space: nowrap; }
  .phases { list-style: none; margin: 0; padding: 0; display: grid; grid-template-columns: repeat(4, 1fr); gap: var(--space-2); }
  .phases li { display: flex; flex-direction: column; gap: 6px; font-size: var(--fs-2xs); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-faint); transition: color var(--dur-base) var(--ease-standard); }
  .bar { position: relative; height: 3px; border-radius: 2px; background: var(--border); overflow: hidden; }
  .bar i { position: absolute; inset: 0; background: var(--mark-ok); transform: scaleX(0); transform-origin: left; transition: transform var(--dur-slower) var(--ease-out); }
  li.done .bar i { transform: scaleX(1); }
  li.now .bar i { transform: scaleX(0.55); background: var(--mark-accent); }
  li.done { color: var(--text-muted); }
  li.now { color: var(--text); }
</style>
