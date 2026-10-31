<script lang="ts">
  // a quiet centered line in the chat: "Контекст сжат · 43 тыс. → 12 тыс. токенов · модель".
  // the "after" number counts down from "before". failed reads as a warning with the reason
  import type { CompactionNoticeData } from "../../../lib/uiTypes";
  import Icon from "../../kit/Icon.svelte";
  import Odometer from "../../kit/Odometer.svelte";
  import { fmtK } from "../../kit/format";

  let { data }: { data: CompactionNoticeData } = $props();

  const fmt = (n: number) => fmtK(Math.round(n / 100) * 100);
</script>

<div class="cn cs-{data.state}" role="status">
  <span class="rule" aria-hidden="true"></span>
  <span class="msg">
    <Icon name={data.state === "failed" ? "warn" : "collapse"} size={14} />
    {#if data.state === "done"}
      <span>Контекст сжат</span>
      <span class="sep">·</span>
      <span class="x-num">{fmt(data.before)} → <Odometer value={data.after} from={data.before} format={fmt} /> токенов</span>
      <span class="sep">·</span>
      <span class="model" title={data.model}>{data.model}</span>
    {:else}
      <span class="fail" title={data.error}>Сжать не удалось: {data.error || "причина неизвестна"}</span>
    {/if}
    {#if data.auto}<span class="auto">авто</span>{/if}
  </span>
  <span class="rule" aria-hidden="true"></span>
</div>

<style>
  .cn {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: 28px;
    color: var(--text-muted);
    font-size: var(--fs-xs);
    animation: m-fade var(--dur-slow) var(--ease-standard) both;
  }
  .rule { flex: 1; min-width: var(--space-5); height: 1px; background: var(--border); transform-origin: center; animation: m-draw var(--dur-slower) var(--ease-out) both; }
  .msg { display: inline-flex; align-items: center; gap: 6px; min-width: 0; max-width: 85%; white-space: nowrap; }
  .sep { opacity: 0.6; }
  .x-num { font-variant-numeric: tabular-nums; }
  .model { min-width: 0; overflow: hidden; text-overflow: ellipsis; font-family: var(--font-mono); }
  .cs-failed { color: var(--warning); }
  .cs-failed .rule { background: color-mix(in oklab, var(--warning) 35%, transparent); }
  .fail { min-width: 0; overflow: hidden; text-overflow: ellipsis; }
  .auto {
    flex: none;
    padding: 1px 6px;
    border: 1px solid var(--border);
    border-radius: var(--radius-pill);
    font: 500 var(--fs-2xs) / 1.4 var(--font-sans);
    letter-spacing: var(--tracking-label);
    text-transform: uppercase;
  }
</style>
