// theme and motion preferences, applied as data attributes on <html>
// tokens.css reacts to data-theme, motion.css and styles/settings.css react to data-motion.
// the controls live in the settings screen (components/settings); this is the store they and the rest of the app share.
// pure parts (values, defaults, saving) are in lib/settings.ts

import {
  motionAttr, readMotion, readTheme, saveMotion, saveTheme,
  type MotionChoice, type SaveResult, type Store, type ThemeChoice,
} from "./settings";

export type ThemeMode = ThemeChoice;
export type MotionMode = MotionChoice;

function store(): Store | null {
  try {
    return localStorage;
  } catch {
    // accessing it can throw in some webviews, defaults apply
    return null;
  }
}

class Preferences {
  theme = $state<ThemeMode>(readTheme(store()));
  motion = $state<MotionMode>(readMotion(store()));

  constructor() {
    this.apply();
  }

  // both return the result of the write: the choice is applied to the window either way, the screen shows a failed save
  setTheme(mode: ThemeMode): SaveResult {
    this.theme = mode;
    this.apply();
    return saveTheme(store(), mode);
  }

  setMotion(mode: MotionMode): SaveResult {
    this.motion = mode;
    this.apply();
    return saveMotion(store(), mode);
  }

  // browser preview of a state: shows the values without writing them
  preview(theme: ThemeMode, motion: MotionMode): void {
    this.theme = theme;
    this.motion = motion;
    this.apply();
  }

  // the system answers, for the words under the controls
  get systemDark(): boolean {
    return typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches;
  }
  get systemReduced(): boolean {
    return typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
  }

  private apply(): void {
    const root = document.documentElement;
    if (root.dataset.theme && root.dataset.theme !== this.theme) {
      // a new theme appears at once: colors that fade across the whole window flash
      root.classList.add("no-fade");
      requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove("no-fade")));
    }
    root.dataset.theme = this.theme;
    const attr = motionAttr(this.motion);
    if (attr) root.dataset.motion = attr;
    else delete root.dataset.motion;
  }
}

export const preferences = new Preferences();
