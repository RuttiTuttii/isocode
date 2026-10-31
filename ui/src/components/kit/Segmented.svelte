<script lang="ts" generics="T extends string">
  // segmented control: a raised pill slides between options on the spring (FLIP, transform only).
  // onchange may return false to keep the old value, the caller then confirms first (see ModeSwitch)
  import Icon from "./Icon.svelte";
  import type { IconName } from "./icons";
  import { glide } from "./motion";

  interface Option {
    value: T;
    label: string;
    count?: number;
    icon?: IconName;
  }
  interface Props {
    options: Option[];
    value?: T;
    size?: "sm" | "md";
    label: string; // aria-label of the group
    disabled?: boolean;
    warn?: boolean; // the chosen option is risky, the pill turns warning-soft
    full?: boolean; // stretch options to the container
    onchange?: (value: T) => boolean | void;
  }
  let {
    options,
    value = $bindable(),
    size = "md",
    label,
    disabled = false,
    warn = false,
    full = false,
    onchange
  }: Props = $props();

  let root: HTMLDivElement | undefined = $state();
  let pill: HTMLSpanElement | undefined = $state();
  let buttons: HTMLButtonElement[] = $state([]);
  let placed = false;

  // put the pill under the chosen option; animate only after the first placement
  function place(animate: boolean) {
    const i = options.findIndex((o) => o.value === value);
    const btn = buttons[i];
    if (!pill) return;
    if (!btn) {
      pill.style.opacity = "0";
      return;
    }
    const from = animate && placed && pill.style.opacity !== "0" ? pill.getBoundingClientRect() : null;
    pill.style.opacity = "1";
    pill.style.left = `${btn.offsetLeft}px`;
    pill.style.width = `${btn.offsetWidth}px`;
    placed = true;
    glide(pill, from);
  }

  $effect(() => {
    void value;
    void options.length;
    place(true);
  });

  $effect(() => {
    if (!root) return;
    const ro = new ResizeObserver(() => place(false));
    ro.observe(root);
    return () => ro.disconnect();
  });

  function pick(v: T) {
    if (disabled || v === value) return;
    if (onchange?.(v) === false) return;
    value = v;
  }

  function key(e: KeyboardEvent, i: number) {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const n = (i + step + options.length) % options.length;
    const o = options[n];
    if (!o) return;
    buttons[n]?.focus();
    pick(o.value);
  }
</script>

<div bind:this={root} class="x-seg z-{size}" class:x-full={full} class:x-warn={warn} class:off={disabled} role="radiogroup" aria-label={label}>
  <span bind:this={pill} class="x-pill" aria-hidden="true"></span>
  {#each options as o, i (o.value)}
    <button
      bind:this={buttons[i]}
      type="button"
      role="radio"
      class="opt"
      aria-checked={o.value === value}
      tabindex={o.value === value || (value === undefined && i === 0) ? 0 : -1}
      {disabled}
      onclick={() => pick(o.value)}
      onkeydown={(e) => key(e, i)}
    >
      {#if o.icon}<Icon name={o.icon} size={14} />{/if}
      <span class="txt">{o.label}</span>
      {#if o.count !== undefined}<span class="count">{o.count}</span>{/if}
    </button>
  {/each}
</div>

<style>
  .x-seg {
    position: relative;
    display: inline-flex;
    align-items: stretch;
    padding: 2px;
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--surface-sunken);
    isolation: isolate;
    max-width: 100%;
  }
  .x-full { display: flex; }
  .x-full .opt { flex: 1 1 0; }
  .z-md { height: 32px; }
  .z-sm { height: 26px; }
  .x-pill {
    position: absolute;
    top: 2px;
    bottom: 2px;
    left: 0;
    z-index: -1;
    border-radius: calc(var(--radius-sm) - 2px);
    background: var(--surface-raised);
    box-shadow: var(--shadow-1);
    transform-origin: left center;
    opacity: 0;
    transition: background-color var(--dur-base) var(--ease-standard), opacity var(--dur-fast) var(--ease-standard);
  }
  .x-warn .x-pill { background: var(--warning-soft); }
  .opt {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 6px;
    min-width: 0;
    padding: 0 var(--space-3);
    border: 0;
    border-radius: calc(var(--radius-sm) - 2px);
    background: transparent;
    color: var(--text-muted);
    font: 500 var(--fs-sm) / 1 var(--font-sans);
    white-space: nowrap;
    cursor: pointer;
    transition: color var(--dur-slow) var(--ease-out);
  }
  .z-sm .opt { padding: 0 var(--space-2); font-size: var(--fs-xs); }
  .opt:hover:not(:disabled) { color: var(--text); }
  .opt[aria-checked="true"] { color: var(--text); }
  .x-warn .opt[aria-checked="true"] { color: var(--warning); }
  .txt { overflow: hidden; text-overflow: ellipsis; }
  .count {
    color: var(--text-muted);
    font: 400 var(--fs-xs) / 1 var(--font-mono);
    font-variant-numeric: tabular-nums;
  }
  .opt:focus-visible { box-shadow: var(--ring); }
  .off { opacity: 0.5; }
  .opt:disabled { cursor: default; }
</style>
