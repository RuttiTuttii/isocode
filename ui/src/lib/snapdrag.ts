// swipe-to-select for thumbs that travel along a track (segmented control, switch, level slider).
// the thumb follows the pointer while dragging, then springs to the nearest stop on release.
// styling contract: the track gets class "dragging" during a drag and a --drag length (px) for the thumb offset,
// without it the thumb sits at its stop. a short press without movement is left to the native click

import type { Action } from "svelte/action";

export interface SnapDragOptions {
  count: number;
  value: number;
  onchange: (index: number) => void;
  // live index under the thumb while dragging, null when the drag ends
  onpreview?: (index: number | null) => void;
  // fixed travel in px between first and last stop, defaults to the track width minus one stop
  travel?: number;
}

const THRESHOLD = 4;

export const snapdrag: Action<HTMLElement, SnapDragOptions> = (node, initial) => {
  let opts = initial;
  let pointerId = -1;
  let startX = 0;
  let startOffset = 0;
  let dragging = false;
  let swallowClick = false;

  const step = () => {
    const travel = opts.travel ?? node.getBoundingClientRect().width * ((opts.count - 1) / opts.count);
    return opts.count > 1 ? travel / (opts.count - 1) : travel;
  };
  const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
  const indexAt = (offset: number) => clamp(Math.round(offset / step()), 0, opts.count - 1);

  function down(e: PointerEvent) {
    if (e.button !== 0 || opts.count < 2) return;
    pointerId = e.pointerId;
    startX = e.clientX;
    startOffset = opts.value * step();
    dragging = false;
  }

  function move(e: PointerEvent) {
    if (e.pointerId !== pointerId) return;
    const dx = e.clientX - startX;
    if (!dragging && Math.abs(dx) > THRESHOLD) {
      dragging = true;
      try {
        node.setPointerCapture(pointerId);
      } catch {
        // synthetic or already-released pointers cannot be captured, dragging still works over the track
      }
      node.classList.add("dragging");
    }
    if (!dragging) return;
    const offset = clamp(startOffset + dx, 0, step() * (opts.count - 1));
    node.style.setProperty("--drag", `${offset}px`);
    opts.onpreview?.(indexAt(offset));
  }

  function up(e: PointerEvent) {
    if (e.pointerId !== pointerId) return;
    pointerId = -1;
    if (!dragging) return;
    const offset = clamp(startOffset + (e.clientX - startX), 0, step() * (opts.count - 1));
    const index = indexAt(offset);
    dragging = false;
    swallowClick = true;
    setTimeout(() => (swallowClick = false), 0);
    node.classList.remove("dragging");
    node.style.removeProperty("--drag");
    opts.onpreview?.(null);
    if (index !== opts.value) opts.onchange(index);
  }

  function click(e: MouseEvent) {
    if (swallowClick) {
      e.stopPropagation();
      e.preventDefault();
    }
  }

  node.style.touchAction = "pan-y";
  node.addEventListener("pointerdown", down);
  node.addEventListener("pointermove", move);
  node.addEventListener("pointerup", up);
  node.addEventListener("pointercancel", up);
  node.addEventListener("click", click, true);

  return {
    update(next) {
      opts = next;
    },
    destroy() {
      node.removeEventListener("pointerdown", down);
      node.removeEventListener("pointermove", move);
      node.removeEventListener("pointerup", up);
      node.removeEventListener("pointercancel", up);
      node.removeEventListener("click", click, true);
    },
  };
};
