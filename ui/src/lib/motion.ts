// svelte actions that drive the css motion primitives in styles/motion.css

import type { Action } from "svelte/action";

// data-motion wins over the system: "full" plays everything even when the system asks for less
const reducedMotion = () => {
  const level = document.documentElement.dataset.motion;
  if (level === "off" || level === "reduced") return true;
  if (level === "full") return false;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
};

// reveal once when the element scrolls into view: <section use:reveal>
export const reveal: Action<HTMLElement, { threshold?: number } | undefined> = (node, options) => {
  node.classList.add("reveal");
  if (reducedMotion() || typeof IntersectionObserver === "undefined") {
    node.classList.add("in");
    return {};
  }
  const observer = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        node.classList.add("in");
        observer.disconnect();
      }
    },
    { threshold: options?.threshold ?? 0.15 }
  );
  observer.observe(node);
  return { destroy: () => observer.disconnect() };
};

// number the direct children so css can offset them: <ul use:stagger>
// capped so long lists never feel slow
export const stagger: Action<HTMLElement, { max?: number } | undefined> = (node, options) => {
  const max = options?.max ?? 8;
  const number = () => {
    Array.from(node.children).forEach((child, index) => {
      (child as HTMLElement).style.setProperty("--i", String(Math.min(index, max)));
    });
  };
  number();
  const observer = new MutationObserver(number);
  observer.observe(node, { childList: true });
  return { destroy: () => observer.disconnect() };
};

// restart a css animation on demand, used by the motion demos
export function replay(node: HTMLElement): void {
  node.style.animation = "none";
  void node.offsetWidth;
  node.style.animation = "";
}
