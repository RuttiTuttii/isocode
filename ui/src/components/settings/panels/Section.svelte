<script lang="ts">
  // a settings section the way the existing ones look: serif title, one muted line, then cards
  import type { Snippet } from "svelte";

  interface Props {
    title: string;
    subtitle?: string;
    actions?: Snippet;
    children: Snippet;
  }
  let { title, subtitle, actions, children }: Props = $props();
</script>

<section class="sec">
  <header class="head">
    <div class="titles">
      <h2 class="title">{title}</h2>
      {#if subtitle}<p class="sub">{subtitle}</p>{/if}
    </div>
    {#if actions}<div class="acts">{@render actions()}</div>{/if}
  </header>
  <div class="body">{@render children()}</div>
</section>

<style>
  .sec { display: flex; flex-direction: column; gap: var(--space-4); max-width: 880px; min-width: 0; }
  .head { display: flex; align-items: flex-end; gap: var(--space-4); }
  .titles { flex: 1; min-width: 0; }
  .title { margin: 0; font: 400 var(--fs-xl) / var(--lh-snug) var(--font-display); letter-spacing: var(--tracking-tight); }
  .sub { margin: var(--space-1) 0 0; color: var(--text-muted); font-size: var(--fs-sm); }
  .acts { display: flex; gap: var(--space-2); flex: none; }
  .body { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; }
</style>
