<script lang="ts">
  // change summary with a proportion bar; each file unfolds into its hunk
  import type { DiffBlock } from "../../lib/chat";
  import Collapse from "../ui/Collapse.svelte";

  interface Props {
    block: DiffBlock;
    oninspect?: (block: DiffBlock) => void;
  }

  let { block, oninspect }: Props = $props();

  let openFile = $state<string | null>(null);

  const add = $derived(block.files.reduce((n, f) => n + f.add, 0));
  const del = $derived(block.files.reduce((n, f) => n + f.del, 0));
  // five-cell bar like a code host: share of additions vs deletions
  const cells = $derived(Array.from({ length: 5 }, (_, i) => (i < Math.round((add / Math.max(1, add + del)) * 5) ? "add" : "del")));
</script>

<div class="diff">
  <div class="head">
    <div class="sum">
      <span class="t-label">изменения</span>
      <span class="branch">{block.branch}</span>
    </div>
    <div class="stat">
      <span class="plus t-num">+{add}</span><span class="minus t-num">−{del}</span>
      <span class="bar">{#each cells as c, i (i)}<i class={c}></i>{/each}</span>
      <button class="open m-press" onclick={() => oninspect?.(block)}>открыть в панели</button>
    </div>
  </div>
  <ul>
    {#each block.files as file, i (file.path)}
      <li class="m-rise" style="--i:{i}">
        <button class="file m-press" onclick={() => (openFile = openFile === file.path ? null : file.path)} aria-expanded={openFile === file.path}>
          <svg class="chev" class:open={openFile === file.path} viewBox="0 0 16 16"><path d="M6 4l4 4-4 4" /></svg>
          <code>{file.path}</code>
          <span class="plus t-num">+{file.add}</span><span class="minus t-num">−{file.del}</span>
        </button>
        <Collapse open={openFile === file.path}>
          <div class="hunk">
            {#each file.lines as line, j (j)}
              <div class="row {line.kind}"><span class="sign">{line.kind === "add" ? "+" : line.kind === "del" ? "−" : " "}</span><code>{line.text}</code></div>
            {/each}
          </div>
        </Collapse>
      </li>
    {/each}
  </ul>
</div>

<style>
  .diff { background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-md); box-shadow: var(--shadow-1); overflow: hidden; }
  .head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; padding: var(--space-3) var(--space-4); border-bottom: 1px solid var(--border); }
  .sum { display: flex; align-items: center; gap: var(--space-3); }
  .branch { font: var(--fs-xs) var(--font-mono); color: var(--text-muted); }
  .stat { display: flex; align-items: center; gap: var(--space-2); font-size: var(--fs-xs); }
  .plus { color: var(--diff-add); font-weight: 600; }
  .minus { color: var(--diff-del); font-weight: 600; }
  .bar { display: inline-flex; gap: 2px; margin-left: var(--space-1); }
  .bar i { width: 9px; height: 9px; border-radius: 2px; }
  .bar i.add { background: var(--diff-add); }
  .bar i.del { background: var(--diff-del); }
  .open { margin-left: var(--space-2); padding: 3px var(--space-3); background: none; border: 1px solid var(--border-strong); border-radius: var(--radius-pill); color: var(--text-muted); font-size: var(--fs-xs); cursor: pointer; transition: border-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard); }
  .open:hover { border-color: var(--accent-strong); color: var(--text); }
  ul { list-style: none; margin: 0; padding: 0; }
  li + li { border-top: 1px solid var(--border); }
  .file { width: 100%; display: flex; align-items: center; gap: var(--space-2); padding: var(--space-2) var(--space-4); background: none; border: 0; text-align: left; cursor: pointer; font-size: var(--fs-xs); transition: background-color var(--dur-fast) var(--ease-standard); }
  .file:hover { background: var(--surface-sunken); }
  .file code { flex: 1; font: var(--fs-xs) var(--font-mono); color: var(--text); }
  .chev { width: 14px; height: 14px; fill: none; stroke: var(--text-muted); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-base) var(--ease-out); }
  .chev.open { transform: rotate(90deg); }
  .hunk { border-top: 1px solid var(--border); font: var(--fs-xs) / 1.7 var(--font-mono); overflow-x: auto; }
  .row { display: flex; padding: 0 var(--space-4) 0 0; white-space: pre; }
  .row .sign { width: 28px; flex: none; text-align: center; opacity: 0.7; }
  .row.add { background: var(--diff-add-bg); color: var(--diff-add); }
  .row.del { background: var(--diff-del-bg); color: var(--diff-del); }
  .row.ctx { color: var(--text-muted); }
  .row code { font: inherit; }
</style>
