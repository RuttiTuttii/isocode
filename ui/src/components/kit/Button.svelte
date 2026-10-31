<script lang="ts">
  // the one button of the new screens. variants follow the macOS rule: one accent action per screen at most
  import type { Snippet } from "svelte";
  import type { HTMLButtonAttributes } from "svelte/elements";
  import Icon from "./Icon.svelte";
  import Spinner from "./Spinner.svelte";
  import type { IconName } from "./icons";

  interface Props extends Omit<HTMLButtonAttributes, "children"> {
    variant?: "default" | "primary" | "accent" | "danger" | "ghost";
    size?: "sm" | "md";
    loading?: boolean;
    icon?: IconName;
    iconRight?: IconName;
    el?: HTMLButtonElement | null;
    children?: Snippet;
  }
  let {
    variant = "default",
    size = "md",
    loading = false,
    icon,
    iconRight,
    disabled = false,
    type = "button",
    el = $bindable(),
    children,
    ...rest
  }: Props = $props();
</script>

<button
  bind:this={el}
  {type}
  class="x-btn m-press v-{variant} z-{size}"
  class:x-busy={loading}
  disabled={disabled || loading}
  aria-busy={loading || undefined}
  {...rest}
>
  <span class="face">
    {#if icon}<Icon name={icon} size={size === "sm" ? 14 : 16} />{/if}
    {#if children}<span class="label">{@render children()}</span>{/if}
    {#if iconRight}<Icon name={iconRight} size={size === "sm" ? 14 : 16} />{/if}
  </span>
  {#if loading}<span class="spinner"><Spinner size={size === "sm" ? 12 : 14} /></span>{/if}
</button>

<style>
  .x-btn {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex: none;
    min-width: 28px;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface-raised);
    color: var(--text);
    font: 500 var(--fs-sm) / 1 var(--font-sans);
    white-space: nowrap;
    cursor: pointer;
    -webkit-user-select: none;
    user-select: none;
  }
  .z-sm { height: 28px; padding: 0 var(--space-3); font-size: var(--fs-xs); }
  .z-md { height: 32px; padding: 0 var(--space-3); }
  .face {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    transition: opacity var(--dur-fast) var(--ease-standard), transform var(--dur-base) var(--ease-out);
  }
  .label { overflow: hidden; text-overflow: ellipsis; }
  /* the label keeps its box while the spinner sits on top, so the width never jumps */
  .x-busy .face { opacity: 0; transform: scale(0.96); }
  .spinner {
    position: absolute;
    inset: 0;
    display: grid;
    place-items: center;
    animation: m-pop var(--dur-base) var(--ease-spring) both;
  }

  .v-default:hover:not(:disabled) { background: color-mix(in oklab, var(--text) 4%, var(--surface-raised)); }
  .v-primary { background: var(--text); border-color: var(--text); color: var(--text-inverse); }
  .v-primary:hover:not(:disabled) { background: color-mix(in oklab, var(--text) 86%, var(--bg)); }
  .v-accent { background: var(--mark-accent); border-color: var(--mark-accent); color: var(--text-inverse); }
  .v-accent:hover:not(:disabled) { background: color-mix(in oklab, var(--mark-accent) 88%, var(--text)); }
  .v-danger { background: transparent; border-color: transparent; color: var(--danger); }
  .v-danger:hover:not(:disabled) { background: var(--danger-soft); }
  .v-ghost { background: transparent; border-color: transparent; color: var(--text-muted); }
  .v-ghost:hover:not(:disabled) { background: color-mix(in oklab, var(--text) 5%, transparent); color: var(--text); }

  .x-btn:focus-visible { box-shadow: var(--ring); border-radius: var(--radius-sm); }
  .x-btn:disabled { cursor: default; }
  .x-btn:disabled:not(.x-busy) { opacity: 0.45; }
</style>
