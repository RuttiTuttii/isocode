<script lang="ts">
  // a python script of code mode (run_script): header with counters, the folded body holds the code with highlighting,
  // the tool calls the script made (rows, like in a sub-agent) and what it printed
  import type { Inspectable, ScriptBlock } from "../../../lib/chat";
  import { highlight } from "../../../lib/markdown";
  import Collapse from "../../kit/Collapse.svelte";
  import CopyButton from "../../kit/CopyButton.svelte";
  import Icon from "../../kit/Icon.svelte";
  import Spinner from "../../kit/Spinner.svelte";
  import { fmtSec, plural } from "../../kit/format";
  import BlockList from "../BlockList.svelte";

  interface Props {
    data: ScriptBlock;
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
  // while it runs the counter is the number of rows inside, the final one comes with script_finished
  const calls = $derived(data.status === "running" ? data.blocks.filter((b) => b.kind === "toolcall" || b.kind === "mcp").length : data.toolCalls);

  let userOpen = $state<boolean | null>(null);
  let codeOpen = $state(false);
  const open = $derived(userOpen ?? false);
  const uid = $derived("script-" + data.id);
  const codeId = $derived("script-code-" + data.id);
  const lineCount = $derived(data.code.split("\n").length);
  const html = $derived(highlight(data.code, "python"));
  // the first line that is not a comment says what the script is about
  const title = $derived(data.code.split("\n").map((l) => l.trim()).find((l) => l && !l.startsWith("#")) ?? "скрипт");
  const statusLabel = $derived(data.status === "running" ? "идёт" : data.status === "done" ? "готово" : "ошибка");
</script>

<section class="script is-{data.status}">
  <button type="button" class="head" aria-expanded={open} aria-controls={uid} onclick={() => (userOpen = !open)}>
    <span class="state">
      {#if data.status === "running"}<Spinner size={13} label="Скрипт работает" />
      {:else if data.status === "done"}<span class="ok"><Icon name="check" size={14} ink label="Готово" /></span>
      {:else}<span class="err"><Icon name="alert" size={14} label="Ошибка" /></span>{/if}
    </span>
    <span class="titles">
      <span class="line"><b>{title}</b><em>python</em></span>
      <small>
        {statusLabel} · {calls} {plural(calls, "вызов", "вызова", "вызовов")} · {fmtSec(elapsed)}
      </small>
    </span>
    <span class="chev" class:turned={open}><Icon name="chevron-right" size={12} /></span>
  </button>
  {#if data.status === "running"}<span class="bar m-shimmer" aria-hidden="true"></span>{/if}
  <Collapse {open} id={uid}>
    <div class="inside">
      <div class="codehead">
        <button type="button" class="codebtn" aria-expanded={codeOpen} aria-controls={codeId} onclick={() => (codeOpen = !codeOpen)}>
          <span class="chev" class:turned={codeOpen}><Icon name="chevron-right" size={12} /></span>
          Код, {lineCount} {plural(lineCount, "строка", "строки", "строк")}
        </button>
        <CopyButton text={data.code} label="Копировать код" />
      </div>
      <Collapse open={codeOpen} id={codeId}>
        <pre class="code"><code class="hljs">{@html html}</code></pre>
      </Collapse>
      <BlockList blocks={data.blocks} {oninspect} {onpick} {onmerge} {onstop} />
      {#if data.status === "error" && data.error}<p class="errtext">{data.error}</p>{/if}
      {#if data.result.length}
        <pre class="result" aria-label="Вывод скрипта">{data.result.join("\n")}</pre>
      {:else if data.status === "done" && data.summary}<p class="summary">{data.summary}</p>{/if}
    </div>
  </Collapse>
</section>

<style>
  .script { position: relative; background: color-mix(in srgb, var(--surface-sunken) 55%, transparent); border: 1px solid var(--border); border-radius: var(--radius-lg); overflow: hidden; }
  .script.is-error { border-color: var(--danger); }
  .head { width: 100%; display: flex; align-items: center; gap: var(--space-3); padding: var(--space-2) var(--space-3); background: none; border: 0; color: var(--text); text-align: left; cursor: pointer; }
  .head:focus-visible { box-shadow: inset var(--ring); }
  .state { display: inline-flex; flex: none; width: 18px; justify-content: center; }
  .ok { display: inline-flex; color: var(--success); }
  .err { display: inline-flex; color: var(--danger); }
  .titles { display: flex; flex-direction: column; flex: 1; min-width: 0; gap: 2px; }
  .line { display: flex; align-items: baseline; gap: var(--space-2); min-width: 0; }
  .line b { font-family: var(--font-mono); font-weight: 500; font-size: var(--fs-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .line em { flex: none; font-style: normal; color: var(--text-faint); font-size: var(--fs-2xs); text-transform: uppercase; letter-spacing: var(--tracking-label); }
  small { color: var(--text-muted); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }
  .chev { display: inline-flex; flex: none; color: var(--text-muted); transition: transform var(--dur-base) var(--ease-out); }
  .chev.turned { transform: rotate(90deg); }
  .bar { position: absolute; left: 0; right: 0; bottom: 0; height: 2px; }
  .inside { padding: var(--space-2) var(--space-4) var(--space-4) var(--space-5); margin-left: 9px; border-left: 2px solid var(--border); display: flex; flex-direction: column; gap: var(--space-3); }
  .codehead { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
  .codebtn { display: inline-flex; align-items: center; gap: var(--space-1); padding: 0; background: none; border: 0; color: var(--text-muted); font-size: var(--fs-xs); cursor: pointer; }
  .codebtn:focus-visible { box-shadow: var(--ring); border-radius: var(--radius-sm); }
  .code, .result { margin: 0; padding: var(--space-3); background: var(--surface-sunken); border: 1px solid var(--border); border-radius: var(--radius-md); font-family: var(--font-mono); font-size: var(--fs-xs); line-height: 1.5; overflow-x: auto; white-space: pre; }
  .code code { background: none; padding: 0; color: var(--text); }
  .result { max-height: 240px; overflow: auto; color: var(--text); }
  .code :global(.hljs-keyword), .code :global(.hljs-built_in) { color: var(--term-info); }
  .code :global(.hljs-string), .code :global(.hljs-regexp) { color: var(--term-ok); }
  .code :global(.hljs-number), .code :global(.hljs-literal), .code :global(.hljs-symbol) { color: var(--term-warn); }
  .code :global(.hljs-comment) { color: var(--term-dim); font-style: italic; }
  .code :global(.hljs-title), .code :global(.hljs-function) { color: var(--term-prompt); }
  .summary, .errtext { margin: 0; font-size: var(--fs-xs); color: var(--text-muted); overflow-wrap: anywhere; }
  .errtext { color: var(--danger); white-space: pre-wrap; }
</style>
