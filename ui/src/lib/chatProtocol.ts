// the shape of the chat process as the rest of the ui sees it, and the command line that starts it. no runtime imports, so node tests load it

import type { StreamEvent } from "./events";
import type { RunMode } from "./uiTypes";

export interface ChatCore {
  send(text: string, effort?: string): void;
  // answers null: the person skipped the questions
  answer(id: string, answers: Record<string, string> | null): void;
  compact(focus?: string): void;
  // model null: use the chat model this time and save nothing
  compactChoice(provider: string | null, model: string | null): void;
  context(): void;
  slash(): void;
  files(query: string): void;
  stop(): void;
  setMode(mode: RunMode): void;
  // ends the process, resolves when it is gone
  close(): Promise<void>;
  // resolves when the process ended, for any reason
  finished: Promise<void>;
}

export interface ChatCoreOptions {
  root: string;
  mode: RunMode;
  provider?: string;
  model?: string;
  multiplier?: number | null;
  effort?: string;
  // the settings that are flags of the process: window, automatic compaction, saving chats
  flags?: ChatFlags;
  onEvent(event: StreamEvent): void;
  // the core could not start or died: the text is for the person
  onFailure(message: string): void;
}

// "--name=value": a value that starts with a dash is still a value
const eq = (name: string, value: string) => `${name}=${value}`;

export interface ChatFlags {
  // tokens the model reads at once, 0 means unknown and the core guesses
  window: number;
  autoCompact: boolean;
  // save the chat in the project database (needed for chat_search)
  history: boolean;
}
export const DEFAULT_FLAGS: ChatFlags = { window: 0, autoCompact: true, history: true };

export function flagArgs(flags: ChatFlags): string[] {
  return [
    ...(flags.window > 0 ? [eq("--context-window", String(Math.round(flags.window)))] : []),
    ...(flags.autoCompact ? [] : [eq("--auto-compact", "off")]),
    ...(flags.history ? [] : [eq("--history", "off")]),
  ];
}

export function chatArgs(options: Pick<ChatCoreOptions, "root" | "mode" | "provider" | "model" | "multiplier" | "effort" | "flags">): string[] {
  const args = ["chat", "--events", "--root", options.root, eq("--mode", options.mode)];
  if (options.provider) args.push(eq("--provider", options.provider));
  if (options.model) args.push(eq("--model", options.model));
  if (typeof options.multiplier === "number" && Number.isFinite(options.multiplier) && options.multiplier > 0 && options.multiplier !== 1) {
    args.push(eq("--multiplier", String(options.multiplier)));
  }
  if (options.effort) args.push(eq("--reasoning-effort", options.effort));
  return [...args, ...flagArgs(options.flags ?? DEFAULT_FLAGS)];
}
