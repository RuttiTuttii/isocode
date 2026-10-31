<script lang="ts">
  // 36x20 switch. the knob lands on the spring, the fill crossfades
  interface Props {
    checked?: boolean;
    label: string; // aria-label, the row title usually
    disabled?: boolean;
    onchange?: (checked: boolean) => void;
  }
  let { checked = $bindable(false), label, disabled = false, onchange }: Props = $props();

  function flip() {
    if (disabled) return;
    checked = !checked;
    onchange?.(checked);
  }
</script>

<button
  type="button"
  role="switch"
  class="sw"
  aria-checked={checked}
  aria-label={label}
  {disabled}
  onclick={flip}
>
  <span class="knob"></span>
</button>

<style>
  .sw {
    position: relative;
    flex: none;
    width: 36px;
    height: 20px;
    padding: 0;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-pill);
    background: var(--surface-sunken);
    cursor: pointer;
    transition: background-color var(--dur-base) var(--ease-standard), border-color var(--dur-base) var(--ease-standard);
  }
  .sw[aria-checked="true"] { background: var(--accent-strong); border-color: var(--accent-strong); }
  .knob {
    position: absolute;
    top: 1px;
    left: 1px;
    width: 16px;
    height: 16px;
    border-radius: 50%;
    background: var(--surface-raised);
    box-shadow: var(--shadow-1);
    transition: transform var(--dur-slow) var(--ease-spring);
  }
  .sw[aria-checked="true"] .knob { transform: translateX(16px); }
  /* a held press widens the knob a touch, like the native control */
  .sw:active:not(:disabled) .knob { transform: scaleX(1.12); transform-origin: left center; }
  .sw[aria-checked="true"]:active:not(:disabled) .knob { transform: translateX(14px) scaleX(1.12); }
  .sw:focus-visible { box-shadow: var(--ring); border-radius: var(--radius-pill); }
  .sw:disabled { opacity: 0.45; cursor: default; }
</style>
