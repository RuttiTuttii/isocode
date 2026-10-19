// theme and motion preferences, applied as data attributes on <html>
// tokens.css reacts to data-theme, motion.css reacts to data-motion

import type { MarkMix, MarkSetId, MarkState } from "./marks";

export type ThemeMode = "light" | "dark" | "system";
export type MotionMode = "full" | "off";

const THEME_KEY = "isocode.theme";
const MOTION_KEY = "isocode.motion";
const MARKS_KEY = "isocode.marks";

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    // storage can be blocked in some webviews, defaults apply
    return null;
  }
}

function write(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // preference just won't persist
  }
}

function initialTheme(): ThemeMode {
  const stored = read(THEME_KEY);
  // light is the default until every screen is migrated off raw colors
  return stored === "dark" || stored === "system" ? stored : "light";
}

function initialMotion(): MotionMode {
  return read(MOTION_KEY) === "off" ? "off" : "full";
}

const MARK_SETS: MarkSetId[] = ["spark", "ink", "iso", "origami", "flock", "slash"];

function initialMarks(): { base: MarkSetId; mix: MarkMix } {
  try {
    const raw = JSON.parse(read(MARKS_KEY) ?? "null") as { base?: string; mix?: Record<string, string> } | null;
    const base = MARK_SETS.find((id) => id === raw?.base) ?? "spark";
    const mix: MarkMix = {};
    for (const [state, id] of Object.entries(raw?.mix ?? {})) {
      const known = MARK_SETS.find((s) => s === id);
      if (known) mix[state as MarkState] = known;
    }
    return { base, mix };
  } catch {
    return { base: "spark", mix: {} };
  }
}

class Preferences {
  theme = $state<ThemeMode>(initialTheme());
  motion = $state<MotionMode>(initialMotion());
  markBase = $state<MarkSetId>(initialMarks().base);
  markMix = $state<MarkMix>(initialMarks().mix);

  constructor() {
    this.apply();
  }

  setTheme(mode: ThemeMode): void {
    this.theme = mode;
    write(THEME_KEY, mode);
    this.apply();
  }

  setMotion(mode: MotionMode): void {
    this.motion = mode;
    write(MOTION_KEY, mode);
    this.apply();
  }

  // set used for one state: a per-state override wins over the base set
  markFor(state: MarkState): MarkSetId {
    return this.markMix[state] ?? this.markBase;
  }

  // choosing a whole set clears any mix
  setMarkBase(id: MarkSetId): void {
    this.markBase = id;
    this.markMix = {};
    this.saveMarks();
  }

  setMarkFor(state: MarkState, id: MarkSetId): void {
    this.markMix = { ...this.markMix, [state]: id };
    this.saveMarks();
  }

  resetMarks(): void {
    this.markBase = "spark";
    this.markMix = {};
    this.saveMarks();
  }

  private saveMarks(): void {
    write(MARKS_KEY, JSON.stringify({ base: this.markBase, mix: this.markMix }));
  }

  private apply(): void {
    const root = document.documentElement;
    root.dataset.theme = this.theme;
    if (this.motion === "off") root.dataset.motion = "off";
    else delete root.dataset.motion;
  }
}

export const preferences = new Preferences();
