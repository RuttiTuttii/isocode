<script lang="ts" generics="T extends string">
  // pill selector: the thumb can be clicked into place or swiped, it lifts while held and springs to the nearest option
  import { snapdrag } from "../../lib/snapdrag";

  interface Props {
    options: { id: T; label: string }[];
    value: T;
    onchange: (id: T) => void;
    label?: string;
  }

  let { options, value, onchange, label = "" }: Props = $props();

  const index = $derived(Math.max(0, options.findIndex((o) => o.id === value)));
  let preview = $state<number | null>(null);
  const shown = $derived(preview ?? index);
</script>

<div
  class="seg"
  role="radiogroup"
  aria-label={label}
  style="--n:{options.length}; --i:{index}"
  use:snapdrag={{ count: options.length, value: index, onchange: (i) => onchange(options[i]!.id), onpreview: (i) => (preview = i) }}
>
  <span class="thumb"></span>
  {#each options as option, i (option.id)}
    <button class="opt" class:on={i === shown} role="radio" aria-checked={option.id === value} onclick={() => onchange(option.id)}>{option.label}</button>
  {/each}
</div>

<style>
  .seg { position: relative; display: inline-grid; grid-template-columns: repeat(var(--n), 1fr); padding: 3px; background: var(--surface-sunken); border-radius: var(--radius-pill); user-select: none; cursor: grab; }
  .seg:global(.dragging) { cursor: grabbing; }
  .thumb { position: absolute; top: 3px; bottom: 3px; left: 3px; width: calc((100% - 6px) / var(--n)); background: var(--surface-raised); border-radius: var(--radius-pill); box-shadow: var(--shadow-1); transform: translateX(var(--drag, calc(var(--i) * 100%))); transition: transform var(--dur-slow) var(--ease-spring), box-shadow var(--dur-fast) var(--ease-out), scale var(--dur-fast) var(--ease-out); }
  .seg:global(.dragging) .thumb { transition: box-shadow var(--dur-fast) var(--ease-out), scale var(--dur-fast) var(--ease-out); scale: 1.06; box-shadow: var(--shadow-2); }
  .opt { position: relative; z-index: 1; padding: 5px var(--space-3); border: 0; background: none; border-radius: var(--radius-pill); color: var(--text-muted); font-size: var(--fs-xs); white-space: nowrap; cursor: inherit; transition: color var(--dur-fast) var(--ease-standard); }
  .opt.on { color: var(--text); }
</style>
