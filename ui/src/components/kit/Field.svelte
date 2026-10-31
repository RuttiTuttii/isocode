<script lang="ts">
  // label, control, hint, error. one look for input, textarea and a native select drawn our way.
  // a new error shakes the control once and the message folds in under it
  import { fold, replay } from "./motion";
  import Icon from "./Icon.svelte";

  interface Props {
    label?: string;
    hint?: string;
    error?: string | null;
    kind?: "input" | "textarea" | "select";
    value?: string;
    options?: { value: string; label: string }[];
    placeholder?: string;
    rows?: number;
    mono?: boolean;
    max?: number; // shows a counter and blocks typing past it
    type?: string;
    disabled?: boolean;
    autofocus?: boolean;
    id?: string;
    el?: HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement | null;
    onkeydown?: (e: KeyboardEvent) => void;
    oninput?: (value: string) => void;
    onchange?: (value: string) => void;
    onblur?: () => void;
  }
  let {
    label,
    hint,
    error = null,
    kind = "input",
    value = $bindable(""),
    options = [],
    placeholder,
    rows = 3,
    mono = false,
    max,
    type = "text",
    disabled = false,
    autofocus = false,
    id = `f-${Math.random().toString(36).slice(2, 8)}`,
    el = $bindable(null),
    onkeydown,
    oninput,
    onchange,
    onblur
  }: Props = $props();

  let box: HTMLDivElement | undefined = $state();
  let lastError: string | null = null;

  $effect(() => {
    if (error && error !== lastError) replay(box, "k-shake");
    lastError = error ?? null;
  });

  const over = $derived(max !== undefined && value.length > max);
  const describedBy = $derived([hint ? `${id}-h` : "", error ? `${id}-e` : ""].filter(Boolean).join(" ") || undefined);
</script>

<div class="field">
  {#if label || max !== undefined}
    <div class="top">
      {#if label}<label class="label" for={id}>{label}</label>{/if}
      {#if max !== undefined}
        <span class="counter" class:over aria-live="polite">{value.length} / {max}</span>
      {/if}
    </div>
  {/if}
  <div bind:this={box} class="box {kind}" class:x-mono={mono} class:bad={!!error}>
    {#if kind === "textarea"}
      <textarea
        bind:this={el}
        bind:value
        {id}
        {rows}
        {placeholder}
        {disabled}
        data-autofocus={autofocus || undefined}
        aria-invalid={!!error || undefined}
        aria-describedby={describedBy}
        onkeydown={onkeydown}
        {onblur}
        oninput={() => oninput?.(value)}
      ></textarea>
    {:else if kind === "select"}
      <select
        bind:this={el}
        bind:value
        {id}
        {disabled}
        data-autofocus={autofocus || undefined}
        aria-describedby={describedBy}
        onchange={() => onchange?.(value)}
      >
        {#each options as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
      </select>
      <span class="caret"><Icon name="chevron-down" size={14} /></span>
    {:else}
      <input
        bind:this={el}
        bind:value
        {id}
        {type}
        {placeholder}
        {disabled}
        data-autofocus={autofocus || undefined}
        aria-invalid={!!error || undefined}
        aria-describedby={describedBy}
        autocomplete="off"
        spellcheck="false"
        onkeydown={onkeydown}
        {onblur}
        oninput={() => oninput?.(value)}
      />
    {/if}
  </div>
  {#if hint}<p class="x-hint" id="{id}-h">{hint}</p>{/if}
  {#if error}
    <div class="k-fold" transition:fold>
      <p class="x-err" id="{id}-e" role="alert">{error}</p>
    </div>
  {/if}
</div>

<style>
  .field { display: flex; flex-direction: column; gap: 6px; min-width: 0; }
  .top { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-2); }
  .label { font: 500 var(--fs-xs) / 1.3 var(--font-sans); color: var(--text); }
  .counter { font: 400 var(--fs-2xs) / 1 var(--font-mono); color: var(--text-muted); font-variant-numeric: tabular-nums; transition: color var(--dur-fast) var(--ease-standard); }
  .counter.over { color: var(--danger); }
  .box {
    position: relative;
    display: flex;
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface-raised);
    transition: border-color var(--dur-fast) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-standard), background-color var(--dur-base) var(--ease-standard);
  }
  .box:focus-within { border-color: var(--focus); box-shadow: var(--ring); }
  .box.bad { border-color: var(--danger); background: color-mix(in oklab, var(--danger-soft) 45%, var(--surface-raised)); }
  input, textarea, select {
    flex: 1;
    min-width: 0;
    border: 0;
    outline: none;
    background: transparent;
    color: var(--text);
    font: 400 var(--fs-sm) / var(--lh-body) var(--font-sans);
  }
  input:focus-visible, textarea:focus-visible, select:focus-visible { box-shadow: none; }
  input { height: 32px; padding: 0 var(--space-3); }
  textarea { padding: var(--space-2) var(--space-3); resize: vertical; min-height: 64px; }
  select { height: 32px; padding: 0 32px 0 var(--space-3); appearance: none; -webkit-appearance: none; cursor: pointer; }
  select option { background: var(--surface-raised); color: var(--text); }
  .caret { position: absolute; right: 10px; top: 50%; translate: 0 -50%; color: var(--text-muted); pointer-events: none; }
  .x-mono input, .x-mono textarea, .x-mono select { font-family: var(--font-mono); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }
  ::placeholder { color: var(--text-muted); opacity: 0.8; }
  .x-hint { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); }
  .x-err { margin: 0; min-height: 0; color: var(--danger); font-size: var(--fs-xs); line-height: var(--lh-body); }
  .box:has(:disabled) { opacity: 0.55; }

</style>
