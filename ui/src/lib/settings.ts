// settings screen: sections, route, defaults, saving and the diagnostics report. pure logic only, no DOM and no runtime
// imports from the app, so `npm run test:events` covers this file (scripts/settings.test.ts).
// design: docs/design/settings-projects (SPEC.md, "экран В"). every setting is applied and written at once, there is no save button.
// what is stored here is only UI taste (theme, motion level, the auto-check flag): nothing secret, no keys, no paths of projects.

import type { PreflightReport } from "./setup";

// ---- sections and the address ---------------------------------------------------------------------------

export type SectionId = "appearance" | "model" | "git" | "projects" | "updates" | "sandbox" | "memory" | "skills" | "mcp" | "plugins" | "context" | "chats" | "about";

export const SECTIONS: { id: SectionId; title: string }[] = [
  { id: "appearance", title: "Внешний вид" },
  { id: "model", title: "Модель" },
  { id: "git", title: "Git" },
  { id: "projects", title: "Проекты" },
  { id: "updates", title: "Обновления" },
  { id: "sandbox", title: "Песочница" },
  { id: "memory", title: "Память" },
  { id: "skills", title: "Скиллы" },
  { id: "mcp", title: "MCP" },
  { id: "plugins", title: "Плагины" },
  { id: "context", title: "Контекст" },
  { id: "chats", title: "Чаты" },
  { id: "about", title: "О программе" },
];

const SECTION_IDS = new Set<string>(SECTIONS.map((s) => s.id));
export const isSection = (value: string | null | undefined): value is SectionId => !!value && SECTION_IDS.has(value);

// states of the browser preview, #/settings?state=...; the key is what the address says, aliases keep the mockup's names working
export const STUB_STATES = [
  "default", "changed", "saved", "error", "model-guest", "model-key", "git-system", "git-portable", "git-missing", "git-dl",
  "projects", "updates", "update", "sandbox", "about", "about-copied",
] as const;
export type StubState = (typeof STUB_STATES)[number];

const STUB_ALIASES: Record<string, StubState> = {
  appearance: "default", "appearance-changed": "changed", "save-error": "error", "updates-found": "update",
};

export function stubState(value: string | null | undefined): StubState | null {
  if (!value) return null;
  const v = STUB_ALIASES[value] ?? value;
  return (STUB_STATES as readonly string[]).includes(v) ? (v as StubState) : null;
}

// the section a preview state is about, so the page opens on it
export function stubSection(state: StubState): SectionId {
  if (state === "default" || state === "changed" || state === "saved" || state === "error") return "appearance";
  if (state.startsWith("model")) return "model";
  if (state.startsWith("git")) return "git";
  if (state === "projects") return "projects";
  if (state === "updates" || state === "update") return "updates";
  if (state === "sandbox") return "sandbox";
  return "about";
}

export interface SettingsRoute {
  open: boolean;
  section: SectionId | null;
  state: StubState | null;
}

// #/settings, #/settings/git, #/settings/git?state=git-missing
export function parseSettingsHash(hash: string): SettingsRoute {
  const [path = "", query = ""] = hash.split("?");
  const m = /^#\/settings(?:\/([^/]*))?\/?$/.exec(path);
  if (!m) return { open: false, section: null, state: null };
  const state = stubState(new URLSearchParams(query).get("state"));
  const section = isSection(m[1]) ? m[1] : state ? stubSection(state) : null;
  return { open: true, section, state };
}

// #/settings?state=changed&theme=light: which explicit theme the «изменено» previews show (dark when not named)
export function stubTheme(hash: string): "light" | "dark" {
  return new URLSearchParams(hash.split("?")[1] ?? "").get("theme") === "light" ? "light" : "dark";
}

export const sectionHash = (id: SectionId): string => `#/settings/${id}`;

// ---- values and defaults -------------------------------------------------------------------------------

export type ThemeChoice = "light" | "dark" | "system";
export type MotionChoice = "full" | "reduced" | "off" | "system";

export const THEME_OPTIONS: { id: ThemeChoice; label: string }[] = [
  { id: "light", label: "Светлая" },
  { id: "dark", label: "Тёмная" },
  { id: "system", label: "Как в системе" },
];
export const MOTION_OPTIONS: { id: MotionChoice; label: string }[] = [
  { id: "full", label: "Полные" },
  { id: "reduced", label: "Уменьшенные" },
  { id: "off", label: "Выключены" },
  { id: "system", label: "Как в системе" },
];

export type SettingKey = "theme" | "motion";

export const DEFAULTS = { theme: "system" as ThemeChoice, motion: "system" as MotionChoice };

export const isTheme = (v: unknown): v is ThemeChoice => v === "light" || v === "dark" || v === "system";
export const isMotion = (v: unknown): v is MotionChoice => v === "full" || v === "reduced" || v === "off" || v === "system";

export const isDefault = <K extends SettingKey>(key: K, value: (typeof DEFAULTS)[K]): boolean => DEFAULTS[key] === value;

// the same Storage shape localStorage has, so tests can pass a fake
export interface Store {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
}

export const KEYS = {
  theme: "isocode.theme",
  // the old key held only "off" or "full" ("full" meant "whatever the system says"), so the four levels live under a new one
  motion: "isocode.motion.level",
  legacyMotion: "isocode.motion",
} as const;

// storage can be blocked in some webviews: nothing here ever throws
function read(store: Store | null, key: string): string | null {
  try {
    return store ? store.getItem(key) : null;
  } catch {
    return null;
  }
}

export function readTheme(store: Store | null): ThemeChoice {
  const v = read(store, KEYS.theme);
  return isTheme(v) ? v : DEFAULTS.theme;
}

export function readMotion(store: Store | null): MotionChoice {
  const v = read(store, KEYS.motion);
  if (isMotion(v)) return v;
  // a copy that only knows the old key: "off" was a choice, "full" was the default
  return read(store, KEYS.legacyMotion) === "off" ? "off" : DEFAULTS.motion;
}

export type SaveResult = { ok: true } | { ok: false; error: string };

// writes and reads back: a blocked or full storage that swallows the write must not look like a save
export function writeSetting(store: Store | null, key: string, value: string): SaveResult {
  if (!store) return { ok: false, error: "хранилище настроек недоступно в этом окне" };
  try {
    store.setItem(key, value);
    if (store.getItem(key) !== value) return { ok: false, error: "хранилище настроек не приняло значение" };
    return { ok: true };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? (e.name && e.name !== "Error" ? `${e.name}: ${e.message}` : e.message) : String(e) };
  }
}

export const saveTheme = (store: Store | null, v: ThemeChoice) => writeSetting(store, KEYS.theme, v);
export const saveMotion = (store: Store | null, v: MotionChoice) => writeSetting(store, KEYS.motion, v);

// the value of <html data-motion>: no attribute means "как в системе" and lets prefers-reduced-motion decide
export const motionAttr = (m: MotionChoice): "full" | "reduced" | "off" | null => (m === "system" ? null : m);

// ---- words under the controls --------------------------------------------------------------------------

export function themeSay(theme: ThemeChoice, systemDark: boolean): string {
  return theme === "system" ? `Сейчас в системе ${systemDark ? "тёмная" : "светлая"}.` : "Не зависит от системы.";
}

export function motionSay(motion: MotionChoice, systemReduced: boolean): string {
  switch (motion) {
    case "full": return "Все переходы и штрихи пера.";
    case "reduced": return "Остаются плавные появления и смена цвета. Без сдвигов, без дорисовки штрихов.";
    case "off": return "Всё меняется мгновенно. Индикаторы работы стоят на месте.";
    default:
      return systemReduced
        ? "В системе включено «уменьшение движения», поэтому выключены."
        : "В системе не включено «уменьшение движения», поэтому полные.";
  }
}

// is a transition worth a smooth scroll: the same rule the css uses
export const smoothScroll = (m: MotionChoice, systemReduced: boolean): boolean => m === "full" || (m === "system" && !systemReduced);

// ---- badges in the table of contents -------------------------------------------------------------------

export type Badge = { kind: "warn"; label: string } | { kind: "version"; label: string };

export interface BadgeInput {
  gitMissing: boolean;
  // section that holds a setting which failed to save
  saveErrorIn: SectionId | null;
  updateVersion: string | null;
}

// the contents list marks where attention is needed: a sign and a word for screen readers, the version for an update
export function navBadges(input: BadgeInput): Partial<Record<SectionId, Badge>> {
  const out: Partial<Record<SectionId, Badge>> = {};
  if (input.gitMissing) out.git = { kind: "warn", label: "нужно внимание" };
  if (input.saveErrorIn) out[input.saveErrorIn] = { kind: "warn", label: "ошибка сохранения" };
  if (input.updateVersion) out.updates = { kind: "version", label: input.updateVersion };
  return out;
}

// the section under the top edge of the scroller: the last one whose top has passed the line
export function currentSection(tops: { id: SectionId; top: number }[], line: number): SectionId {
  let current: SectionId = tops[0]?.id ?? "appearance";
  for (const t of tops) if (t.top <= line) current = t.id;
  return current;
}

// ---- git row, from the preflight report ----------------------------------------------------------------

export interface GitWhere {
  found: boolean;
  source: "system" | "portable" | "custom" | "unknown";
  version: string;
  path: string;
}

export function gitWhere(report: PreflightReport | null): GitWhere {
  const row = report?.checks.find((c) => c.id === "git");
  if (!row) return { found: false, source: "unknown", version: "", path: "" };
  const data = (row.data ?? {}) as Record<string, unknown>;
  const found = row.status !== "fail";
  const src = data["source"];
  const source = src === "system" || src === "portable" || src === "custom" ? src : "unknown";
  const version = typeof data["version"] === "string" ? data["version"] : found ? row.detail : "";
  const path = typeof data["path"] === "string" ? data["path"] : "";
  return { found, source, version, path };
}

// ---- diagnostics report ---------------------------------------------------------------------------------

// secrets and personal paths never go into the report. the core is the better place to cut them (SPEC), but this text is
// built here from what the interface already holds, so it is cut here too, and the rows that can carry them are left out
export function redact(text: string): string {
  return text
    .replace(/\b(sk|pk|rk|ghp|gho|ghs|xox[abp])[-_][A-Za-z0-9_-]{6,}/g, "[ключ скрыт]")
    .replace(/\bBearer\s+\S+/gi, "Bearer [скрыто]")
    .replace(/\b(api[_-]?key|token|secret|password|passwd|authorization)\b\s*[=:]\s*(?:Bearer\s+)?\S+/gi, "$1=[скрыто]")
    .replace(/\b[A-Za-z0-9_-]{32,}={0,2}/g, "[скрыто]")
    .replace(/[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g, "[e-mail скрыт]")
    .replace(/([A-Za-z]:[\\/]+Users[\\/]+)[^\\/\s"']+/gi, "$1~")
    .replace(/(\/(?:Users|home)\/)[^/\s"']+/g, "$1~");
}

// rows that describe the machine; project folder, write check and the git name are about the person, so they stay out
const REPORT_ROWS = ["platform", "git", "disk", "sandbox", "integrity", "internet", "clock", "cloud"];

export interface ReportInput {
  version: string;
  // "tauri" in the app, "browser" in a plain tab
  shell: string;
  os: string;
  preflight: PreflightReport | null;
  // "guest", "key", "local" or "" when unknown; no names and no keys
  model?: string;
  quotaPct?: number | null;
  lastError?: string;
}

export function buildReport(input: ReportInput): string {
  const lines = [`isocode ${input.version || "—"}`, `shell ${input.shell}`, `os ${redact(input.os) || "—"}`];
  const pf = input.preflight;
  if (pf) {
    const rows = pf.checks.filter((c) => REPORT_ROWS.includes(c.id));
    const bad = pf.checks.filter((c) => c.status === "fail" || c.status === "warn").length;
    lines.push(`preflight ${pf.checks.length - bad}/${pf.checks.length} ok`);
    for (const c of rows) lines.push(`${c.status === "fail" ? "FAIL" : c.status === "warn" ? "warn" : "ok  "} ${c.id}: ${redact(c.detail)}`);
  } else lines.push("preflight не выполнялся");
  if (input.model) lines.push(`model ${input.model}${typeof input.quotaPct === "number" ? `, quota ${input.quotaPct}%` : ""}`);
  lines.push(`last error ${input.lastError ? redact(input.lastError) : "-"}`);
  return lines.join("\n");
}

// "Windows 11 x64" style line from the user agent; good enough to say which system, never a full fingerprint
export function osLine(ua: string, platform = ""): string {
  const s = `${platform} ${ua}`;
  const arch = /arm64|aarch64/i.test(s) ? "arm64" : /x86_64|win64|x64|amd64|intel/i.test(s) ? "x64" : "";
  if (/windows/i.test(s)) return `Windows${/Windows NT 10/i.test(s) ? " 10/11" : ""} ${arch}`.trim();
  if (/mac/i.test(s)) return `macOS ${arch}`.trim();
  if (/linux|x11/i.test(s)) return `Linux ${arch}`.trim();
  return "неизвестно";
}

// ---- fixtures for the browser preview ---------------------------------------------------------------------

// a preflight report with the machine in the shape the state talks about; real values come from the core inside the app
export function stubReport(state: StubState): PreflightReport {
  const ok = (id: string, title: string, detail: string, data?: Record<string, unknown>) => ({ id, title, status: "ok" as const, detail, hint: "", blocking: false, ms: 5, ...(data ? { data } : {}) });
  const gitRow =
    state === "git-missing" || state === "git-dl"
      ? { id: "git", title: "Git", status: "fail" as const, detail: "git не найден в PATH", hint: "Скачайте портативный Git или укажите путь.", blocking: true, ms: 4, data: { installable: true } }
      : state === "git-portable"
        ? ok("git", "Git", "git version 2.47.0.windows.1", { source: "portable", version: "git version 2.47.0.windows.1", path: "C:\\Users\\anna\\AppData\\Local\\IsoCode\\git\\cmd\\git.exe" })
        : ok("git", "Git", "git version 2.45.1.windows.1", { source: "system", version: "git version 2.45.1.windows.1", path: "C:\\Program Files\\Git\\cmd\\git.exe" });
  const checks = [
    ok("platform", "Система", "Windows 11 x64, ядро в составе приложения"),
    gitRow,
    ok("disk", "Место на диске", "свободно 48 ГБ"),
    ok("sandbox", "Изоляция команд", "Docker 27.1.1", { active: "docker" }),
    ok("internet", "Интернет", "есть связь (84 мс)"),
    ok("clock", "Дата и время", "расхождение 1 с"),
    ok("cloud", "Сервис IsoCode", "доступен (120 мс)"),
  ];
  const blocking = checks.filter((c) => c.status === "fail" && c.blocking).map((c) => c.id);
  return { ok: blocking.length === 0, blocking, failures: blocking.length, warnings: 0, checks };
}
