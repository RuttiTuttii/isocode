<script lang="ts">
  // the context popover anchored to a ring like the composer's, and the full window compaction plaque
  import { untrack } from "svelte";
  import CompactPlaque from "../../context/CompactPlaque.svelte";
  import ContextPopover from "../../context/ContextPopover.svelte";
  import Button from "../../kit/Button.svelte";
  import Frame from "../Frame.svelte";
  import * as F from "../fixtures";

  let { st }: { st: F.DemoState } = $props();
  const s0 = untrack(() => st);

  const report = s0 === "empty" ? F.CONTEXT_FRESH : s0 === "long" ? F.CONTEXT_FULL : F.CONTEXT;
  let open = $state(true);
  let compacting = $state(s0 === "loading");
  let ring: HTMLButtonElement | null = $state(null);
  let plaque = $state(s0 === "other");
  const pct = Math.round((report.used_estimate / report.window) * 100);
</script>

<div class="list">
  <Frame title="Поповер контекста" note="наведи на строку легенды: подсветится её сегмент" kind="composer">
    {#snippet children(log)}
      <div class="dock">
        <button bind:this={ring} type="button" class="ring" aria-label="Контекст: {pct}%" aria-expanded={open} onclick={() => (open = !open)}>
          <svg width="22" height="22" viewBox="0 0 22 22" aria-hidden="true">
            <circle cx="11" cy="11" r="9" class="track" />
            <circle cx="11" cy="11" r="9" class="val" pathLength="100" stroke-dasharray="{pct} 100" />
          </svg>
          <span>{pct}%</span>
        </button>
      </div>
      <ContextPopover
        {report}
        {compacting}
        {open}
        anchor={ring}
        onclose={() => (open = false)}
        oncompact={(f) => { log("oncompact", f); compacting = true; setTimeout(() => (compacting = false), 2400); }}
      />
    {/snippet}
  </Frame>

  <Frame title="Плашка сжатия" note="появляется перед первым сжатием; Esc и «Не сейчас» дают null">
    {#snippet children(log)}
      <Button onclick={() => (plaque = true)}>Показать плашку</Button>
      <CompactPlaque
        open={plaque}
        models={s0 === "empty" ? [] : F.MODELS}
        current="deepseek/deepseek-v4.1"
        onchoose={(m) => { log("onchoose", m); plaque = false; }}
      />
    {/snippet}
  </Frame>
</div>

<style>
  .list { display: flex; flex-direction: column; gap: var(--space-6); max-width: 980px; }
  .dock { display: flex; justify-content: flex-end; max-width: 760px; margin: 520px auto 0; }
  .ring {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    height: 28px;
    padding: 0 8px;
    border: 0;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--text-muted);
    font-size: var(--fs-xs);
    cursor: pointer;
  }
  .ring:hover { background: color-mix(in oklab, var(--text) 5%, transparent); }
  .ring:focus-visible { box-shadow: var(--ring); }
  .track { fill: none; stroke: var(--border); stroke-width: 2.5; }
  .val { fill: none; stroke: var(--mark-accent); stroke-width: 2.5; stroke-linecap: round; transform: rotate(-90deg); transform-origin: center; }
</style>
