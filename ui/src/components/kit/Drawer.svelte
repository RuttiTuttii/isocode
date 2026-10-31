<script lang="ts">
  // side panel on the right, 420px, rides in on the spring. same focus rules as a sheet
  import type { Snippet } from "svelte";
  import { enter, fade, leave, portal } from "./motion";
  import { trapFocus } from "./focus";
  import IconButton from "./IconButton.svelte";

  interface Props {
    open: boolean;
    title: string;
    subtitle?: string;
    width?: number;
    onclose: () => void;
    children: Snippet;
    actions?: Snippet;
  }
  let { open, title, subtitle, width = 420, onclose, children, actions }: Props = $props();
  const uid = `drawer-${Math.random().toString(36).slice(2, 8)}`;
</script>

{#if open}
  <div class="layer" use:portal>
    <div class="dim" transition:fade aria-hidden="true" onclick={onclose}></div>
    <div
      class="drawer"
      role="dialog"
      aria-modal="true"
      aria-labelledby="{uid}-t"
      style:width="{width}px"
      use:trapFocus={{ onescape: onclose }}
      in:enter={{ x: width, curve: "--ease-spring" }}
      out:leave={{ x: width * 0.6, dur: "--dur-base" }}
    >
      <header class="head">
        <div class="titles">
          <h2 id="{uid}-t" class="title">{title}</h2>
          {#if subtitle}<p class="sub">{subtitle}</p>{/if}
        </div>
        <IconButton icon="x" label="Закрыть" tip="bottom" onclick={onclose} />
      </header>
      <div class="body">{@render children()}</div>
      {#if actions}<footer class="actions">{@render actions()}</footer>{/if}
    </div>
  </div>
{/if}

<style>
  .layer { position: fixed; inset: 0; z-index: var(--z-modal); }
  .dim { position: absolute; inset: 0; background: color-mix(in oklab, var(--overlay) 55%, transparent); }
  .drawer {
    position: absolute;
    top: 0;
    right: 0;
    bottom: 0;
    max-width: 100vw;
    display: flex;
    flex-direction: column;
    border-left: 1px solid var(--border);
    background: var(--surface-raised);
    box-shadow: var(--shadow-3);
  }
  /* the spring overshoots to the left; this strip keeps the right edge covered while it does */
  .drawer::after {
    content: "";
    position: absolute;
    top: 0;
    bottom: 0;
    left: 100%;
    width: 48px;
    background: var(--surface-raised);
  }
  .head {
    display: flex;
    align-items: flex-start;
    gap: var(--space-3);
    padding: var(--space-4) var(--space-4) var(--space-3) var(--space-5);
    border-bottom: 1px solid var(--border);
  }
  .titles { flex: 1; min-width: 0; }
  .title {
    margin: 0;
    font: 400 var(--fs-xl) / var(--lh-snug) var(--font-display);
    letter-spacing: var(--tracking-tight);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .sub { margin: 2px 0 0; color: var(--text-muted); font-size: var(--fs-xs); }
  .body { flex: 1; min-height: 0; overflow: auto; padding: var(--space-4) var(--space-5); }
  .actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-5);
    border-top: 1px solid var(--border);
  }
</style>
