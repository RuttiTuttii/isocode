<script lang="ts">
  // modal sheet near the top of the window: the dim fades in, the panel rises 12px with scale .97 -> 1 on the spring,
  // its rows cascade. leaves shorter and without the spring. traps focus, Esc closes, focus goes back where it came from
  import type { Snippet } from "svelte";
  import { enter, fade, leave, portal } from "./motion";
  import { trapFocus } from "./focus";

  interface Props {
    open: boolean;
    title: string;
    subtitle?: string;
    width?: number; // px
    onclose: () => void;
    children: Snippet;
    actions?: Snippet;
  }
  let { open, title, subtitle, width = 480, onclose, children, actions }: Props = $props();

  const uid = `sheet-${Math.random().toString(36).slice(2, 8)}`;
</script>

{#if open}
  <div class="layer" use:portal>
    <div class="dim" transition:fade aria-hidden="true" onclick={onclose}></div>
    <div
      class="sheet"
      role="dialog"
      aria-modal="true"
      aria-labelledby="{uid}-t"
      style:width="min({width}px, calc(100vw - 48px))"
      use:trapFocus={{ onescape: onclose }}
      in:enter={{ y: 12, scale: 0.97, curve: "--ease-spring" }}
      out:leave={{ scale: 0.98 }}
    >
      <header class="head">
        <h2 id="{uid}-t" class="title">{title}</h2>
        {#if subtitle}<p class="sub">{subtitle}</p>{/if}
      </header>
      <div class="body">{@render children()}</div>
      {#if actions}<footer class="actions">{@render actions()}</footer>{/if}
    </div>
  </div>
{/if}

<style>
  .layer {
    position: fixed;
    inset: 0;
    z-index: var(--z-modal);
    display: flex;
    justify-content: center;
    align-items: flex-start;
    padding-top: 12vh;
  }
  .dim {
    position: absolute;
    inset: 0;
    background: var(--overlay);
    backdrop-filter: blur(2px);
  }
  .sheet {
    position: relative;
    display: flex;
    flex-direction: column;
    max-height: 76vh;
    border: 1px solid var(--border);
    border-radius: 14px;
    background: var(--surface-raised);
    box-shadow: var(--shadow-3);
    color: var(--text);
    transform-origin: 50% 0;
  }
  .head { padding: var(--space-5) var(--space-5) 0; }
  .title {
    margin: 0;
    font: 400 var(--fs-xl) / var(--lh-snug) var(--font-display);
    letter-spacing: var(--tracking-tight);
  }
  .sub { margin: var(--space-1) 0 0; color: var(--text-muted); font-size: var(--fs-sm); line-height: var(--lh-body); }
  .body {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    min-height: 0;
    overflow: auto;
    padding: var(--space-4) var(--space-5);
  }
  /* the inside cascades in after the panel lands */
  .body > :global(*) { animation: m-rise var(--dur-slow) var(--ease-out) both; animation-delay: calc((var(--i, 0) + 2) * var(--stagger)); }
  .body > :global(:nth-child(2)) { --i: 1; }
  .body > :global(:nth-child(3)) { --i: 2; }
  .body > :global(:nth-child(4)) { --i: 3; }
  .body > :global(:nth-child(5)) { --i: 4; }
  .body > :global(:nth-child(6)) { --i: 5; }
  .body > :global(:nth-child(7)) { --i: 6; }
  .body > :global(:nth-child(n + 8)) { --i: 7; }
  .actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--space-2);
    padding: var(--space-4) var(--space-5);
    border-top: 1px solid var(--border);
  }
</style>
