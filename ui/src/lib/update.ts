// auto-update of the desktop app: pure helpers, a small framework-free controller and the ports it talks through.
// the real port wraps tauri-plugin-updater (endpoint and signature check live in tauri.conf.json), the stub port
// feeds the browser dev tab (#/?update=available|none|error|progress|portable|checkfail).
// a portable copy (portable.flag next to the exe) never updates itself: the controller stays fully off.
// npm run test:events covers this file without a DOM, so no relative runtime imports here.

export const FIRST_CHECK_MS = 5_000;
export const CHECK_EVERY_MS = 6 * 60 * 60 * 1000;

// ---- the "check automatically" flag (settings, «Обновления»). on by default; off stops the background checks only,
// the button and the install still work. read at every tick, so the switch takes effect without a restart
export const AUTO_CHECK_KEY = "isocode.update.auto";

export type FlagStore = { getItem(key: string): string | null };

export function autoCheckEnabled(store: FlagStore | null | undefined): boolean {
  try {
    return !store || store.getItem(AUTO_CHECK_KEY) !== "0";
  } catch {
    return true;
  }
}

export function browserFlagStore(): FlagStore | null {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

export type UpdateInfo = { version: string; notes: string };

// what the updater plugin reports while a file downloads
export type DownloadEvent =
  | { event: "Started"; data: { contentLength?: number } }
  | { event: "Progress"; data: { chunkLength: number } }
  | { event: "Finished" };

// a found update: the plugin object hidden behind the one call the controller needs
export type FoundUpdate = UpdateInfo & { install: (onEvent: (e: DownloadEvent) => void) => Promise<void> };

export interface UpdaterPort {
  isPortable(): Promise<boolean>;
  currentVersion(): Promise<string>;
  check(): Promise<FoundUpdate | null>;
  relaunch(): Promise<void>;
}

export type Phase = "idle" | "checking" | "available" | "downloading" | "installing" | "error";
// the outcome of a check the person asked for with the button
export type Verdict = "" | "current" | "available" | "failed";

export type UpdaterState = {
  portable: boolean | null; // null until the answer is known
  version: string;
  phase: Phase;
  update: UpdateInfo | null;
  downloaded: number;
  total: number | null;
  error: string;
  later: boolean; // the person pressed «Позже» for this very version
  verdict: Verdict;
};

export const initialState = (): UpdaterState => ({
  portable: null, version: "", phase: "idle", update: null, downloaded: 0, total: null, error: "", later: false, verdict: "",
});

// the banner shows for a found update or a failed install unless it was dismissed, and always while a download runs
export function bannerVisible(s: UpdaterState): boolean {
  if (s.portable !== false || !s.update) return false;
  if (s.phase === "downloading" || s.phase === "installing") return true;
  return (s.phase === "available" || s.phase === "error") && !s.later;
}

// «Позже» lives until the next launch only, so it is a plain in-memory set per controller
export function createReminders() {
  const postponed = new Set<string>();
  return {
    postpone: (version: string) => void postponed.add(version),
    isPostponed: (version: string) => postponed.has(version),
  };
}

export function formatBytes(n: number): string {
  if (!Number.isFinite(n) || n < 0) return "0 Б";
  if (n < 1024) return `${Math.round(n)} Б`;
  const units = ["КБ", "МБ", "ГБ"];
  let value = n / 1024;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i += 1;
  }
  const text = value >= 100 ? String(Math.round(value)) : value.toFixed(1).replace(/\.0$/, "").replace(".", ",");
  return `${text} ${units[i]}`;
}

// null while the total size is unknown (the bar then stays indeterminate)
export function progressPercent(downloaded: number, total: number | null): number | null {
  if (!total || total <= 0) return null;
  return Math.max(0, Math.min(100, Math.floor((downloaded / total) * 100)));
}

export function progressText(downloaded: number, total: number | null): string {
  const pct = progressPercent(downloaded, total);
  if (pct === null || total === null) return `Загружено ${formatBytes(downloaded)}`;
  return `${formatBytes(downloaded)} из ${formatBytes(total)} · ${pct}%`;
}

// release notes are one or two lines in the banner: strip markdown noise, cut at a word
export function shortNotes(notes: string | undefined | null, max = 200): string {
  const flat = (notes ?? "")
    .split(/\r?\n/)
    .map((l) => l.replace(/^\s*(#{1,6}|[-*+]|\d+\.)\s+/, "").replace(/[*_`]/g, "").trim())
    .filter(Boolean)
    .join(" · ");
  if (flat.length <= max) return flat;
  const cut = flat.slice(0, max);
  const at = cut.lastIndexOf(" ");
  return `${(at > max * 0.6 ? cut.slice(0, at) : cut).replace(/[\s·,;:.-]+$/, "")}…`;
}

// failure text for the person, the raw error stays out of it
export function errorText(e: unknown): string {
  const raw = e instanceof Error ? e.message : String(e ?? "");
  if (/signature|minisign|подпис|verif/i.test(raw))
    return "Не удалось проверить подпись обновления. Установка отменена, приложение осталось прежним.";
  return "Не удалось загрузить обновление. Проверьте соединение и повторите, приложение работает как раньше.";
}

// folds one plugin download event into the progress counters
export function applyDownload(s: UpdaterState, e: DownloadEvent): UpdaterState {
  if (e.event === "Started") return { ...s, phase: "downloading", downloaded: 0, total: e.data.contentLength ?? null };
  if (e.event === "Progress") return { ...s, downloaded: s.downloaded + e.data.chunkLength };
  return { ...s, phase: "installing", downloaded: s.total ?? s.downloaded };
}

export type PreviewMode = "available" | "none" | "error" | "progress" | "portable" | "checkfail";
const PREVIEW_MODES: PreviewMode[] = ["available", "none", "error", "progress", "portable", "checkfail"];

// #/?update=error in the address of a plain browser tab picks a stub scenario
export function previewMode(hash: string): PreviewMode | null {
  const value = new URLSearchParams(hash.split("?")[1] ?? "").get("update");
  return PREVIEW_MODES.find((m) => m === value) ?? null;
}

export function createUpdater(port: UpdaterPort, onChange: (s: UpdaterState) => void, auto: () => boolean = () => autoCheckEnabled(browserFlagStore())) {
  let state = initialState();
  let found: FoundUpdate | null = null;
  let busy = false;
  let first: ReturnType<typeof setTimeout> | undefined;
  let every: ReturnType<typeof setInterval> | undefined;
  let stopped = false;
  const reminders = createReminders();

  const set = (patch: Partial<UpdaterState> | UpdaterState) => {
    if (stopped) return;
    state = { ...state, ...patch };
    onChange(state);
  };

  // the first answer: portable or not, and the current version
  async function init() {
    // a failing answer counts as portable: never risk replacing a copy we cannot recognise
    const portable = await port.isPortable().catch(() => true);
    if (portable) return set({ portable: true });
    const version = await port.currentVersion().catch(() => "");
    set({ portable: false, version });
  }

  // manual: the person pressed the button, so the result is spoken and a postponed update comes back
  async function checkNow(manual = false) {
    if (state.portable !== false || busy) return;
    if (state.phase === "downloading" || state.phase === "installing") return;
    busy = true;
    // a failed install keeps its banner and its retry button, background ticks leave it alone
    if (!manual && state.phase === "error") return;
    if (manual) set({ phase: "checking", verdict: "" });
    try {
      const next = await port.check();
      if (!next) {
        found = null;
        set({ phase: "idle", update: null, later: false, verdict: manual ? "current" : state.verdict });
      } else {
        found = next;
        const info = { version: next.version, notes: next.notes };
        const later = manual ? false : reminders.isPostponed(next.version);
        set({ phase: "available", update: info, later, error: "", verdict: manual ? "available" : state.verdict });
      }
    } catch {
      // offline or a broken answer: stay quiet unless the person asked
      if (manual) set({ phase: state.update ? "available" : "idle", verdict: "failed" });
    } finally {
      busy = false;
    }
  }

  function later() {
    if (!state.update) return;
    reminders.postpone(state.update.version);
    set({ later: true });
  }

  async function install() {
    if (state.portable !== false || !state.update) return;
    if (state.phase === "downloading" || state.phase === "installing") return;
    const retry = state.phase === "error";
    set({ phase: "downloading", downloaded: 0, total: null, error: "", later: false });
    try {
      // a failed attempt may have used the plugin object up, ask the server again
      if (retry || !found) found = await port.check();
      if (!found) return set({ phase: "idle", update: null, verdict: "current" });
      await found.install((e) => set(applyDownload(state, e)));
      // on windows the passive installer closes the app by itself, relaunch is for the other systems
      await port.relaunch().catch(() => {});
    } catch (e) {
      set({ phase: "error", error: errorText(e) });
    }
  }

  function start(firstDelay = FIRST_CHECK_MS) {
    void init().then(() => {
      if (state.portable !== false) return;
      first = setTimeout(() => auto() && void checkNow(), firstDelay);
      every = setInterval(() => auto() && void checkNow(), CHECK_EVERY_MS);
    });
  }

  function stop() {
    stopped = true;
    clearTimeout(first);
    clearInterval(every);
  }

  return { start, stop, init, checkNow, install, later, get state() { return state; } };
}

// ---- ports -----------------------------------------------------------------------------------------------

// the real thing: plugins are loaded on demand so a browser tab never touches them
export function tauriPort(): UpdaterPort {
  return {
    isPortable: async () => (await import("@tauri-apps/api/core")).invoke<boolean>("is_portable"),
    currentVersion: async () => (await import("@tauri-apps/api/app")).getVersion(),
    check: async () => {
      const update = await (await import("@tauri-apps/plugin-updater")).check();
      if (!update) return null;
      return {
        version: update.version,
        notes: update.body ?? "",
        install: (onEvent) => update.downloadAndInstall((e) => onEvent(e as DownloadEvent)),
      };
    },
    relaunch: async () => (await import("@tauri-apps/plugin-process")).relaunch(),
  };
}

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

// browser stubs; «progress» stops at 42 % so the bar can be looked at, «error» fails the download itself
export function stubPort(mode: PreviewMode): UpdaterPort {
  const total = 38_400_000;
  const offer: FoundUpdate = {
    version: "0.2.0",
    notes: "## Что нового\n- Автообновление приложения\n- Быстрее открывается рабочее место\n- Исправлена ошибка с историей задач",
    install: async (onEvent) => {
      onEvent({ event: "Started", data: { contentLength: total } });
      if (mode === "progress") {
        for (let done = 0; done < total * 0.42; done += total / 40) {
          await wait(120);
          onEvent({ event: "Progress", data: { chunkLength: total / 40 } });
        }
        return new Promise<void>(() => {});
      }
      await wait(500);
      if (mode === "error") throw new Error("signature verification failed");
      for (let i = 0; i < 20; i += 1) {
        await wait(120);
        onEvent({ event: "Progress", data: { chunkLength: total / 20 } });
      }
      onEvent({ event: "Finished" });
    },
  };
  return {
    isPortable: async () => mode === "portable",
    currentVersion: async () => "0.1.0",
    check: async () => {
      await wait(300);
      if (mode === "checkfail") throw new Error("network down");
      return mode === "none" ? null : offer;
    },
    relaunch: async () => {},
  };
}
