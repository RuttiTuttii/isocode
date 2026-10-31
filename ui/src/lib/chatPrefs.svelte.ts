// the chat preferences the settings screen edits and the workspace reads: window, auto compaction, saving chats, run mode.
// kept in the browser storage (chatSettings.ts); the model for summaries lives in the core (compact-model)

import { compactModelClear, compactModelGet, compactModelSet } from "./chatApi";
import { DEFAULT_SETTINGS, loadSettings, saveSettings, type ChatSettings } from "./chatSettings";

function storage() {
  try {
    return typeof localStorage === "undefined" ? null : localStorage;
  } catch {
    return null;
  }
}

class ChatPrefs {
  value = $state<ChatSettings>({ ...DEFAULT_SETTINGS, ...loadSettings(storage()) });
  // provider/model, empty = the model of the chat
  compactModel = $state("");

  set(next: Partial<ChatSettings>): void {
    this.value = { ...this.value, ...next };
    saveSettings(storage(), this.value);
  }

  async loadCompactModel(): Promise<void> {
    const r = await compactModelGet();
    if (r.ok) this.compactModel = r.model ? `${r.model.provider}/${r.model.model}` : "";
  }

  // returns the text of a refusal, null when saved
  async setCompactModel(full: string): Promise<string | null> {
    const at = full.indexOf("/");
    const r = full && at > 0 ? await compactModelSet(full.slice(0, at), full.slice(at + 1)) : await compactModelClear();
    if (!r.ok) return r.error;
    this.compactModel = full;
    return null;
  }
}

export const chatPrefs = new ChatPrefs();
