// behaviour of a modal dialog as a svelte action: the focus goes in (to [data-autofocus], else the first control), Tab stays
// inside, Esc closes unless the dialog is busy, and whoever opened it gets the focus back

import type { Action } from "svelte/action";

export interface DialogParams {
  onclose: () => void;
  // a call is running: Esc must not abandon it
  busy?: boolean;
}

const CONTROLS = "button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], [tabindex]:not([tabindex='-1'])";

export const dialog: Action<HTMLElement, DialogParams> = (node, params) => {
  let current = params;
  const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  const controls = () => Array.from(node.querySelectorAll<HTMLElement>(CONTROLS)).filter((el) => el.offsetParent !== null);

  // on the window, not on the dialog: a disabled control that held the focus drops it to the page, and the keys must still work
  function onkeydown(e: KeyboardEvent) {
    if (e.key === "Escape") {
      // the screen under the dialog (settings) closes on Esc too: this one is the dialog's
      e.preventDefault();
      e.stopPropagation();
      if (!current.busy) current.onclose();
      return;
    }
    if (e.key !== "Tab") return;
    const items = controls();
    if (items.length === 0) return;
    const first = items[0]!;
    const last = items[items.length - 1]!;
    if (!node.contains(document.activeElement)) {
      e.preventDefault();
      (e.shiftKey ? last : first).focus();
    } else if (e.shiftKey && (document.activeElement === first || document.activeElement === node)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }

  window.addEventListener("keydown", onkeydown, true);
  queueMicrotask(() => (node.querySelector<HTMLElement>("[data-autofocus]") ?? controls()[0] ?? node).focus({ preventScroll: true }));

  return {
    update: (next) => void (current = next),
    destroy() {
      window.removeEventListener("keydown", onkeydown, true);
      queueMicrotask(() => opener?.isConnected && opener.focus({ preventScroll: true }));
    },
  };
};
