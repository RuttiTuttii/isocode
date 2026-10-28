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

// the level the person chose (settings: data-motion), or what the system asks for when they chose nothing.
// "reduced" keeps fades, "off" (and a system request for less motion) changes everything at once
export type MotionLevel = "full" | "reduced" | "off";

export function motionLevel(): MotionLevel {
  const level = document.documentElement.dataset.motion;
  if (level === "full" || level === "reduced" || level === "off") return level;
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "off" : "full";
}

// web animations with the level respected: plays at "full" (and at "reduced" when `fades` is set, for opacity-only
// keyframes), otherwise resolves at once. a cancelled animation resolves too
export async function play(el: Element, keyframes: Keyframe[], options: KeyframeAnimationOptions, fades = false): Promise<void> {
  const level = motionLevel();
  if (level === "off" || (level === "reduced" && !fades) || typeof el.animate !== "function") return;
  try {
    await el.animate(keyframes, options).finished;
  } catch {
    // cancelled by a newer animation: nothing to wait for
  }
}

// drops what an animation with fill "forwards" left on an element
export const settle = (el: Element): void => el.getAnimations().forEach((a) => a.cancel());
