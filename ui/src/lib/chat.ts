// view models for the chat stream. the stream is a list of turns, an agent turn holds typed blocks

export type LineKind = "out" | "dim" | "ok" | "err" | "warn" | "info";
export interface TermLine {
  kind: LineKind;
  text: string;
}

export interface TextBlock {
  id: string;
  kind: "text";
  text: string;
  streaming: boolean;
}

export interface ThinkingBlock {
  id: string;
  kind: "thinking";
  lines: string[];
  active: boolean;
  seconds: number;
}

export type StepState = "pending" | "active" | "done";
export interface PlanBlock {
  id: string;
  kind: "plan";
  steps: { text: string; state: StepState }[];
}

export interface TerminalBlock {
  id: string;
  kind: "terminal";
  command: string;
  lines: TermLine[];
  status: "running" | "ok" | "error";
  seconds: number;
  exitCode: number | null;
  cwd: string;
}

export type DiffLineKind = "add" | "del" | "ctx";
export interface DiffFile {
  path: string;
  add: number;
  del: number;
  lines: { kind: DiffLineKind; text: string }[];
}
export interface DiffBlock {
  id: string;
  kind: "diff";
  branch: string;
  files: DiffFile[];
}

export interface ChoiceBlock {
  id: string;
  kind: "choice";
  question: string;
  step: number;
  total: number;
  options: { id: string; label: string; hint: string }[];
  picked: string | null;
}

export interface VerdictBlock {
  id: string;
  kind: "verdict";
  verdict: "pending" | "approved";
  checks: { label: string; detail: string; state: "pending" | "running" | "ok" }[];
  merge: "idle" | "merging" | "merged";
}

export type Block = TextBlock | ThinkingBlock | PlanBlock | TerminalBlock | DiffBlock | ChoiceBlock | VerdictBlock;

export interface UserTurn {
  id: string;
  role: "user";
  text: string;
}

export interface TurnMeta {
  seconds: number;
  tokensIn: number;
  tokensOut: number;
  model: string;
}

export interface AgentTurn {
  id: string;
  role: "agent";
  live: boolean;
  blocks: Block[];
  meta?: TurnMeta;
}

export type Turn = UserTurn | AgentTurn;

export type Inspectable = TerminalBlock | DiffBlock;

export const phases = [
  { id: "clarify", label: "уточнение" },
  { id: "sandbox", label: "песочница" },
  { id: "review", label: "рецензия" },
  { id: "merge", label: "слияние" },
] as const;

// splits `inline code` out of plain text so views can style it
export function segments(text: string): { code: boolean; text: string }[] {
  return text
    .split(/(`[^`]+`)/)
    .filter(Boolean)
    .map((part) => (part.startsWith("`") ? { code: true, text: part.slice(1, -1) } : { code: false, text: part }));
}
