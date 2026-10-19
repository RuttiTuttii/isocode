<script lang="ts">
  // a framed message inside a step: core errors (verbatim), environment warnings, hints and success.
  // the glyph and the bold title carry the meaning, the tint only supports it
  import type { Snippet } from "svelte";
  import AgentMark from "../ui/AgentMark.svelte";
  import type { MarkState } from "../../lib/marks";

  type Tone = "danger" | "warning" | "info" | "success";
  let { tone, title, children }: { tone: Tone; title: string; children?: Snippet } = $props();

  const marks: Record<Tone, MarkState> = { danger: "error", warning: "waiting", info: "idle", success: "done" };
  const words: Record<Tone, string> = { danger: "ошибка", warning: "предупреждение", info: "подсказка", success: "успех" };
</script>

<div class="notice t-{tone} m-rise" role={tone === "danger" ? "alert" : "status"}>
  <span class="icon"><AgentMark state={marks[tone]} size={20} still={tone !== "danger" && tone !== "success"} label={words[tone]} /></span>
  <div class="body">
    <b>{title}</b>
    {#if children}{@render children()}{/if}
  </div>
</div>

<style>
  .notice { --tone: var(--info); --tone-soft: var(--info-soft); display: grid; grid-template-columns: 24px minmax(0, 1fr); gap: var(--space-3); padding: var(--space-3) var(--space-4); background: color-mix(in srgb, var(--tone-soft) 70%, var(--surface-raised)); border: 1px solid color-mix(in srgb, var(--tone) 30%, var(--border)); border-left: 3px solid var(--tone); border-radius: var(--radius-md); }
  .t-danger { --tone: var(--danger); --tone-soft: var(--danger-soft); }
  .t-warning { --tone: var(--warning); --tone-soft: var(--warning-soft); }
  .t-success { --tone: var(--success); --tone-soft: var(--success-soft); }
  .icon { display: grid; place-items: start center; padding-top: 1px; }
  .body { display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; font-size: var(--fs-sm); line-height: var(--lh-body); color: var(--text-muted); }
  b { color: var(--tone); font-weight: 600; }
  .body :global(p) { margin: 0; }
  .body :global(code) { font: 0.92em var(--font-mono); color: var(--text); }
  .body :global(.verbatim) { font: var(--fs-xs) / 1.5 var(--font-mono); color: var(--text); white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
