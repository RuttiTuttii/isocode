// motion helpers that read the design tokens at run time, so every js-driven transition obeys data-motion and
// prefers-reduced-motion exactly like the css ones. no durations or curves are defined here, only parsed
import type { TransitionConfig } from "svelte/transition";
import "./kit.css";

type Easing = (t: number) => number;

const root = (): HTMLElement => document.documentElement;

// raw token value, for example "240ms" or "cubic-bezier(...)"
export function token(name: string): string {
  return getComputedStyle(root()).getPropertyValue(name).trim();
}

// a duration token in milliseconds ("240ms" or "0.24s")
export function ms(name: string): number {
  const raw = token(name);
  const n = parseFloat(raw);
  if (!Number.isFinite(n)) return 0;
  return raw.endsWith("ms") ? n : n * 1000;
}

// px distance token (--rise, --slide)
export function px(name: string): number {
  const n = parseFloat(token(name));
  return Number.isFinite(n) ? n : 0;
}

// cubic-bezier as a js easing: solve x(t) = p by newton steps, then return y(t)
function bezier(x1: number, y1: number, x2: number, y2: number): Easing {
  const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
  const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
  const sx = (t: number) => ((ax * t + bx) * t + cx) * t;
  const sy = (t: number) => ((ay * t + by) * t + cy) * t;
  const dx = (t: number) => (3 * ax * t + 2 * bx) * t + cx;
  return (p) => {
    if (p <= 0) return 0;
    if (p >= 1) return 1;
    let t = p;
    for (let i = 0; i < 8; i++) {
      const d = dx(t);
      if (Math.abs(d) < 1e-6) break;
      t -= (sx(t) - p) / d;
    }
    t = Math.min(1, Math.max(0, t));
    return sy(t);
  };
}

// css linear(a, b, c ...) with evenly spaced stops, the form --ease-spring uses
function piecewise(stops: number[]): Easing {
  const n = stops.length - 1;
  return (p) => {
    if (p <= 0) return stops[0] ?? 0;
    if (p >= 1) return stops[n] ?? 1;
    const x = p * n;
    const i = Math.floor(x);
    const a = stops[i] ?? 0, b = stops[i + 1] ?? 1;
    return a + (b - a) * (x - i);
  };
}

const cache = new Map<string, Easing>();

// an easing token as a js function, cached by its text
export function ease(name: string): Easing {
  const raw = token(name);
  const hit = cache.get(raw);
  if (hit) return hit;
  const nums = (raw.match(/-?\d*\.?\d+/g) ?? []).map(Number);
  let fn: Easing = (t) => t;
  if (raw.startsWith("cubic-bezier") && nums.length === 4) fn = bezier(nums[0]!, nums[1]!, nums[2]!, nums[3]!);
  else if (raw.startsWith("linear(") && nums.length > 1) fn = piecewise(nums);
  cache.set(raw, fn);
  return fn;
}

// svelte transitions on tokens. "in" uses ease-out (or the spring), "out" uses ease-in and the shorter duration

interface MoveOpts {
  y?: number; // px, positive moves down
  x?: number;
  scale?: number;
  dur?: string; // duration token name
  curve?: string; // easing token name
  delay?: number; // stagger position, multiplied by --stagger
}

export function enter(_node: Element, o: MoveOpts = {}): TransitionConfig {
  const y = o.y ?? 0, x = o.x ?? 0, s = o.scale ?? 1;
  return {
    delay: (o.delay ?? 0) * ms("--stagger"),
    duration: ms(o.dur ?? "--dur-slow"),
    easing: ease(o.curve ?? "--ease-out"),
    css: (t, u) => `opacity:${t};transform:translate(${x * u}px,${y * u}px) scale(${s + (1 - s) * t})`
  };
}

export function leave(_node: Element, o: MoveOpts = {}): TransitionConfig {
  const y = o.y ?? 0, x = o.x ?? 0, s = o.scale ?? 1;
  return {
    duration: ms(o.dur ?? "--dur-fast"),
    easing: ease(o.curve ?? "--ease-in"),
    css: (t, u) => `opacity:${t};transform:translate(${x * u}px,${y * u}px) scale(${s + (1 - s) * t})`
  };
}

export function fade(_node: Element, o: { dur?: string; curve?: string } = {}): TransitionConfig {
  return { duration: ms(o.dur ?? "--dur-base"), easing: ease(o.curve ?? "--ease-standard"), css: (t) => `opacity:${t}` };
}

// a row folds its height through grid rows and fades, neighbours follow in layout. give the node class k-fold and one child
export function fold(_node: Element, o: { dur?: string; curve?: string } = {}): TransitionConfig {
  return {
    duration: ms(o.dur ?? "--dur-base"),
    easing: ease(o.curve ?? "--ease-in-out"),
    css: (t) => `display:grid;grid-template-rows:${t}fr;opacity:${t};overflow:hidden`
  };
}

// count from one number to another on animation frames, the callback gets every frame value
export function tween(from: number, to: number, apply: (v: number) => void, dur = "--dur-slower"): () => void {
  const total = ms(dur);
  if (total <= 16 || from === to) {
    apply(to);
    return () => {};
  }
  const curve = ease("--ease-out");
  const start = performance.now();
  let raf = 0;
  const step = (now: number) => {
    const p = Math.min(1, (now - start) / total);
    apply(from + (to - from) * curve(p));
    if (p < 1) raf = requestAnimationFrame(step);
  };
  raf = requestAnimationFrame(step);
  return () => cancelAnimationFrame(raf);
}

// FLIP for a sliding indicator: the element already sits at its new box, play it from the old one
export function glide(el: HTMLElement, from: DOMRect | null, curve = "--ease-spring"): void {
  if (!from || from.width === 0) return;
  const to = el.getBoundingClientRect();
  if (to.width === 0) return;
  const dx = from.left - to.left, sx = from.width / to.width;
  if (Math.abs(dx) < 0.5 && Math.abs(sx - 1) < 0.01) return;
  el.animate(
    [{ transform: `translateX(${dx}px) scaleX(${sx})` }, { transform: "none" }],
    { duration: ms("--dur-slow"), easing: token(curve) || "ease-out" }
  );
}

// replay a one-shot css animation class (shake on error)
export function replay(el: HTMLElement | null | undefined, cls: string): void {
  if (!el) return;
  el.classList.remove(cls);
  void el.offsetWidth;
  el.classList.add(cls);
}

// move a floating layer to <body>, so transformed ancestors never trap position: fixed
export function portal(node: HTMLElement) {
  document.body.appendChild(node);
  return { destroy: () => node.remove() };
}

// how long a "copied" or "saved" confirmation stays before it turns back, a reading pause, not an animation
export const HOLD_MS = 1600;
