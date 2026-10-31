<script lang="ts">
  // a 28px square with one icon. label is required: it is the aria-label and the hover tip
  import type { HTMLButtonAttributes } from "svelte/elements";
  import Icon from "./Icon.svelte";
  import type { IconName } from "./icons";

  interface Props extends Omit<HTMLButtonAttributes, "children"> {
    icon: IconName;
    label: string;
    tip?: "top" | "bottom" | "none";
    tone?: "default" | "danger";
    pressed?: boolean;
    el?: HTMLButtonElement | null;
  }
  let { icon, label, tip = "top", tone = "default", pressed, el = $bindable(null), disabled, ...rest }: Props = $props();
</script>

<span class="wrap">
  <button
    bind:this={el}
    type="button"
    class="ib m-press {tone}"
    class:on={pressed}
    aria-label={label}
    aria-pressed={pressed}
    {disabled}
    {...rest}
  >
    <Icon name={icon} />
  </button>
  {#if tip !== "none"}<span class="tip {tip}" aria-hidden="true">{label}</span>{/if}
</span>

<style>
  .wrap { position: relative; display: inline-flex; flex: none; }
  .ib {
    display: grid;
    place-items: center;
    width: 28px;
    height: 28px;
    padding: 0;
    border: 1px solid transparent;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text-muted);
    cursor: pointer;
  }
  .ib:hover:not(:disabled), .ib.on { background: color-mix(in oklab, var(--text) 6%, transparent); color: var(--text); }
  .danger:hover:not(:disabled) { background: var(--danger-soft); color: var(--danger); }
  .ib:focus-visible { box-shadow: var(--ring); border-radius: var(--radius-sm); }
  .ib:disabled { opacity: 0.4; cursor: default; }

  /* the tip waits a beat before it shows, and leaves at once */
  .tip {
    position: absolute;
    left: 50%;
    z-index: var(--z-popover);
    padding: 3px var(--space-2);
    border-radius: var(--radius-xs);
    background: var(--text);
    color: var(--text-inverse);
    font: 500 var(--fs-2xs) / 1.4 var(--font-sans);
    white-space: nowrap;
    pointer-events: none;
    opacity: 0;
    transform: translate(-50%, 2px) scale(0.96);
    transition: opacity var(--dur-fast) var(--ease-in), transform var(--dur-fast) var(--ease-in);
  }
  .tip.top { bottom: calc(100% + 6px); transform-origin: 50% 100%; }
  .tip.bottom { top: calc(100% + 6px); transform-origin: 50% 0; transform: translate(-50%, -2px) scale(0.96); }
  .wrap:hover .tip, .wrap:has(:focus-visible) .tip {
    opacity: 1;
    transform: translate(-50%, 0) scale(1);
    transition: opacity var(--dur-base) var(--ease-out) var(--dur-slow), transform var(--dur-base) var(--ease-out) var(--dur-slow);
  }
</style>
