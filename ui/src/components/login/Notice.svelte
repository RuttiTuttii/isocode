<script lang="ts">
  // one message of the guest card: icon + bold title + the core's own text in a code chip + a plain explanation.
  // the kind shows in the icon, the 3px edge and the tint, never in color alone
  import type { Snippet } from "svelte";

  type Kind = "busy" | "ok" | "err" | "warn";
  type Icon = "spin" | "check" | "cross" | "warn" | "clock" | "minus";
  let { kind, icon, title, code = "", children }: { kind: Kind; icon: Icon; title: string; code?: string; children?: Snippet } = $props();
</script>

<div class="notice {kind}" class:swap={kind !== "busy"}>
  {#if icon === "spin"}
    <svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>
  {:else}
    <svg class="ico" viewBox="0 0 24 24" aria-hidden="true">
      {#if icon === "check"}<path d="M5 12.5 10 17 19 7" />
      {:else if icon === "cross"}<path d="M7 7l10 10M17 7 7 17" />
      {:else if icon === "warn"}<path d="M12 4 21 19H3z" /><path d="M12 10v4M12 16.5v.5" />
      {:else if icon === "clock"}<circle cx="12" cy="12" r="8" /><path d="M12 8v4l3 2" />
      {:else}<circle cx="12" cy="12" r="8" /><path d="M8 12h8" />{/if}
    </svg>
  {/if}
  <span class="n-title">{title}</span>
  {#if code}<code>{code}</code>{/if}
  {#if children}<span class="n-body">{@render children()}</span>{/if}
</div>

<style>
  .notice { margin-top: var(--space-5); padding: var(--space-3) var(--space-4); display: grid; grid-template-columns: auto 1fr; gap: var(--space-1) var(--space-3); border: 1px solid var(--border); border-left-width: 3px; border-radius: var(--radius-sm); background: var(--surface); font-size: var(--fs-sm); }
  .swap { animation: m-fade var(--dur-base) var(--ease-standard) both; }
  .notice > :is(.ico, .spin) { margin-top: 3px; }
  .n-title { font-weight: 600; }
  .n-body { grid-column: 2; color: var(--text-muted); }
  code { grid-column: 2; justify-self: start; max-width: 100%; overflow-wrap: anywhere; font: 400 var(--fs-xs) / 1.4 var(--font-mono); padding: 2px var(--space-2); border-radius: var(--radius-xs); background: var(--surface-sunken); color: var(--text); }
  .ok { border-color: color-mix(in oklab, var(--success) 40%, transparent); border-left-color: var(--success); background: var(--success-soft); }
  .ok > .ico { color: var(--success); }
  .err { border-color: color-mix(in oklab, var(--danger) 40%, transparent); border-left-color: var(--danger); background: var(--danger-soft); }
  .err > .ico { color: var(--danger); }
  .warn { border-color: color-mix(in oklab, var(--warning) 40%, transparent); border-left-color: var(--warning); background: var(--warning-soft); }
  .warn > .ico { color: var(--warning); }
  .busy > .spin { color: var(--accent-strong); }
  :is(.err, .warn, .ok) code { background: var(--surface-raised); }
</style>
