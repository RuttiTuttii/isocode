<script lang="ts">
  // one-line notice: the fact, then what to do. rises in, folds away when closed
  import type { Snippet } from "svelte";
  import Icon from "./Icon.svelte";
  import IconButton from "./IconButton.svelte";
  import type { IconName } from "./icons";

  interface Props {
    tone?: "info" | "warn" | "danger" | "ok";
    title?: string;
    onclose?: () => void;
    action?: Snippet;
    children: Snippet;
  }
  let { tone = "info", title, onclose, action, children }: Props = $props();
  const glyph: Record<string, IconName> = { info: "info", warn: "warn", danger: "alert", ok: "check" };
</script>

<div class="notice tn-{tone} m-rise" role={tone === "danger" ? "alert" : "status"}>
  <span class="ic"><Icon name={glyph[tone] ?? "info"} ink={tone === "ok"} /></span>
  <div class="msg">
    {#if title}<strong class="title">{title}</strong>{/if}
    <span class="text">{@render children()}</span>
  </div>
  {#if action}<div class="act">{@render action()}</div>{/if}
  {#if onclose}<IconButton icon="x" label="Закрыть уведомление" tip="none" onclick={onclose} />{/if}
</div>

<style>
  .notice {
    --c: var(--info);
    --w: var(--info-soft);
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: 40px;
    padding: 6px var(--space-2) 6px var(--space-3);
    border: 1px solid color-mix(in oklab, var(--c) 22%, transparent);
    border-radius: var(--radius-sm);
    background: var(--w);
    color: var(--text);
    font-size: var(--fs-sm);
    line-height: var(--lh-body);
  }
  .tn-warn { --c: var(--warning); --w: var(--warning-soft); }
  .tn-danger { --c: var(--danger); --w: var(--danger-soft); }
  .tn-ok { --c: var(--success); --w: var(--success-soft); }
  .ic { color: var(--c); display: inline-flex; }
  .msg { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .title { font-weight: 600; margin-right: 6px; }
  .act { flex: none; }
</style>
