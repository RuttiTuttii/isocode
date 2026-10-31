<script lang="ts">
  // a piece of a file or of an output that the agent showed. terminal and output are a dark console panel with ANSI
  // colors, files and diffs sit on the raised surface with a line number column. shows 12 lines with a fading mask,
  // "ещё N строк" unfolds the rest (grid rows), long snippets render in chunks so 2000 lines stay smooth
  import type { SnippetData, SnippetKind } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Chip from "../../kit/Chip.svelte";
  import CopyButton from "../../kit/CopyButton.svelte";
  import Icon from "../../kit/Icon.svelte";
  import IconButton from "../../kit/IconButton.svelte";
  import { fmtInt, plural } from "../../kit/format";
  import type { IconName } from "../../kit/icons";
  import { parseAnsi, stripAnsi, type AnsiRun } from "./ansi";
  import { ms } from "../../kit/motion";

  interface Props {
    data: SnippetData;
    onopen?: (path: string) => void;
    onrefresh?: (id: string) => void;
  }
  let { data, onopen, onrefresh }: Props = $props();

  const PEEK = 12;
  const CHUNK = 300;

  const KINDS: Record<SnippetKind, { label: string; icon: IconName }> = {
    terminal: { label: "терминал", icon: "terminal" },
    "file:new": { label: "новый файл", icon: "file-plus" },
    "file:excerpt": { label: "фрагмент файла", icon: "file-cut" },
    diff: { label: "diff", icon: "diff" },
    output: { label: "вывод", icon: "output" }
  };

  const kind = $derived(KINDS[data.kind]);
  const dark = $derived(data.kind === "terminal" || data.kind === "output");
  const isFile = $derived(data.kind === "file:new" || data.kind === "file:excerpt");
  const runs = $derived(parseAnsi(data.lines));
  const plain = $derived(data.lines.map(stripAnsi).join("\n"));

  // "src/app.py:40-60" from the numbers, whatever order or gaps they have
  const source = $derived.by(() => {
    const nums = data.numbers.filter((n) => Number.isFinite(n) && n > 0);
    if (dark || nums.length === 0) return data.source;
    const lo = Math.min(...nums), hi = Math.max(...nums);
    return lo === hi ? `${data.source}:${lo}` : `${data.source}:${lo}-${hi}`;
  });

  let shut = $state(false); // the whole body folded by "Свернуть"
  let more = $state(false); // all lines instead of the first 12
  // the rest starts with one screenful, enough for the unfold to look real; the remainder arrives in chunks
  // after the unfold, one chunk per frame, so the click answers at once and 2000 lines never block
  const FIRST = PEEK + 12;
  let limit = $state(FIRST);
  let scroller: HTMLDivElement | undefined = $state();

  const total = $derived(data.lines.length);
  const hidden = $derived(Math.max(0, total - PEEK));

  $effect(() => {
    if (!more) {
      limit = FIRST;
      if (scroller) scroller.scrollTop = 0;
      return;
    }
    let raf = 0;
    const grow = () => {
      limit = Math.min(total, limit + CHUNK);
      if (limit < total) raf = requestAnimationFrame(grow);
    };
    const wait = setTimeout(() => (raf = requestAnimationFrame(grow)), ms("--dur-slow"));
    return () => {
      clearTimeout(wait);
      cancelAnimationFrame(raf);
    };
  });

  const head = $derived(runs.slice(0, PEEK));
  const tail = $derived(runs.slice(PEEK, Math.min(limit, total)));

  function lineClass(i: number): string {
    if (data.kind !== "diff") return "";
    const t = stripAnsi(data.lines[i] ?? "");
    if (t.startsWith("+") && !t.startsWith("+++")) return "d-add";
    if (t.startsWith("-") && !t.startsWith("---")) return "d-del";
    if (t.startsWith("@@")) return "d-hunk";
    return "";
  }
  // a jump in the numbers (grep hits) gets a thin dashed divider
  const gap = (i: number) => i > 0 && (data.numbers[i] ?? 0) !== (data.numbers[i - 1] ?? 0) + 1;
</script>

{#snippet row(line: AnsiRun[], i: number)}
  <div class="ln {lineClass(i)}" class:gap={!dark && gap(i)}>
    {#if !dark}<span class="no">{data.numbers[i] ?? ""}</span>{/if}
    <span class="tx">{#each line as r, j (j)}<span
          class={dark && r.color ? `a-${r.color}` : undefined}
          class:b={dark && r.bold}
          class:d={dark && r.dim}
          class:it={dark && r.italic}
          class:u={dark && r.underline}>{r.text}</span
        >{/each}</span>
  </div>
{/snippet}

<section class="snip" class:dark aria-label="{kind.label}: {data.title}">
  <header class="head">
    <span class="kic"><Icon name={kind.icon} size={14} /></span>
    <span class="kind">{kind.label}</span>
    <span class="title">{data.title}</span>
    <span class="x-src"><Chip mono title={source}>{source}</Chip></span>
    <span class="tools">
      {#if isFile && onopen}
        <IconButton icon="open" label="Открыть файл" onclick={() => onopen?.(data.source)} />
      {/if}
      <CopyButton text={plain} compact />
      <IconButton
        icon={shut ? "chevron-down" : "chevron-up"}
        label={shut ? "Развернуть" : "Свернуть"}
        aria-expanded={!shut}
        onclick={() => (shut = !shut)}
      />
    </span>
  </header>

  <div class="fold" class:shut>
    <div class="fold-in">
      {#if data.stale}
        <div class="stale">
          <Icon name="warn" size={14} />
          <span>Файл изменился после показа</span>
          {#if onrefresh}<Button size="sm" variant="ghost" icon="refresh" onclick={() => onrefresh?.(data.id)}>Показать заново</Button>{/if}
        </div>
      {/if}
      <div class="clip" class:peeked={hidden > 0 && !more}>
        <div bind:this={scroller} class="x-scroll" class:capped={more}>
          <div class="code" role="presentation">
            {#each head as line, i (i)}{@render row(line, i)}{/each}
            {#if hidden > 0}
              <div class="rest" class:open={more} inert={!more}>
                <div class="rest-in">
                  {#each tail as line, k (k)}{@render row(line, PEEK + k)}{/each}
                </div>
              </div>
            {/if}
            {#if total === 0}<div class="ln"><span class="tx empty">пусто</span></div>{/if}
          </div>
        </div>
        <span class="mask" aria-hidden="true"></span>
      </div>
      {#if hidden > 0 || data.truncated}
        <footer class="foot">
          {#if hidden > 0}
            <button type="button" class="more" aria-expanded={more} onclick={() => (more = !more)}>
              <span class="chev" class:turned={more}><Icon name="chevron-down" size={12} /></span>
              {more ? "Скрыть" : `ещё ${fmtInt(hidden)} ${plural(hidden, "строка", "строки", "строк")}`}
            </button>
          {/if}
          {#if data.truncated}<span class="trunc">Показаны первые 400 строк</span>{/if}
        </footer>
      {/if}
    </div>
  </div>
</section>

<style>
  .snip {
    --bgc: var(--surface-raised);
    --barc: var(--surface);
    --fgc: var(--text);
    --mutc: var(--text-muted);
    --linec: var(--border);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--bgc);
    color: var(--fgc);
    overflow: hidden;
  }
  .dark { --bgc: var(--term-bg); --barc: var(--term-bar); --fgc: var(--term-fg); --mutc: var(--term-dim); --linec: var(--term-border); border-color: var(--term-border); }
  .head {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    height: 36px;
    padding: 0 var(--space-1) 0 var(--space-3);
    border-bottom: 1px solid var(--linec);
    background: var(--barc);
  }
  .kic { display: inline-flex; color: var(--mutc); }
  .kind { flex: none; font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--mutc); }
  .title { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font: 600 var(--fs-sm) / 1 var(--font-sans); }
  .x-src { display: inline-flex; min-width: 0; flex: 0 1 auto; max-width: 45%; }
  .dark .x-src :global(.chip) { --c: var(--term-dim); --w: transparent; }
  .tools { display: inline-flex; align-items: center; margin-left: auto; flex: none; }
  .dark .tools :global(button) { color: var(--term-dim); }
  .dark .tools :global(button:hover) { color: var(--term-fg); background: color-mix(in oklab, var(--term-fg) 10%, transparent); }

  /* "Свернуть" folds the whole body */
  .fold { display: grid; grid-template-rows: 1fr; transition: grid-template-rows var(--dur-slow) var(--ease-out); }
  .fold.shut { grid-template-rows: 0fr; transition: grid-template-rows var(--dur-base) var(--ease-in); }
  .fold-in { min-height: 0; overflow: hidden; }

  .stale {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: 36px;
    padding: 2px var(--space-2) 2px var(--space-3);
    background: var(--warning-soft);
    color: var(--warning);
    font-size: var(--fs-xs);
  }
  .stale span { flex: 1; }

  /* peek: 12 lines always, the rest unfolds through grid rows; after the unfold the body scrolls inside 480px */
  .clip { position: relative; }
  .x-scroll { overflow: hidden; }
  .x-scroll.capped { max-height: 480px; overflow: auto; }
  .rest { display: grid; grid-template-rows: 0fr; transition: grid-template-rows var(--dur-base) var(--ease-in); }
  .rest.open { grid-template-rows: 1fr; transition: grid-template-rows var(--dur-slow) var(--ease-out); }
  .rest-in { min-height: 0; overflow: hidden; }
  .code { padding: var(--space-2) 0; font: 400 var(--fs-xs) / 20px var(--font-mono); font-variant-numeric: tabular-nums; }
  .ln { display: flex; min-height: 20px; padding-right: var(--space-3); }
  .dark .ln { padding-left: var(--space-3); }
  .no {
    flex: none;
    width: 52px;
    padding-right: var(--space-3);
    color: var(--text-faint);
    text-align: right;
    -webkit-user-select: none;
    user-select: none;
  }
  .tx { flex: 1; min-width: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
  .empty { color: var(--mutc); }
  .gap { border-top: 1px dashed var(--border); }
  .d-add { background: var(--diff-add-bg); }
  .d-add .tx { color: var(--diff-add); }
  .d-del { background: var(--diff-del-bg); }
  .d-del .tx { color: var(--diff-del); }
  .d-hunk .tx { color: var(--info); }
  .mask {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 56px;
    background: linear-gradient(to bottom, transparent, var(--bgc));
    pointer-events: none;
    opacity: 0;
    transition: opacity var(--dur-base) var(--ease-standard);
  }
  .peeked .mask { opacity: 1; }

  .foot {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: 32px;
    padding: 0 var(--space-3);
    border-top: 1px solid var(--linec);
    color: var(--mutc);
    font-size: var(--fs-xs);
  }
  .more {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 var(--space-2);
    margin-left: calc(var(--space-2) * -1);
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--fgc);
    font: 500 var(--fs-xs) / 1 var(--font-sans);
    cursor: pointer;
  }
  .more:hover { background: color-mix(in oklab, var(--fgc) 8%, transparent); }
  .more:focus-visible { box-shadow: var(--ring); }
  .chev { display: inline-flex; transition: transform var(--dur-base) var(--ease-out); }
  .chev.turned { transform: rotate(180deg); }
  .trunc { margin-left: auto; }

  /* ansi palette, only the terminal tokens */
  .a-fg { color: var(--term-fg); }
  .a-dim { color: var(--term-dim); }
  .a-err { color: var(--term-err); }
  .a-ok { color: var(--term-ok); }
  .a-warn { color: var(--term-warn); }
  .a-info { color: var(--term-info); }
  .a-prompt { color: var(--term-prompt); }
  .b { font-weight: 700; }
  .d { opacity: 0.6; }
  .it { font-style: italic; }
  .u { text-decoration: underline; }
</style>
