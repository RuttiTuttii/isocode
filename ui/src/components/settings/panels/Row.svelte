<script lang="ts">
  // one settings row: title and hint on the left, the control on the right, a line above the next row
  import type { Snippet } from "svelte";

  interface Props {
    title: string;
    hint?: string;
    id?: string; // id of the control, the title becomes its label
    children: Snippet;
  }
  let { title, hint, id, children }: Props = $props();
</script>

<div class="row x-set-row">
  <div class="left">
    {#if id}<label class="title" for={id}>{title}</label>{:else}<p class="title">{title}</p>{/if}
    {#if hint}<p class="x-hint">{hint}</p>{/if}
  </div>
  <div class="right">{@render children()}</div>
</div>

<style>
  .row {
    display: grid;
    grid-template-columns: minmax(180px, 224px) minmax(0, 1fr);
    gap: var(--space-5);
    padding: var(--space-5);
  }
  :global(.x-set-row + .x-set-row) { border-top: 1px solid var(--border); }
  .title { display: block; margin: 0; font: 600 var(--fs-sm) / 1.4 var(--font-sans); }
  .x-hint { margin: var(--space-1) 0 0; color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); }
  .right { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-2); min-width: 0; }
</style>
