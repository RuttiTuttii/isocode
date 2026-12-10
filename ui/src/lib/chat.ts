import type { SentAttachment } from "./attachments";
import type { MarkState } from "./marks";
import type {
  AskData, CheckpointChipData, CompactionNoticeData, FileCardData, JobData, MemoryChipData, SkillChipData, SnippetData, TodoData, ToolCallData,
} from "./uiTypes";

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

export interface McpBlock {
  id: string;
  kind: "mcp";
  server: string;
  tool: string;
  args: string;
  status: "calling" | "ok" | "error" | "fallback";
  seconds: number;
  result: string[];
  // set when the circuit breaker is open and a built-in fallback answered instead
  fallback?: string;
}

export interface RepairBlock {
  id: string;
  kind: "repair";
  reason: string;
  // machine kind from the core (invalid_json, policy, verify, provider, undeclared_changes), titles differ per kind
  cause?: string;
  detail: string;
  attempt: number;
  max: number;
  status: "fixing" | "fixed" | "failed";
}

export type AgentRole = "worker" | "reviewer" | "clarifier";

export interface DelegationBlock {
  id: string;
  kind: "delegation";
  agent: AgentRole;
  title: string;
  brief: string;
  state: MarkState;
  status: "running" | "done" | "stopped";
  startedAt: number;
  seconds: number;
  notes: string[];
  blocks: Block[];
}

export interface TaskBlock {
  id: string;
  kind: "task";
  taskId: string;
  title: string;
  branch: string;
  phase: number;
}

// blocks of the free chat (harness chat --events), the data shapes are the contract in uiTypes.ts
// a sub-agent started by agent_run: its own text and tool calls nest inside (docs/AGENTS.md)
export interface AgentBlock {
  id: string;
  kind: "agent";
  agentId: string;
  description: string;
  agentKind: "explore" | "general";
  model: string;
  status: "running" | "done" | "error";
  startedAt: number;
  seconds: number;
  toolCalls: number;
  tokens: number;
  summary: string;
  error: string;
  blocks: Block[];
}
// a python script of code mode (run_script): its own tool calls nest inside, the result is what it printed (docs/CODE_MODE.md)
export interface ScriptBlock {
  id: string;
  kind: "script";
  scriptId: string;
  code: string;
  status: "running" | "done" | "error";
  startedAt: number;
  seconds: number;
  toolCalls: number;
  // what the script printed and returned, the first lines the core sends with the finished call
  result: string[];
  summary: string;
  error: string;
  blocks: Block[];
}
export type ToolCallBlock = ToolCallData & { kind: "toolcall" };
// snippet and memory data carry their own `kind` (what the snippet is, used or saved), so these two wrap it instead of merging
export interface SnippetBlock {
  id: string;
  kind: "snippet";
  data: SnippetData;
}
export type TodoBlock = TodoData & { kind: "todo" };
export type AskBlock = AskData & { kind: "ask" };
export interface MemoryChipBlock {
  id: string;
  kind: "memory";
  data: MemoryChipData;
}
export interface FileBlock {
  id: string;
  kind: "file";
  data: FileCardData;
}
export type SkillChipBlock = SkillChipData & { kind: "skill" };
export type CheckpointBlock = CheckpointChipData & { kind: "checkpoint" };
export type CompactionBlock = CompactionNoticeData & { kind: "compaction" };
export type JobBlock = JobData & { kind: "job" };
export interface NoticeBlock {
  id: string;
  kind: "notice";
  level: "info" | "warn" | "error";
  text: string;
}

export type Block =
  | AgentBlock
  | ScriptBlock
  | ToolCallBlock
  | SnippetBlock
  | FileBlock
  | TodoBlock
  | AskBlock
  | MemoryChipBlock
  | SkillChipBlock
  | CheckpointBlock
  | CompactionBlock
  | JobBlock
  | NoticeBlock
  | TextBlock
  | ThinkingBlock
  | PlanBlock
  | TerminalBlock
  | DiffBlock
  | ChoiceBlock
  | VerdictBlock
  | McpBlock
  | RepairBlock
  | DelegationBlock
  | TaskBlock;

export interface UserTurn {
  id: string;
  role: "user";
  text: string;
  attachments?: SentAttachment[];
  // sent while the core still worked on a turn: shown as waiting until its turn starts
  queued?: boolean;
  // paths the message named with @, shown as chips under it
  files?: string[];
}

export interface TurnMeta {
  seconds: number;
  tokensIn: number;
  tokensOut: number;
  tokensWeighted?: number;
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

export type Inspectable = TerminalBlock | DiffBlock | McpBlock;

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
