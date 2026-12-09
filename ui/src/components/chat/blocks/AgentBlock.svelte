<script lang="ts">
  // a sub-agent started by agent_run: header with the task, status and counters, the folded body holds its own tool calls.
  // parallel agents are separate blocks in a row, each ticks its own timer
  import type { AgentBlock, Inspectable } from "../../../lib/chat";
  import Collapse from "../../kit/Collapse.svelte";
  import Icon from "../../kit/Icon.svelte";
  import Spinner from "../../kit/Spinner.svelte";
  import { fmtK, fmtSec, plural } from "../../kit/format";
  import BlockList from "../BlockList.svelte";

  interface Props {
    data: AgentBlock;
    oninspect: (item: Inspectable) => void;
    onpick: (id: string) => void;
    onmerge: () => void;
    onstop: () => void;
  }
  let { data, oninspect, onpick, onmerge, onstop }: Props = $props();

  let now = $state(performance.now());
  $effect(() => {
    if (data.status !== "running") return;
    const timer = setInterval(() => (now = performance.now()), 500);
    return () => clearInterval(timer);
  });
  const elapsed = $derived(data.status === "running" ? Math.max(0, (now - data.startedAt) / 1000) : data.seconds);
  // the counter of a running agent is the number of rows inside, the final one comes with agent_finished
  const calls = $derived(data.status === "running" ? data.blocks.filter((b) => b.kind === "toolcall" || b.kind === "mcp").length : data.toolCalls);

  let userOpen = $state<boolean | null>(null);
  const open = $derived(userOpen ?? false);
  const uid = $derived(`agent-${data.id}`);
  const kindLabel = $derived(data.agentKind === "explore" ? "разведка" : "задача");
  const statusLabel = $derived(data.status === "running" ? "идёт" : data.status === "done" ? "готово" : "ошибка");
</script>

<section class="agent is-{data.status}">
  <button type="button" class="head" aria-expanded={open} aria-controls={uid} onclick={() => (userOpen = !open)}>
    <span class="state">
      {#if data.status === "running"}<Spinner size={13} label="Агент работает" />
      {:else if data.status === "done"}<span class="ok"><Icon name="check" size={14} ink label="Готово" /></span>
      {:else}<span class="err"><Icon name="alert" size={14} label="Ошибка" /></span>{/if}
    </span>
    <span class="titles">
      <span class="line"><b>{data.description}</b><em>{kindLabel}</em></span>
      <small>
        {statusLabel} · {calls} {plural(calls, "вызов", "вызова", "вызовов")}
        {#if data.status !== "running"} · {fmtK(data.tokens)} ток.{/if}
        · {fmtSec(elapsed)}
      </small>
    </span>
    <span class="chev" class:turned={open}><Icon name="chevron-right" size={12} /></span>
  </button>
  {#if data.status === "running"}<span class="bar m-shimmer" aria-hidden="true"></span>{/if}
  <Collapse {open} id={uid}>
    <div class="inside">
      <BlockList blocks={data.blocks} {oninspect} {onpick} {onmerge} {onstop} />
      {#if data.status === "error" && data.error}<p class="errtext">{data.error}</p>
      {:else if data.status === "done" && data.summary}<p class="summary">{data.summary}</p>{/if}
    </div>
  </Collapse>
</section>

<style>
  .agent { position: relative; background: color-mix(in srgb, var(--surface-sunken) 55%, transparent); border: 1px solid var(--border); border-radius: var(--radius-lg); overflow: hidden; }
  .agent.is-error { border-color: var(--danger); }
  .head { width: 100%; display: flex; align-items: center; gap: var(--space-3); padding: var(--space-2) var(--space-3); background: none; border: 0; color: var(--text); text-align: left; cursor: pointer; }
  .head:focus-visible { box-shadow: inset var(--ring); }
  .state { display: inline-flex; flex: none; width: 18px; justify-content: center; }
  .ok { display: inline-flex; color: var(--success); }
  .err { display: inline-flex; color: var(--danger); }
  .titles { display: flex; flex-direction: column; flex: 1; min-width: 0; gap: 2px; }
  .line { display: flex; align-items: baseline; gap: var(--space-2); min-width: 0; }
  .line b { font-size: var(--fs-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .line em { flex: none; font-style: normal; color: var(--text-faint); font-size: var(--fs-2xs); text-transform: uppercase; letter-spacing: var(--tracking-label); }
  small { color: var(--text-muted); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }
  .chev { display: inline-flex; flex: none; color: var(--text-muted); transition: transform var(--dur-base) var(--ease-out); }
  .chev.turned { transform: rotate(90deg); }
  .bar { position: absolute; left: 0; right: 0; bottom: 0; height: 2px; }
  .inside { padding: var(--space-2) var(--space-4) var(--space-4) var(--space-5); margin-left: 9px; border-left: 2px solid var(--border); display: flex; flex-direction: column; gap: var(--space-3); }
  .summary, .errtext { margin: 0; font-size: var(--fs-xs); color: var(--text-muted); overflow-wrap: anywhere; }
  .errtext { color: var(--danger); }
</style>
