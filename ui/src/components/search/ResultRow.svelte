<script lang="ts">
  // one line of the palette: a task, a reply, a diff file or a terminal command, or the "show more" row of a group
  import { AUTHOR_LABEL, STATUS_LABEL, formatDuration, formatWhen, type SearchItem } from "../../lib/search";
  import Highlight from "./Highlight.svelte";
  import Icon from "./Icon.svelte";
  import PathLabel from "./PathLabel.svelte";

  interface Props {
    id: string;
    selected: boolean;
    now: number;
    item?: SearchItem;
    // set for the "show more" row
    more?: string;
    onpick: () => void;
    onhover: () => void;
  }

  let { id, selected, now, item, more, onpick, onhover }: Props = $props();
  const when = $derived(item ? formatWhen(item.at, now) : "");
  const author = $derived(item?.author ? AUTHOR_LABEL[item.author] : "");
</script>

<!-- the combobox keeps focus in the input, so the option is not focusable: arrows and Enter drive it -->
<!-- svelte-ignore a11y_click_events_have_key_events -->
<div {id} class="opt" class:more-row={!!more} role="option" aria-selected={selected} tabindex="-1" onclick={onpick} onpointermove={onhover}>
  {#if more}
    <span class="ki" aria-hidden="true"><Icon name="more" size="0.875rem" /></span>
    <span class="o-tx"><span class="o-t">{more}</span></span>
    <span class="o-m"><span class="sx-kbd enter-k" aria-hidden="true">↵</span></span>
  {:else if item}
    {#if item.kind === "task"}
      <span class="ki task" aria-hidden="true"><Icon name="slash" size="0.875rem" /></span>
      <span class="o-tx">
        <span class="o-t"><Highlight text={item.title} ranges={item.match} /></span>
        <span class="o-s"><Highlight text={item.snippet ?? ""} ranges={item.snippet_match} /> · {STATUS_LABEL[item.task.status]}</span>
      </span>
    {:else if item.kind === "message"}
      <span class="ki" aria-hidden="true"><Icon name="msg" size="0.875rem" /></span>
      <span class="o-tx">
        <span class="o-t"><b>{author}:</b> <Highlight text={item.title} ranges={item.match} /></span>
        <span class="o-s">{item.task.title}{item.target.view === "review" ? " · вердикт ревью" : ""} · {when}</span>
      </span>
    {:else if item.kind === "file"}
      <span class="ki" aria-hidden="true"><Icon name="file" size="0.875rem" /></span>
      <span class="o-tx">
        <span class="o-t"><PathLabel path={item.title} ranges={item.match} /></span>
        <span class="o-s">{item.task.title}</span>
      </span>
    {:else}
      <span class="ki cmd" aria-hidden="true">$</span>
      <span class="o-tx">
        <span class="o-t code"><Highlight text={item.title} ranges={item.match} /></span>
        <span class="o-s">{author} · {item.task.title}{item.duration_ms !== undefined ? ` · ${formatDuration(item.duration_ms)}` : ""}</span>
      </span>
    {/if}
    <span class="o-m">
      {#if item.kind === "task" || item.kind === "message"}
        {when}
      {:else if item.kind === "file" && item.diff}
        <span class="add">+{item.diff.add}</span><span class="del">−{item.diff.del}</span>
      {:else if item.kind === "command"}
        {#if item.exit_code === null || item.exit_code === undefined}
          <span class="exit run">идёт</span>
        {:else}
          <span class="exit" class:bad={item.exit_code !== 0}>exit {item.exit_code}</span>
        {/if}
      {/if}
      <span class="sx-kbd enter-k" aria-hidden="true">↵</span>
    </span>
  {/if}
</div>

<style>
  .opt {
    position: relative;
    display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: var(--space-3); align-items: center;
    min-height: var(--result-h); padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-sm); cursor: pointer;
    transition: background-color var(--dur-instant) var(--ease-standard);
  }
  .opt:hover { background: var(--surface); }
  .opt[aria-selected="true"] { background: var(--accent-soft); }
  .opt[aria-selected="true"]::before { content: ""; position: absolute; left: 0; top: var(--space-2); bottom: var(--space-2); width: 3px; border-radius: var(--radius-pill); background: var(--accent-strong); }
  .enter-k { visibility: hidden; }
  .opt[aria-selected="true"] .enter-k { visibility: visible; }
  .ki { width: 1.75rem; height: 1.75rem; display: grid; place-items: center; border-radius: var(--radius-sm); border: 1px solid var(--border); background: var(--surface); color: var(--text-muted); }
  .ki.task { color: var(--mark-accent); }
  .ki.cmd { background: var(--term-bg); border-color: var(--term-border); color: var(--term-prompt); font: 600 var(--fs-xs) / 1 var(--font-mono); }
  .o-tx { min-width: 0; display: grid; gap: 1px; }
  .o-t { font-size: var(--fs-sm); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .o-t.code { font: var(--fs-sm) var(--font-mono); }
  .o-t b { font-weight: 600; }
  .o-s { font-size: var(--fs-xs); color: var(--text-muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .o-m { display: inline-flex; gap: var(--space-2); align-items: center; font: var(--fs-xs) var(--font-mono); color: var(--text-muted); font-variant-numeric: tabular-nums; }
  .add { color: var(--diff-add); }
  .del { color: var(--diff-del); }
  .exit { padding: 1px var(--space-1); border-radius: var(--radius-xs); background: var(--success-soft); color: var(--success); }
  .exit.bad { background: var(--danger-soft); color: var(--danger); }
  .exit.run { background: var(--surface-sunken); color: var(--text-muted); }
  .more-row { min-height: calc(var(--result-h) - var(--space-3)); color: var(--accent-text); }
  .more-row .o-t { font-size: var(--fs-sm); }
  .more-row .ki { border-style: dashed; background: transparent; color: var(--accent-text); }
</style>
