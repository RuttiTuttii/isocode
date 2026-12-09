// the settings of the free chat that the person sets once: window, automatic compaction, saving chats, the mode. kept in the browser
// storage (the same Storage shape localStorage has, so tests pass a fake); the model for summaries lives in the core (compact-model).

import type { ChatFlags } from "./chatProtocol";
import type { RunMode } from "./uiTypes";

const KEY = "isocode.chat.settings";
// the same default as DEFAULT_MAX_AGENTS in chatProtocol.ts, a value import would break the node tests (no extensions)
const DEFAULT_MAX_AGENTS = 3;

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export interface ChatSettings extends ChatFlags {
  mode: RunMode;
}
export const DEFAULT_SETTINGS: ChatSettings = { window: 0, autoCompact: true, history: true, maxAgents: DEFAULT_MAX_AGENTS, codeMode: false, mode: "strict" };

export function parseSettings(raw: unknown): ChatSettings {
  const o = typeof raw === "object" && raw !== null ? (raw as Record<string, unknown>) : {};
  const window = typeof o["window"] === "number" && Number.isFinite(o["window"]) && o["window"] >= 0 ? Math.round(o["window"]) : DEFAULT_SETTINGS.window;
  return {
    window,
    autoCompact: typeof o["autoCompact"] === "boolean" ? o["autoCompact"] : DEFAULT_SETTINGS.autoCompact,
    history: typeof o["history"] === "boolean" ? o["history"] : DEFAULT_SETTINGS.history,
    maxAgents: typeof o["maxAgents"] === "number" && Number.isFinite(o["maxAgents"]) ? Math.min(16, Math.max(1, Math.round(o["maxAgents"]))) : DEFAULT_SETTINGS.maxAgents,
    codeMode: typeof o["codeMode"] === "boolean" ? o["codeMode"] : DEFAULT_SETTINGS.codeMode,
    mode: o["mode"] === "direct" ? "direct" : "strict",
  };
}

export function loadSettings(storage: StorageLike | null): ChatSettings {
  try {
    const text = storage?.getItem(KEY);
    return text ? parseSettings(JSON.parse(text)) : { ...DEFAULT_SETTINGS };
  } catch {
    // a blocked or damaged storage means the defaults, never a broken screen
    return { ...DEFAULT_SETTINGS };
  }
}

export function saveSettings(storage: StorageLike | null, settings: ChatSettings): void {
  try {
    storage?.setItem(KEY, JSON.stringify(parseSettings(settings)));
  } catch {
    // private window, full storage: the setting then lasts until the window closes
  }
}
