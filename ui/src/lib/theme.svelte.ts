// theme and motion preferences, applied as data attributes on <html>
// tokens.css reacts to data-theme, motion.css reacts to data-motion

export type ThemeMode = "light" | "dark" | "system";
export type MotionMode = "full" | "off";

const THEME_KEY = "isocode.theme";
const MOTION_KEY = "isocode.motion";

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

class Preferences {
  theme = $state<ThemeMode>(initialTheme());
  motion = $state<MotionMode>(initialMotion());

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

  private apply(): void {
    const root = document.documentElement;
    root.dataset.theme = this.theme;
    if (this.motion === "off") root.dataset.motion = "off";
    else delete root.dataset.motion;
  }
}

export const preferences = new Preferences();
