<script lang="ts">
  // a collapsible console card: live output streams in line by line, status icon morphs on finish
  import { tick } from "svelte";
  import type { TerminalBlock } from "../../lib/chat";
  import Collapse from "../ui/Collapse.svelte";
  import AgentMark from "../ui/AgentMark.svelte";

  interface Props {
    block: TerminalBlock;
    oninspect?: (block: TerminalBlock) => void;
  }

  let { block, oninspect }: Props = $props();

  let open = $state(true);
  let userToggled = $state(false);
  let body = $state<HTMLDivElement>();
  let copied = $state(false);

  // stay open while the command runs, fold successful ones away unless the user took over
  $effect(() => {
    if (!userToggled && block.status === "ok") open = false;
    if (!userToggled && block.status === "error") open = true;
  });

  // follow the tail as new lines arrive
  $effect(() => {
    void block.lines.length;
    void tick().then(() => body?.scrollTo({ top: body.scrollHeight }));
  });

  function toggle() {
    userToggled = true;
    open = !open;
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(block.lines.map((l) => l.text).join("\n"));
      copied = true;
      setTimeout(() => (copied = false), 1400);
    } catch {
      // clipboard can be blocked in some webviews, silently ignore
    }
  }

  const mark = $derived(block.status === "running" ? "running" : block.status === "ok" ? "done" : "error");
</script>

<div class="term" class:error={block.status === "error"} class:running={block.status === "running"}>
  <div class="bar">
    <button class="head m-press" onclick={toggle} aria-expanded={open}>
      <svg class="chev" class:open viewBox="0 0 16 16" aria-hidden="true"><path d="M6 4l4 4-4 4" /></svg>
      <AgentMark state={mark} size={20} />
      <code class="cmd"><b>$</b> {block.command}</code>
    </button>
    <div class="meta">
      {#if block.status === "running"}<span class="time">{block.seconds.toFixed(1)}с</span>
      {:else}<span class="time">{block.seconds.toFixed(1)}с</span><span class="exit" class:bad={block.exitCode !== 0}>exit {block.exitCode}</span>{/if}
      <button class="icon m-press" onclick={copy} aria-label="копировать вывод" title="копировать">
        {#if copied}
          <svg viewBox="0 0 16 16" class="ok"><path d="M3.5 8.5l3 3 6-7" /></svg>
        {:else}
          <svg viewBox="0 0 16 16"><rect x="5.5" y="5.5" width="8" height="8" rx="2" /><path d="M10.5 5.5v-1a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v4a2 2 0 0 0 2 2h1" /></svg>
        {/if}
      </button>
      <button class="icon m-press" onclick={() => oninspect?.(block)} aria-label="подробности" title="подробности">
        <svg viewBox="0 0 16 16"><path d="M9.5 2.5h4v4M13.5 2.5l-5 5M7 3.5H4a1.5 1.5 0 0 0-1.5 1.5v7A1.5 1.5 0 0 0 4 13.5h7a1.5 1.5 0 0 0 1.5-1.5V9" /></svg>
      </button>
    </div>
  </div>
  <Collapse {open}>
    <div class="body" bind:this={body}>
      {#each block.lines as line, i (i)}
        <div class="ln {line.kind} m-token">{line.text || " "}</div>
      {/each}
      {#if block.status === "running"}<div class="ln dim m-caret">выполняется</div>{/if}
    </div>
  </Collapse>
</div>

<style>
  .term { background: var(--term-bg); color: var(--term-fg); border: 1px solid var(--term-border); border-radius: var(--radius-md); box-shadow: var(--shadow-2); overflow: hidden; transition: border-color var(--dur-base) var(--ease-standard), box-shadow var(--dur-base) var(--ease-standard); }
  .term.running { border-color: color-mix(in srgb, var(--accent) 45%, var(--term-border)); box-shadow: var(--shadow-2), 0 0 0 1px color-mix(in srgb, var(--accent) 18%, transparent); }
  .term.error { border-color: color-mix(in srgb, var(--term-err) 55%, var(--term-border)); }
  .bar { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); background: var(--term-bar); padding-right: var(--space-2); }
  .head { flex: 1; min-width: 0; display: flex; align-items: center; gap: var(--space-2); padding: var(--space-2) var(--space-3); background: none; border: 0; color: inherit; text-align: left; cursor: pointer; }
  .chev { width: 14px; height: 14px; flex: none; fill: none; stroke: var(--term-dim); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-base) var(--ease-out); }
  .chev.open { transform: rotate(90deg); }
  .cmd { font: var(--fs-sm) var(--font-mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .cmd b { color: var(--term-prompt); font-weight: 400; margin-right: 4px; }
  .meta { display: flex; align-items: center; gap: var(--space-2); flex: none; font: var(--fs-xs) var(--font-mono); color: var(--term-dim); }
  .exit { padding: 1px 7px; border-radius: var(--radius-pill); background: color-mix(in srgb, var(--term-ok) 16%, transparent); color: var(--term-ok); }
  .exit.bad { background: color-mix(in srgb, var(--term-err) 18%, transparent); color: var(--term-err); }
  .icon { display: grid; place-items: center; width: 26px; height: 26px; background: none; border: 0; border-radius: var(--radius-sm); color: var(--term-dim); cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard); }
  .icon:hover { background: color-mix(in srgb, var(--term-fg) 10%, transparent); color: var(--term-fg); }
  .icon svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
  .icon svg.ok { stroke: var(--term-ok); }
  .body { max-height: 280px; overflow: auto; padding: var(--space-3) var(--space-4) var(--space-4); border-top: 1px solid var(--term-border); font: var(--fs-xs) / 1.65 var(--font-mono); }
  .ln { white-space: pre-wrap; word-break: break-word; }
  .ln.dim { color: var(--term-dim); }
  .ln.ok { color: var(--term-ok); }
  .ln.err { color: var(--term-err); }
  .ln.warn { color: var(--term-warn); }
  .ln.info { color: var(--term-info); }
</style>
