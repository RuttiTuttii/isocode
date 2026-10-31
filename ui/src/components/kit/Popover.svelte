<script lang="ts">
  // anchored popover: grows out of its anchor (transform-origin at the anchor), translucent with backdrop blur, no arrow.
  // Esc and a click outside close it. focus moves in unless focus=false (palettes keep the caret in the textarea)
  import type { Snippet } from "svelte";
  import { trapFocus } from "./focus";
  import { enter, leave, portal } from "./motion";

  type Placement = "bottom-start" | "bottom-end" | "bottom" | "top-start" | "top-end" | "top";
  interface Props {
    open: boolean;
    anchor: HTMLElement | null | undefined;
    placement?: Placement;
    width?: number; // px, auto when omitted
    gap?: number;
    role?: "dialog" | "menu" | "listbox" | "tooltip";
    label?: string;
    focus?: boolean;
    id?: string;
    onclose: () => void;
    children: Snippet;
  }
  let {
    open,
    anchor,
    placement = "bottom-start",
    width,
    gap = 6,
    role = "dialog",
    label,
    focus = true,
    id,
    onclose,
    children
  }: Props = $props();

  let node: HTMLDivElement | undefined = $state();
  let pos = $state({ left: 0, top: 0, ox: "0px", oy: "0px", ready: false });

  // place next to the anchor, flip to the other side if it would leave the window, clamp to 8px from the edges
  function place() {
    if (!node || !anchor) return;
    const a = anchor.getBoundingClientRect();
    const w = node.offsetWidth, h = node.offsetHeight;
    const vw = window.innerWidth, vh = window.innerHeight;
    let up = placement.startsWith("top");
    if (up && a.top - gap - h < 8 && a.bottom + gap + h < vh) up = false;
    else if (!up && a.bottom + gap + h > vh - 8 && a.top - gap - h > 8) up = true;
    let left = placement.endsWith("start") ? a.left : placement.endsWith("end") ? a.right - w : a.left + a.width / 2 - w / 2;
    left = Math.max(8, Math.min(left, vw - w - 8));
    const top = up ? a.top - gap - h : a.bottom + gap;
    const ox = Math.max(0, Math.min(w, a.left + a.width / 2 - left));
    pos = { left, top, ox: `${ox}px`, oy: up ? "100%" : "0px", ready: true };
    // a popover opened from a sheet or drawer has to sit above it
    node.classList.toggle("over-modal", !!anchor.closest('[aria-modal="true"]'));
  }

  $effect(() => {
    if (!open || !node) return;
    place();
    const ro = new ResizeObserver(place);
    ro.observe(node);
    const outside = (e: PointerEvent) => {
      const t = e.target as Node;
      if (node?.contains(t) || anchor?.contains(t)) return;
      onclose();
    };
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    document.addEventListener("pointerdown", outside, true);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
      document.removeEventListener("pointerdown", outside, true);
    };
  });
</script>

{#if open}
  <div
    bind:this={node}
    use:portal
    use:trapFocus={{ onescape: onclose, trap: false, autofocus: focus }}
    class="pop"
    {id}
    {role}
    aria-label={label}
    style:left="{pos.left}px"
    style:top="{pos.top}px"
    style:width={width ? `${width}px` : undefined}
    style:transform-origin="{pos.ox} {pos.oy}"
    style:visibility={pos.ready ? "visible" : "hidden"}
    in:enter={{ scale: 0.96, dur: "--dur-base" }}
    out:leave={{ scale: 0.97 }}
  >
    {@render children()}
  </div>
{/if}

<style>
  .pop {
    position: fixed;
    z-index: var(--z-popover);
    max-width: calc(100vw - 16px);
    max-height: min(70vh, 560px);
    overflow: auto;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: color-mix(in oklab, var(--surface-raised) 86%, transparent);
    backdrop-filter: blur(18px) saturate(1.1);
    -webkit-backdrop-filter: blur(18px) saturate(1.1);
    box-shadow: var(--shadow-2);
    color: var(--text);
    font-size: var(--fs-sm);
  }
  .pop:global(.over-modal) { z-index: calc(var(--z-modal) + 1); }
  .pop:focus-visible { box-shadow: var(--shadow-2), var(--ring); }
</style>
