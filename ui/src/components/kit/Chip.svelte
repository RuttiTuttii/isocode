<script lang="ts">
  // a 22-26px pill. tones map to the status tokens; dashed reads as "not certain", solid as "fact"
  import type { Snippet } from "svelte";
  import Icon from "./Icon.svelte";
  import type { IconName } from "./icons";

  interface Props {
    tone?: "neutral" | "accent" | "ok" | "warn" | "danger" | "info";
    icon?: IconName;
    dashed?: boolean;
    solid?: boolean; // filled with the tone instead of the soft wash
    mono?: boolean;
    size?: "sm" | "md";
    title?: string;
    onclick?: (e: MouseEvent) => void;
    el?: HTMLElement | null;
    expanded?: boolean;
    children: Snippet;
  }
  let {
    tone = "neutral",
    icon,
    dashed = false,
    solid = false,
    mono = false,
    size = "sm",
    title,
    onclick,
    el = $bindable(),
    expanded,
    children
  }: Props = $props();
</script>

{#if onclick}
  <button
    bind:this={el}
    type="button"
    class="chip m-press tn-{tone} z-{size}"
    class:dashed
    class:solid
    class:x-mono={mono}
    {title}
    aria-expanded={expanded}
    {onclick}
  >
    {#if icon}<Icon name={icon} size={12} />{/if}<span class="t">{@render children()}</span>
  </button>
{:else}
  <span bind:this={el} class="chip tn-{tone} z-{size}" class:dashed class:solid class:x-mono={mono} {title}>
    {#if icon}<Icon name={icon} size={12} />{/if}<span class="t">{@render children()}</span>
  </span>
{/if}

<style>
  .chip {
    --c: var(--text-muted);
    --w: color-mix(in oklab, var(--text) 5%, transparent);
    display: inline-flex;
    align-items: center;
    gap: 5px;
    max-width: 100%;
    min-width: 0;
    flex: none;
    padding: 0 9px;
    border: 1px solid color-mix(in oklab, var(--c) 28%, transparent);
    border-radius: var(--radius-pill);
    background: var(--w);
    color: var(--c);
    font: 500 var(--fs-2xs) / 1 var(--font-sans);
    white-space: nowrap;
    vertical-align: middle;
  }
  .z-sm { height: 22px; }
  .z-md { height: 26px; padding: 0 11px; font-size: var(--fs-xs); }
  .t { overflow: hidden; text-overflow: ellipsis; min-width: 0; }
  .x-mono .t { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .tn-accent { --c: var(--accent-text); --w: var(--accent-soft); }
  .tn-ok { --c: var(--success); --w: var(--success-soft); }
  .tn-warn { --c: var(--warning); --w: var(--warning-soft); }
  .tn-danger { --c: var(--danger); --w: var(--danger-soft); }
  .tn-info { --c: var(--info); --w: var(--info-soft); }
  .dashed { border-style: dashed; border-color: color-mix(in oklab, var(--c) 55%, transparent); background: transparent; }
  .solid { background: var(--c); border-color: var(--c); color: var(--text-inverse); }
  button.chip { cursor: pointer; }
  button.chip:hover { border-color: color-mix(in oklab, var(--c) 55%, transparent); }
  button.chip:focus-visible { box-shadow: var(--ring); border-radius: var(--radius-pill); }
</style>
