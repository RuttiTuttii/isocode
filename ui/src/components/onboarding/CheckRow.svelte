<script lang="ts" module>
  export type CheckState = "pending" | "ok" | "warn" | "bad";
</script>

<script lang="ts">
  // one line of a setup check. the state is told three ways: the slash glyph (pen, check, pause, cross),
  // a word, and only then the color, so it reads the same without color
  import AgentMark from "../ui/AgentMark.svelte";
  import type { MarkState } from "../../lib/marks";

  let { state, title, value = "", i = 0 }: { state: CheckState; title: string; value?: string; i?: number } = $props();

  const marks: Record<CheckState, MarkState> = { pending: "reading", ok: "done", warn: "waiting", bad: "error" };
  const words: Record<CheckState, string> = { pending: "проверяю", ok: "в порядке", warn: "внимание", bad: "проблема" };
</script>

<li class="row s-{state} m-rise" style="--i:{i}">
  <span class="glyph-cell"><AgentMark state={marks[state]} size={20} still={state === "warn"} label={words[state]} /></span>
  <span class="title">{title}</span>
  {#if state === "pending"}
    <span class="skeleton m-shimmer" aria-hidden="true"></span>
  {:else}
    {#key value}<span class="value m-fade">{value}</span>{/key}
  {/if}
</li>

<style>
  .row { display: grid; grid-template-columns: 28px minmax(0, 1fr) auto; align-items: center; gap: var(--space-3); min-height: 44px; padding: var(--space-2) var(--space-3); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); transition: border-color var(--dur-base) var(--ease-standard), background-color var(--dur-base) var(--ease-standard); }
  .glyph-cell { display: grid; place-items: center; }
  .title { font-size: var(--fs-sm); color: var(--text); }
  .value { font: 500 var(--fs-sm) / 1.3 var(--font-mono); color: var(--text); text-align: right; overflow-wrap: anywhere; }
  .skeleton { width: 96px; height: 10px; border-radius: var(--radius-pill); }
  .s-ok { border-color: color-mix(in srgb, var(--success) 30%, var(--border)); }
  .s-warn { border-color: color-mix(in srgb, var(--warning) 40%, var(--border)); background: color-mix(in srgb, var(--warning-soft) 45%, var(--surface)); }
  .s-warn .value { color: var(--warning); }
  .s-bad { border-color: color-mix(in srgb, var(--danger) 40%, var(--border)); background: color-mix(in srgb, var(--danger-soft) 45%, var(--surface)); }
  .s-bad .value { color: var(--danger); }
</style>
