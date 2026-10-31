<script lang="ts">
  // one tool call as a 32px line. consecutive rows join into one quiet list (shared borders, no gaps).
  // running: a shimmer line under the row and a spinner; ok: a drawn check; error: a danger stripe on the left
  import type { ToolCallData } from "../../../lib/uiTypes";
  import Collapse from "../../kit/Collapse.svelte";
  import Icon from "../../kit/Icon.svelte";
  import Spinner from "../../kit/Spinner.svelte";
  import { fmtSec } from "../../kit/format";
  import { toolIcon } from "../../kit/icons";

  interface Props {
    data: ToolCallData;
    open?: boolean;
  }
  let { data, open = $bindable(false) }: Props = $props();

  const result = $derived(data.result.slice(0, 8));
  const expandable = $derived(result.length > 0 || !!data.error);
  const uid = $derived(`tool-${data.id}`);
</script>

<div class="tool-row is-{data.status}" class:open>
  <button
    type="button"
    class="x-line"
    aria-expanded={expandable ? open : undefined}
    aria-controls={expandable ? uid : undefined}
    disabled={!expandable}
    onclick={() => (open = !open)}
  >
    <span class="ic"><Icon name={toolIcon(data.tool)} size={14} /></span>
    <span class="name">{data.tool}</span>
    <span class="args" title={data.args}>{data.args}</span>
    <span class="end">
      {#if data.status === "running"}
        <Spinner size={12} label="Выполняется" />
      {:else if data.status === "ok"}
        <span class="x-ok"><Icon name="check" size={14} ink label="Готово" /></span>
      {:else}
        <span class="x-err"><Icon name="alert" size={14} label="Ошибка" /></span>
      {/if}
      <span class="sec">{fmtSec(data.seconds)}</span>
      {#if expandable}<span class="chev" class:turned={open}><Icon name="chevron-right" size={12} /></span>{/if}
    </span>
  </button>
  {#if data.status === "running"}<span class="bar m-shimmer" aria-hidden="true"></span>{/if}
  {#if expandable}
    <Collapse {open} id={uid}>
      <div class="out">
        {#if data.error}<p class="errtext">{data.error}</p>{/if}
        {#each result as r, i (i)}<div class="r">{r}</div>{/each}
      </div>
    </Collapse>
  {/if}
</div>

<style>
  .tool-row {
    position: relative;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface);
    overflow: hidden;
    transition: background-color var(--dur-base) var(--ease-standard);
  }
  /* rows that follow each other read as one list: the gap closes, borders overlap, inner corners square off */
  :global(.tool-row + .tool-row) { margin-top: -13px; border-top-left-radius: 0; border-top-right-radius: 0; }
  :global(.tool-row:has(+ .tool-row)) { border-bottom-left-radius: 0; border-bottom-right-radius: 0; }
  .x-line {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    width: 100%;
    height: 32px;
    padding: 0 var(--space-3);
    border: 0;
    background: transparent;
    color: var(--text);
    font: 400 var(--fs-xs) / 1 var(--font-sans);
    text-align: left;
    cursor: pointer;
  }
  .x-line:disabled { cursor: default; opacity: 1; }
  .x-line:hover:not(:disabled) { background: color-mix(in oklab, var(--text) 4%, transparent); }
  .x-line:focus-visible { box-shadow: inset var(--ring); }
  .ic { display: inline-flex; color: var(--text-muted); }
  .name { flex: none; font: 500 var(--fs-xs) / 1 var(--font-mono); }
  .args {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--text-muted);
    font: 400 var(--fs-xs) / 1 var(--font-mono);
  }
  .end { display: inline-flex; align-items: center; gap: var(--space-2); flex: none; color: var(--text-muted); }
  .x-ok { display: inline-flex; color: var(--success); }
  .x-err { display: inline-flex; color: var(--danger); }
  .sec { min-width: 34px; text-align: right; font: 400 var(--fs-2xs) / 1 var(--font-mono); font-variant-numeric: tabular-nums; }
  .chev { display: inline-flex; transition: transform var(--dur-base) var(--ease-out); }
  .chev.turned { transform: rotate(90deg); }
  .bar { position: absolute; left: 0; right: 0; bottom: 0; height: 2px; }
  .is-error { background: var(--danger-soft); }
  .is-error::before { content: ""; position: absolute; left: 0; top: 0; bottom: 0; width: 2px; background: var(--danger); }
  .out {
    padding: var(--space-2) var(--space-3) var(--space-3) calc(var(--space-3) + 22px);
    font: 400 var(--fs-xs) / 1.6 var(--font-mono);
    color: var(--text-muted);
  }
  .r { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .errtext { margin: 0 0 var(--space-1); color: var(--danger); white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
