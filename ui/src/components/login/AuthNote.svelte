<script lang="ts">
  // the line above the button for what belongs to no field: no connection, a rate limit, a text of the service.
  // it opens and closes in height (no jump of the button below), `role="alert"` reads it out
  let { text }: { text: string } = $props();

  // keeps the last words on screen while the line folds away
  let last = $state("");
  $effect(() => {
    if (text) last = text;
  });
</script>

<div class="wrap" class:open={!!text}>
  <div class="inner">
    <p class="note" role={text ? "alert" : undefined}>
      <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4 21 19H3z" /><path d="M12 10v4M12 16.5v.5" /></svg>
      <span>{text || last}</span>
    </p>
  </div>
</div>

<style>
  .wrap { display: grid; grid-template-rows: 0fr; opacity: 0; transition: grid-template-rows var(--dur-base) var(--ease-out), opacity var(--dur-base) var(--ease-standard); }
  .wrap.open { grid-template-rows: 1fr; opacity: 1; }
  .inner { overflow: hidden; }
  .note { margin: 0 0 var(--space-3); padding: var(--space-2) var(--space-3); display: flex; gap: var(--space-2); align-items: flex-start; border: 1px solid color-mix(in oklab, var(--danger) 40%, transparent); border-left-width: 3px; border-left-color: var(--danger); border-radius: var(--radius-sm); background: var(--danger-soft); color: var(--text); font-size: var(--fs-sm); line-height: 1.35; }
  .note .ico { width: 1rem; height: 1rem; flex: none; margin-top: 1px; color: var(--danger); fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
</style>
