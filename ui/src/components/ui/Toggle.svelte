<script lang="ts">
  // custom switch and checkbox on top of a real <input>, so keyboard and screen readers keep working
  interface Props {
    checked?: boolean;
    kind?: "switch" | "check";
    label?: string;
    disabled?: boolean;
    onchange?: (checked: boolean) => void;
  }

  let { checked = $bindable(false), kind = "switch", label = "", disabled = false, onchange }: Props = $props();
</script>

<label class="toggle" class:disabled>
  <input type="checkbox" bind:checked {disabled} onchange={() => onchange?.(checked)} />
  {#if kind === "switch"}
    <span class="track"><span class="thumb"></span></span>
  {:else}
    <span class="box">
      <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7" pathLength="1" /></svg>
    </span>
  {/if}
  {#if label}<span class="text">{label}</span>{/if}
</label>

<style>
  .toggle { position: relative; display: inline-flex; align-items: center; gap: var(--space-2); cursor: pointer; user-select: none; color: var(--text-muted); font-size: var(--fs-xs); }
  .toggle.disabled { opacity: 0.5; cursor: default; }
  input { position: absolute; opacity: 0; inset: 0; width: 100%; height: 100%; margin: 0; cursor: inherit; }

  .track { position: relative; width: 34px; height: 20px; flex: none; background: var(--border-strong); border-radius: var(--radius-pill); transition: background-color var(--dur-base) var(--ease-standard); }
  .thumb { position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; background: var(--surface-raised); border-radius: 50%; box-shadow: var(--shadow-1); transition: transform var(--dur-slow) var(--ease-spring), width var(--dur-fast) var(--ease-out); }
  input:checked ~ .track { background: var(--accent-strong); }
  input:checked ~ .track .thumb { transform: translateX(14px); }
  input:active:not(:disabled) ~ .track .thumb { width: 20px; }
  input:active:checked:not(:disabled) ~ .track .thumb { transform: translateX(10px); }

  .box { position: relative; width: 18px; height: 18px; flex: none; display: grid; place-items: center; background: var(--surface-raised); border: 1.5px solid var(--border-strong); border-radius: 5px; transition: background-color var(--dur-fast) var(--ease-standard), border-color var(--dur-fast) var(--ease-standard), transform var(--dur-fast) var(--ease-out); }
  .box svg { width: 14px; height: 14px; fill: none; stroke: var(--on-accent); stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }
  .box path { stroke-dasharray: 1; stroke-dashoffset: 1; transition: stroke-dashoffset var(--dur-base) var(--ease-out); }
  input:checked ~ .box { background: var(--accent); border-color: var(--accent); }
  input:checked ~ .box path { stroke-dashoffset: 0; transition-delay: 60ms; }
  input:active:not(:disabled) ~ .box { transform: scale(0.88); }

  input:focus-visible ~ .track, input:focus-visible ~ .box { box-shadow: var(--ring); }
  .toggle:hover:not(.disabled) .track { background: color-mix(in srgb, var(--border-strong) 80%, var(--text)); }
  .toggle:hover:not(.disabled) input:checked ~ .track { background: var(--accent-strong); filter: brightness(1.06); }
</style>
