<script lang="ts">
  // copy to the clipboard: the copy icon turns into a drawn check, holds a moment, then turns back
  import { HOLD_MS } from "./motion";
  import Icon from "./Icon.svelte";

  interface Props {
    text: string;
    label?: string;
    compact?: boolean; // icon only, label goes to aria-label
    size?: "sm" | "md";
    oncopy?: (text: string) => void;
  }
  let { text, label = "Копировать", compact = false, size = "sm", oncopy }: Props = $props();

  let phase = $state<"idle" | "done" | "fail">("idle");
  let timer: ReturnType<typeof setTimeout> | undefined;

  async function copy() {
    clearTimeout(timer);
    try {
      await navigator.clipboard.writeText(text);
      phase = "done";
      oncopy?.(text);
    } catch {
      phase = "fail";
    }
    timer = setTimeout(() => (phase = "idle"), HOLD_MS);
  }

  $effect(() => () => clearTimeout(timer));
  const said = $derived(phase === "done" ? "Скопировано" : phase === "fail" ? "Не вышло" : label);
</script>

<button
  type="button"
  class="cp m-press z-{size}"
  class:compact
  class:x-done={phase === "done"}
  class:fail={phase === "fail"}
  aria-label={compact ? said : undefined}
  title={compact ? label : undefined}
  onclick={copy}
>
  <span class="x-glyph">
    {#key phase}
      <span class="g">
        {#if phase === "done"}<Icon name="check" size={14} ink />{:else if phase === "fail"}<Icon name="x" size={14} />{:else}<Icon name="copy" size={14} />{/if}
      </span>
    {/key}
  </span>
  {#if !compact}
    <span class="x-lbl">
      {#key said}<span class="w">{said}</span>{/key}
    </span>
  {/if}
  <span class="k-sr" role="status">{phase === "done" ? "Скопировано" : ""}</span>
</button>

<style>
  .cp {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex: none;
    padding: 0 var(--space-2);
    border: 1px solid transparent;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text-muted);
    font: 500 var(--fs-xs) / 1 var(--font-sans);
    white-space: nowrap;
    cursor: pointer;
  }
  .z-sm { height: 28px; }
  .z-md { height: 32px; border-color: var(--border-strong); background: var(--surface-raised); color: var(--text); padding: 0 var(--space-3); }
  .compact { width: 28px; padding: 0; justify-content: center; }
  .cp:hover { background: color-mix(in oklab, var(--text) 6%, transparent); color: var(--text); }
  .z-md:hover { background: color-mix(in oklab, var(--text) 4%, var(--surface-raised)); }
  .cp:focus-visible { box-shadow: var(--ring); border-radius: var(--radius-sm); }
  .x-done { color: var(--success); }
  .x-done:hover { color: var(--success); }
  .fail { color: var(--danger); }
  .x-glyph, .x-lbl { display: grid; align-items: center; }
  .x-glyph > *, .x-lbl > * { grid-area: 1 / 1; }
  .g { display: inline-flex; animation: m-pop var(--dur-slow) var(--ease-spring) both; }
  .w { animation: m-fade var(--dur-base) var(--ease-standard) both; }
</style>
