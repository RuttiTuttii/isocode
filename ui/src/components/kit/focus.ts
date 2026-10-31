// focus handling for floating layers: keep Tab inside, Esc closes, focus returns to the opener
const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function focusables(root: HTMLElement): HTMLElement[] {
  return [...root.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => !el.closest("[inert]"));
}

interface TrapOpts {
  onescape?: () => void;
  trap?: boolean; // false: only Esc and focus return (popovers)
  autofocus?: boolean;
}

export function trapFocus(node: HTMLElement, opts: TrapOpts = {}) {
  let o = opts;
  const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;

  // first [data-autofocus], else the first control, else the layer itself
  if (o.autofocus !== false) {
    queueMicrotask(() => {
      const first = node.querySelector<HTMLElement>("[data-autofocus]") ?? focusables(node)[0];
      if (first) first.focus({ preventScroll: true });
      else {
        node.tabIndex = -1;
        node.focus({ preventScroll: true });
      }
    });
  }

  function onkey(e: KeyboardEvent) {
    if (e.key === "Escape" && o.onescape) {
      e.preventDefault();
      e.stopPropagation();
      o.onescape();
      return;
    }
    if (e.key !== "Tab" || o.trap === false) return;
    const list = focusables(node);
    if (list.length === 0) return e.preventDefault();
    const first = list[0]!, last = list[list.length - 1]!;
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  }
  node.addEventListener("keydown", onkey);

  return {
    update(next: TrapOpts) {
      o = next;
    },
    destroy() {
      node.removeEventListener("keydown", onkey);
      if (opener && opener.isConnected) opener.focus({ preventScroll: true });
    }
  };
}
