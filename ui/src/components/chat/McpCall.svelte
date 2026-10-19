<script lang="ts">
  // a call to an MCP sidecar. the status icon is the live mark: it pings while the call is out, then turns into a check,
  // a cross, or an amber slash when the circuit breaker answered with a built-in fallback
  import type { McpBlock } from "../../lib/chat";
  import AgentMark from "../ui/AgentMark.svelte";
  import Collapse from "../ui/Collapse.svelte";

  interface Props {
    block: McpBlock;
    oninspect?: (block: McpBlock) => void;
  }

  let { block, oninspect }: Props = $props();

  let userOpen = $state<boolean | null>(null);
  const open = $derived(userOpen ?? block.status === "fallback");
  const mark = $derived(block.status === "calling" ? "calling" : block.status === "ok" ? "done" : block.status === "error" ? "error" : "waiting");
</script>

<div class="mcp s-{block.status}">
  <div class="row">
    <button class="head m-press" onclick={() => (userOpen = !open)} aria-expanded={open}>
      <AgentMark state={mark} size={20} />
      <span class="server">{block.server}</span>
      <code class="tool">{block.tool}</code>
      <span class="args">{block.args}</span>
    </button>
    <div class="meta">
      {#if block.status === "fallback"}<span class="tag warn">fallback</span>{/if}
      <span class="time t-num">{block.seconds.toFixed(1)}с</span>
      <button class="icon m-press" onclick={() => oninspect?.(block)} aria-label="подробности" title="подробности">
        <svg viewBox="0 0 16 16"><path d="M9.5 2.5h4v4M13.5 2.5l-5 5M7 3.5H4a1.5 1.5 0 0 0-1.5 1.5v7A1.5 1.5 0 0 0 4 13.5h7a1.5 1.5 0 0 0 1.5-1.5V9" /></svg>
      </button>
    </div>
  </div>
  <Collapse {open}>
    <div class="body">
      {#if block.fallback}<p class="note">{block.fallback}</p>{/if}
      {#each block.result as line, i (i)}<div class="ln">{line}</div>{/each}
    </div>
  </Collapse>
</div>

<style>
  .mcp { background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-md); box-shadow: var(--shadow-1); overflow: hidden; transition: border-color var(--dur-slow) var(--ease-standard); }
  .mcp.s-calling { border-color: color-mix(in srgb, var(--mark-accent) 45%, var(--border)); }
  .mcp.s-fallback { border-color: color-mix(in srgb, var(--mark-warn) 50%, var(--border)); }
  .mcp.s-error { border-color: color-mix(in srgb, var(--mark-err) 50%, var(--border)); }
  .row { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); padding-right: var(--space-2); }
  .head { flex: 1; min-width: 0; display: flex; align-items: center; gap: var(--space-2); padding: var(--space-2) var(--space-3); background: none; border: 0; text-align: left; cursor: pointer; }
  .server { font-size: var(--fs-xs); font-weight: 600; padding: 1px 8px; border-radius: var(--radius-pill); background: var(--accent-soft); color: var(--accent-text); white-space: nowrap; }
  .tool { font: var(--fs-xs) var(--font-mono); }
  .args { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-muted); font: var(--fs-xs) var(--font-mono); }
  .meta { display: flex; align-items: center; gap: var(--space-2); flex: none; color: var(--text-faint); font-size: var(--fs-xs); }
  .tag.warn { padding: 1px 7px; border-radius: var(--radius-pill); background: var(--warning-soft); color: var(--warning); }
  .icon { display: grid; place-items: center; width: 26px; height: 26px; background: none; border: 0; border-radius: var(--radius-sm); color: var(--text-faint); cursor: pointer; }
  .icon:hover { background: var(--surface-sunken); color: var(--text); }
  .icon svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
  .body { padding: var(--space-2) var(--space-4) var(--space-3); border-top: 1px solid var(--border); font: var(--fs-xs) / 1.65 var(--font-mono); color: var(--text-muted); }
  .note { margin: 0 0 var(--space-2); font: var(--fs-xs) var(--font-sans); color: var(--warning); }
</style>
