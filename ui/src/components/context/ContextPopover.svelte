<script lang="ts">
  // what the context holds, anchored to the composer ring. big percent and "43,6 тыс. из 128 тыс.", a stacked bar
  // whose segments grow left to right in a cascade, a legend that lights its segment on hover, the provider's own count,
  // the deferred mcp schemas, what was paid, and "Сжать сейчас" with an optional focus
  import type { ContextReportData, UsageRow } from "../../lib/uiTypes";
  import Button from "../kit/Button.svelte";
  import Collapse from "../kit/Collapse.svelte";
  import Field from "../kit/Field.svelte";
  import Odometer from "../kit/Odometer.svelte";
  import Popover from "../kit/Popover.svelte";
  import { fmtInt, fmtK, plural } from "../kit/format";

  interface Props {
    report: ContextReportData;
    compacting: boolean;
    open: boolean;
    anchor: HTMLElement | null | undefined;
    onclose: () => void;
    oncompact?: (focus: string) => void;
  }
  let { report, compacting, open, anchor, onclose, oncompact }: Props = $props();

  const NAMES: Record<string, string> = {
    "system prompt": "Системный промпт",
    tools: "Инструменты",
    "mcp tools": "MCP",
    skills: "Скиллы",
    memory: "Память",
    messages: "Сообщения"
  };
  // the brief's order; the sixth segment gets a teal mixed from two marks, --mark-err reads too close to the accent
  const COLORS = [
    "var(--mark-accent)",
    "var(--mark-info)",
    "var(--mark-ok)",
    "var(--mark-warn)",
    "var(--text-faint)",
    "color-mix(in oklab, var(--mark-info) 50%, var(--mark-ok))"
  ];

  const total = $derived(Math.max(1, report.window));
  const pct = $derived(Math.min(100, (report.used_estimate / total) * 100));
  const segs = $derived(
    report.segments
      .filter((s) => s.tokens > 0)
      .map((s, i) => ({ ...s, label: NAMES[s.name] ?? s.name, color: COLORS[i % COLORS.length] ?? "var(--text-faint)", w: (s.tokens / total) * 100 }))
  );
  const reserveW = $derived((report.reserve / total) * 100);

  let hot = $state<number | null>(null);
  let asking = $state(false);
  let focus = $state("");

  const usageLine = (u: UsageRow) => {
    const base = `вход ${fmtK(u.input)} · выход ${fmtK(u.output)} · ${fmtInt(u.calls)} ${plural(u.calls, "вызов", "вызова", "вызовов")}`;
    return u.weighted !== undefined && u.weighted !== u.input + u.output ? `${base} · списано ${fmtK(u.weighted)}` : base;
  };
</script>

<Popover {open} {anchor} placement="top-end" gap={10} width={360} label="Контекст" {onclose}>
  <div class="ctx">
    <header class="top">
      <span class="pct"><Odometer value={pct} from={0} format={(n) => `${Math.round(n)}%`} /></span>
      <span class="of"><Odometer value={report.used_estimate} from={0} format={fmtK} /> из {fmtK(report.window)}</span>
    </header>

    <div class="bar" class:x-busy={compacting} role="img" aria-label="Занято {Math.round(pct)}% окна">
      {#each segs as s, i (s.name)}
        <span
          class="x-seg"
          class:dim={hot !== null && hot !== i}
          style:flex-basis="{s.w}%"
          style:background={s.color}
          style:--i={i}
        ></span>
      {/each}
      <span class="spacer"></span>
      {#if reserveW > 0}<span class="reserve" style:flex-basis="{reserveW}%" title="Резерв на ответ и сжатие"></span>{/if}
      {#if compacting}<span class="shim m-shimmer" aria-hidden="true"></span>{/if}
    </div>

    <ul class="legend">
      {#each segs as s, i (s.name)}
        <li onpointerenter={() => (hot = i)} onpointerleave={() => (hot = null)} class:hot={hot === i}>
          <span class="dot" style:background={s.color}></span>
          <span class="name">{s.label}</span>
          <span class="detail">{s.detail}</span>
          <span class="tok">{fmtK(s.tokens)}</span>
        </li>
      {/each}
      <li class="meta">
        <span class="dot hatch"></span><span class="name">Резерв</span><span class="detail"></span><span class="tok">{fmtK(report.reserve)}</span>
      </li>
      <li class="meta">
        <span class="dot free"></span><span class="name">Свободно</span><span class="detail"></span><span class="tok">{fmtK(report.free)}</span>
      </li>
    </ul>

    {#if report.measured_last_request > 0}
      <p class="note">Оценка: символы / 4. Провайдер насчитал {fmtK(report.measured_last_request)}</p>
    {/if}
    {#if report.deferred_mcp_tokens > 0}
      <p class="note">MCP отложено: {fmtK(report.deferred_mcp_tokens)} токенов не в контексте</p>
    {/if}

    {#if report.usage.chat || report.usage.compaction}
      <div class="paid">
        <p class="cap">Оплачено</p>
        {#if report.usage.chat}<p class="row"><span>Чат</span><span class="x-num">{usageLine(report.usage.chat)}</span></p>{/if}
        {#if report.usage.compaction}<p class="row"><span>Сжатие</span><span class="x-num">{usageLine(report.usage.compaction)}</span></p>{/if}
      </div>
    {/if}

    <footer class="foot">
      <Button size="sm" icon="collapse" loading={compacting && !asking} aria-expanded={asking} onclick={() => (asking = !asking)}>Сжать сейчас</Button>
      <Collapse open={asking}>
        <div class="ask">
          <Field label="На чём сосредоточиться" placeholder="Необязательно: например, решения по auth" bind:value={focus} />
          <div class="acts">
            <Button size="sm" variant="ghost" disabled={compacting} onclick={() => (asking = false)}>Отмена</Button>
            <Button size="sm" variant="primary" loading={compacting} onclick={() => oncompact?.(focus.trim())}>Сжать</Button>
          </div>
        </div>
      </Collapse>
    </footer>
  </div>
</Popover>

<style>
  .ctx { display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4); }
  .top { display: flex; align-items: baseline; gap: var(--space-3); }
  .pct { font: 400 var(--fs-2xl) / 1 var(--font-display); letter-spacing: var(--tracking-tight); }
  .of { color: var(--text-muted); font-size: var(--fs-sm); font-variant-numeric: tabular-nums; }
  .bar {
    position: relative;
    display: flex;
    gap: 2px;
    height: 10px;
    border-radius: var(--radius-pill);
    background: var(--surface-sunken);
    overflow: hidden;
  }
  .x-seg {
    flex-shrink: 0;
    min-width: 2px;
    transform-origin: left center;
    animation: m-draw var(--dur-slower) var(--ease-out) both;
    animation-delay: calc(var(--i) * var(--stagger));
    transition: opacity var(--dur-fast) var(--ease-standard);
  }
  .x-seg.dim { opacity: 0.3; }
  .spacer { flex: 1; }
  .reserve {
    flex-shrink: 0;
    background: repeating-linear-gradient(135deg, var(--border-strong) 0 2px, transparent 2px 5px);
    animation: m-fade var(--dur-slow) var(--ease-standard) both;
    animation-delay: calc(6 * var(--stagger));
  }
  .x-busy .x-seg { opacity: 0.55; }
  .shim { position: absolute; inset: 0; opacity: 0.6; mix-blend-mode: overlay; }
  .legend { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  .legend li {
    display: grid;
    grid-template-columns: 10px auto 1fr auto;
    align-items: center;
    gap: var(--space-2);
    min-height: 26px;
    padding: 0 var(--space-1);
    border-radius: var(--radius-xs);
    font-size: var(--fs-xs);
    transition: background-color var(--dur-fast) var(--ease-standard);
  }
  .legend li.hot { background: color-mix(in oklab, var(--text) 5%, transparent); }
  .dot { width: 8px; height: 8px; border-radius: 2px; }
  .dot.hatch { background: repeating-linear-gradient(135deg, var(--border-strong) 0 2px, transparent 2px 4px); outline: 1px solid var(--border-strong); }
  .dot.free { outline: 1px solid var(--border-strong); }
  .name { color: var(--text); }
  .detail { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-muted); }
  .tok { font: 400 var(--fs-xs) / 1 var(--font-mono); font-variant-numeric: tabular-nums; }
  .meta { color: var(--text-muted); }
  .note { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); }
  .paid { padding-top: var(--space-3); border-top: 1px solid var(--border); }
  .cap { margin: 0 0 var(--space-1); font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); }
  .row { display: flex; justify-content: space-between; gap: var(--space-3); margin: 0; font-size: var(--fs-xs); line-height: 1.8; }
  .x-num { color: var(--text-muted); font-variant-numeric: tabular-nums; text-align: right; }
  .foot { padding-top: var(--space-3); border-top: 1px solid var(--border); }
  .ask { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-3) 2px 2px; }
  .acts { display: flex; justify-content: flex-end; gap: var(--space-2); }
</style>
