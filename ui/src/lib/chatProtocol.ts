// the shape of the chat process as the rest of the ui sees it, and the command line that starts it. no runtime imports, so node tests load it

import type { StreamEvent } from "./events";
import type { RunMode } from "./uiTypes";

export interface ChatCore {
  send(text: string): void;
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
  onEvent(event: StreamEvent): void;
  // the core could not start or died: the text is for the person
  onFailure(message: string): void;
}

// "--name=value": a value that starts with a dash is still a value
const eq = (name: string, value: string) => `${name}=${value}`;

export function chatArgs(options: Pick<ChatCoreOptions, "root" | "mode" | "provider" | "model">): string[] {
  const args = ["chat", "--events", "--root", options.root, eq("--mode", options.mode)];
  if (options.provider) args.push(eq("--provider", options.provider));
  if (options.model) args.push(eq("--model", options.model));
  return args;
}
