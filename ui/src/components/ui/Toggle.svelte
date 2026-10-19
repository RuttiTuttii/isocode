<script lang="ts">
  // custom switch and checkbox on top of a real <input>, so keyboard and screen readers keep working.
  // the switch thumb can also be swiped, it stretches while held like a native control
  import { snapdrag } from "../../lib/snapdrag";

  interface Props {
    checked?: boolean;
    kind?: "switch" | "check";
    label?: string;
    disabled?: boolean;
    onchange?: (checked: boolean) => void;
  }

  let { checked = $bindable(false), kind = "switch", label = "", disabled = false, onchange }: Props = $props();

  function set(value: boolean) {
    if (disabled || value === checked) return;
    checked = value;
    onchange?.(value);
  }
</script>

<label class="toggle" class:disabled>
  <input type="checkbox" bind:checked {disabled} onchange={() => onchange?.(checked)} />
  {#if kind === "switch"}
    <span class="track" use:snapdrag={{ count: 2, value: checked ? 1 : 0, travel: 14, onchange: (i) => set(i === 1) }}><span class="thumb"></span></span>
  {:else}
    <span class="box">
      <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7" /></svg>
    </span>
  {/if}
  {#if label}<span class="text">{label}</span>{/if}
</label>

<style>
  .toggle { position: relative; display: inline-flex; align-items: center; gap: var(--space-2); cursor: pointer; user-select: none; color: var(--text-muted); font-size: var(--fs-xs); }
  .toggle.disabled { opacity: 0.5; cursor: default; }
  input { position: absolute; opacity: 0; width: 1px; height: 1px; margin: 0; pointer-events: none; }

  .track { position: relative; width: 34px; height: 20px; flex: none; background: var(--border-strong); border-radius: var(--radius-pill); transition: background-color var(--dur-base) var(--ease-standard); }
  .thumb { position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; background: var(--surface-raised); border-radius: 50%; box-shadow: var(--shadow-1); transform: translateX(var(--drag, 0px)); transition: transform var(--dur-slow) var(--ease-spring), width var(--dur-fast) var(--ease-out); }
  input:checked ~ .track { background: var(--mark-accent); }
  input:checked ~ .track .thumb { transform: translateX(var(--drag, 14px)); }
  .track:global(.dragging) .thumb { transition: width var(--dur-fast) var(--ease-out); width: 20px; }
  .toggle:active:not(.disabled) .thumb { width: 20px; }
  input:checked:active ~ .track .thumb { margin-left: -4px; }
  .track:global(.dragging) { background: color-mix(in srgb, var(--border-strong), var(--mark-accent) 50%); }

  .box { position: relative; width: 18px; height: 18px; flex: none; display: grid; place-items: center; background: var(--surface-raised); border: 1.5px solid var(--border-strong); border-radius: 5px; transition: background-color var(--dur-fast) var(--ease-standard), border-color var(--dur-fast) var(--ease-standard), transform var(--dur-fast) var(--ease-out); }
  .box svg { width: 14px; height: 14px; fill: none; stroke: var(--on-accent); stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; transform: scale(0); transition: transform var(--dur-base) var(--ease-spring); }
  input:checked ~ .box { background: var(--mark-accent); border-color: var(--mark-accent); }
  input:checked ~ .box svg { transform: scale(1); }
  input:active:not(:disabled) ~ .box { transform: scale(0.88); }

  input:focus-visible ~ .track, input:focus-visible ~ .box { box-shadow: var(--ring); }
</style>
