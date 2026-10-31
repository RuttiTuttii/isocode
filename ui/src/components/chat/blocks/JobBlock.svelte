<script lang="ts">
  // a background job as a console panel: "job1 · cmd", live status, time, "Остановить" while it runs.
  // the tail of the output follows new lines until the person scrolls up; then a floating "К концу" brings it back
  import { tick } from "svelte";
  import type { JobData } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Icon from "../../kit/Icon.svelte";
  import { fmtSec } from "../../kit/format";
  import { enter, leave, ms } from "../../kit/motion";
  import { parseAnsi } from "./ansi";

  interface Props {
    data: JobData;
    onkill?: (job: string) => void;
  }
  let { data, onkill }: Props = $props();

  let body: HTMLDivElement | undefined = $state();
  let follow = $state(true);
  const runs = $derived(parseAnsi(data.lines));

  function atEnd(): boolean {
    return !body || body.scrollHeight - body.scrollTop - body.clientHeight < 24;
  }
  function toEnd(smooth: boolean) {
    if (!body) return;
    body.scrollTo({ top: body.scrollHeight, behavior: smooth && ms("--dur-base") > 10 ? "smooth" : "auto" });
  }

  // new lines keep the view at the bottom while following
  $effect(() => {
    void data.lines.length;
    if (!follow) return;
    tick().then(() => toEnd(false));
  });

  const status = $derived(
    data.state === "running"
      ? { text: "идёт", tone: "live" }
      : data.state === "killed"
        ? { text: "остановлено", tone: "warn" }
        : { text: `код ${data.code ?? 0}`, tone: (data.code ?? 0) === 0 ? "ok" : "err" }
  );
</script>

<section class="job" aria-label="Задача в фоне {data.job}">
  <header class="head">
    <Icon name="terminal" size={14} />
    <span class="id">{data.job}</span>
    <span class="dot">·</span>
    <span class="cmd" title={data.cmd}>{data.cmd}</span>
    <span class="st tn-{status.tone}" role="status">
      {#if status.tone === "live"}<span class="live m-live" aria-hidden="true"></span>{/if}
      {status.text}
    </span>
    <span class="sec">{fmtSec(data.seconds)}</span>
    {#if data.state === "running"}
      <span class="kill"><Button size="sm" variant="ghost" icon="stop" onclick={() => onkill?.(data.job)}>Остановить</Button></span>
    {/if}
  </header>
  <div class="wrap">
    <!-- the output scrolls, so it takes focus for arrow keys and PageUp/PageDown -->
    <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
    <div bind:this={body} class="body" tabindex="0" role="log" aria-label="Вывод {data.job}" onscroll={() => (follow = atEnd())}>
      {#each runs as line, i (i)}
        <div class="ln">{#each line as r, j (j)}<span class={r.color ? `a-${r.color}` : undefined} class:b={r.bold} class:d={r.dim}>{r.text}</span>{/each}</div>
      {/each}
      {#if runs.length === 0}<div class="ln a-dim">вывода пока нет</div>{/if}
    </div>
    {#if !follow}
      <button
        type="button"
        class="toend"
        in:enter={{ y: 8, scale: 0.9, curve: "--ease-spring" }}
        out:leave={{ y: 6 }}
        onclick={() => { follow = true; toEnd(true); }}
      >
        <Icon name="to-end" size={14} /> К концу
      </button>
    {/if}
  </div>
</section>

<style>
  .job { border: 1px solid var(--term-border); border-radius: var(--radius-md); background: var(--term-bg); color: var(--term-fg); overflow: hidden; }
  .head {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    height: 36px;
    padding: 0 var(--space-1) 0 var(--space-3);
    border-bottom: 1px solid var(--term-border);
    background: var(--term-bar);
    color: var(--term-dim);
    font: 400 var(--fs-xs) / 1 var(--font-mono);
  }
  .id { color: var(--term-prompt); font-weight: 600; }
  .cmd { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--term-fg); }
  .st { display: inline-flex; align-items: center; gap: 6px; font-family: var(--font-sans); }
  .st.tn-live { color: var(--term-ok); }
  .st.tn-ok { color: var(--term-ok); }
  .st.tn-err { color: var(--term-err); }
  .st.tn-warn { color: var(--term-warn); }
  .tn-live { width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
  .sec { min-width: 38px; text-align: right; font-variant-numeric: tabular-nums; }
  .kill :global(button) { color: var(--term-dim); }
  .kill :global(button:hover) { color: var(--term-err); background: color-mix(in oklab, var(--term-err) 14%, transparent); }
  .wrap { position: relative; }
  .body { height: 220px; overflow: auto; padding: var(--space-2) var(--space-3); font: 400 var(--fs-xs) / 20px var(--font-mono); }
  .body:focus-visible { box-shadow: inset var(--ring); }
  .ln { white-space: pre-wrap; overflow-wrap: anywhere; min-height: 20px; }
  .toend {
    position: absolute;
    right: var(--space-3);
    bottom: var(--space-3);
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 var(--space-3);
    border: 1px solid var(--term-border);
    border-radius: var(--radius-pill);
    background: var(--term-bar);
    color: var(--term-fg);
    font: 500 var(--fs-xs) / 1 var(--font-sans);
    box-shadow: var(--shadow-2);
    cursor: pointer;
  }
  .toend:hover { border-color: var(--term-dim); }
  .toend:focus-visible { box-shadow: var(--ring); }
  .a-fg { color: var(--term-fg); }
  .a-dim { color: var(--term-dim); }
  .a-err { color: var(--term-err); }
  .a-ok { color: var(--term-ok); }
  .a-warn { color: var(--term-warn); }
  .a-info { color: var(--term-info); }
  .a-prompt { color: var(--term-prompt); }
  .b { font-weight: 700; }
  .d { opacity: 0.6; }
</style>
