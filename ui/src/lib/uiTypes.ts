// the contract between the new presentational components (components/**, written by the designer) and the data layer
// (lib/**, written by the integrator). a component takes data through props and reports every action through a callback
// prop named on<Thing>. it never fetches, never touches storage, Tauri or stores. all text a person reads is Russian.

// ---------------------------------------------------------------- chat blocks

// SGR escapes (colors, bold, dim, reset) can appear in `lines`; a component renders them, it never trusts them as html
export type SnippetKind = "terminal" | "file:new" | "file:excerpt" | "diff" | "output";

export interface SnippetData {
  id: string;
  kind: SnippetKind;
  // what the agent called it, for example "Упавший тест"
  title: string;
  // an output ref (out#12) or a file path (src/app.py)
  source: string;
  // line numbers in the source, same length as `lines`, not always consecutive (grep)
  numbers: number[];
  lines: string[];
  // the core cut the excerpt at its limit (400 lines)
  truncated: boolean;
  // the file changed on disk after the excerpt was shown
  stale?: boolean;
}

export type ToolStatus = "running" | "ok" | "error";

export interface ToolCallData {
  id: string;
  tool: string; // read_file, edit_file, grep, git_diff ...
  // already shortened and redacted by the core, 200 characters at most
  args: string;
  status: ToolStatus;
  seconds: number;
  // up to 8 short lines of the result, may be empty
  result: string[];
  error?: string;
}

export type TodoStatus = "pending" | "in_progress" | "completed";
export interface TodoData {
  id: string;
  items: { content: string; status: TodoStatus }[];
}

export interface AskOption {
  value: string;
  label: string;
  description?: string;
}
export interface AskQuestion {
  id: string;
  prompt: string;
  // empty means a free text answer
  options: AskOption[];
  // a free text answer next to the options
  allow_other?: boolean;
}
export interface AskData {
  id: string;
  questions: AskQuestion[];
  // set after the person answered or skipped: the form folds into a read-only summary
  answered?: { answers: Record<string, string> } | { skipped: true };
}

export type MemoryScope = "global" | "project";
// user_said: the person's own words (a real quote or typed by hand). inferred: the agent concluded it, never the person's words
export type MemorySource = "user_said" | "inferred";

export interface MemoryEntry {
  id: string; // g1, p3
  scope: MemoryScope;
  text: string;
  source: MemorySource;
  quote: string; // exact words, only for user_said
  chat: string; // chat:1a2b3c4d the quote came from, empty when typed by hand or inferred
  message_id: number; // index of the message in that chat, -1 when none
  created_at: number; // unix seconds
  enabled: boolean;
}

export interface MemoryChipData {
  id: string;
  // used: entries that rode in the system prompt of this turn. saved: the agent just wrote one
  kind: "used" | "saved";
  entries: Pick<MemoryEntry, "id" | "scope" | "source" | "text" | "quote">[];
}

// a file the agent gave to the person (event file_shared): an image gets a data url, a text file its first lines
export type FilePreview = { kind: "image"; url: string } | { kind: "text"; lines: string[]; truncated: boolean };
export interface FileCardData {
  id: string;
  path: string; // relative to the project root
  name: string;
  bytes: number;
  mime: string;
  sha256: string; // short
  note: string;
  preview: FilePreview | null;
}

export interface SkillChipData {
  id: string;
  name: string;
}

export interface CheckpointChipData {
  id: string;
  checkpoint: string; // cp3
  files: number;
  state: "saved" | "restored";
}

export interface CompactionNoticeData {
  id: string;
  auto: boolean;
  state: "done" | "failed";
  before: number; // tokens
  after: number;
  model: string; // provider/model
  error?: string;
}

export interface JobData {
  id: string;
  job: string; // job1
  cmd: string;
  state: "running" | "exit" | "killed";
  code?: number;
  seconds: number;
  // the tail of the output, newest last, up to 200 lines, SGR escapes possible
  lines: string[];
}

// ---------------------------------------------------------------- composer

export interface SlashItem {
  // skill: /skill:name. command: /name. builtin: /context, /compact, /compact-model, /skills
  kind: "skill" | "command" | "builtin";
  name: string; // without the slash
  description: string;
  // for skills: what loading costs in tokens
  tokens?: number;
  disabled?: boolean;
}

export interface MentionItem {
  path: string; // relative to the project, folders end with /
  kind: "file" | "dir";
  bytes?: number;
}

export type RunMode = "strict" | "direct";

// ---------------------------------------------------------------- context

export interface ContextSegment {
  name: string; // "system prompt", "tools", "mcp tools", "skills", "memory", "messages"
  tokens: number;
  detail: string; // "24 tools", "6 entries", "summary ~629"
}

export interface UsageRow {
  input: number;
  output: number;
  weighted?: number;
  calls: number;
}

export interface ContextReportData {
  window: number;
  used_estimate: number;
  // what the provider counted for the last request, 0 before the first answer
  measured_last_request: number;
  free: number;
  reserve: number;
  compact_at: number;
  deferred_mcp_tokens: number;
  segments: ContextSegment[];
  usage: { chat?: UsageRow; compaction?: UsageRow };
  cost_multiplier?: number;
}

// ---------------------------------------------------------------- settings: skills, mcp, chats, context

export type SkillStatus = "on" | "off" | "invalid" | "shadowed";
export interface SkillRow {
  name: string;
  status: SkillStatus;
  source: "user" | "project" | "plugin";
  // false: only the person starts it with /skill:name
  auto: boolean;
  description: string;
  path: string;
  error: string;
  listing_tokens: number; // paid in every request while the skill is on
  body_tokens: number; // paid once when it is loaded
}

// ---------------------------------------------------------------- settings: plugins (docs/PLUGINS.md)

export interface MarketplaceRow {
  name: string;
  source: string; // owner/repo, a git url or a folder
  kind: "github" | "git" | "directory";
  path: string;
  updated: string; // ISO time of the last fetch
  commit: string;
  plugins: number;
  error: string;
  description: string;
}
export type MarketplaceUpdateStatus = "updated" | "unchanged" | "local" | "error";
export interface MarketplaceUpdateRow {
  name: string;
  status: MarketplaceUpdateStatus;
  error: string;
  commit: string;
}
// one shape for installed rows, marketplace entries and the answer of "plugin show"; what a source does not tell stays empty
export interface PluginRow {
  plugin: string; // name@marketplace
  name: string;
  marketplace: string;
  version: string;
  description: string;
  author: string;
  installed: boolean;
  enabled: boolean;
  missing: boolean; // installed, but the copy in the cache is gone
  supported: boolean; // false: the marketplace entry cannot be installed here
  reason: string;
  source: string; // path, github, git, git-subdir or something we do not install
  skills: string[];
  commands: string[];
  mcp_servers: string[];
  mcp_commands: Record<string, string>; // only "plugin show" fills it: server -> command line
  hooks: boolean; // the plugin has hooks, which are not used yet
  agents: number; // agents in the plugin, not used yet
  warnings: string[];
}
export type ImportStatus = "added" | "exists" | "would_add" | "installed" | "would_install" | "skipped" | "error";
export interface ImportRow {
  kind: "marketplace" | "plugin";
  name: string;
  source: string;
  status: ImportStatus;
  reason: string;
}
export interface PluginImport {
  dry_run: boolean;
  rows: ImportRow[];
}

export type McpState = "off" | "idle" | "ok" | "down";
export interface McpServerRow {
  name: string;
  enabled: boolean;
  state: McpState;
  tools: number | null; // null until the server was started once
  // what the schemas of this server would cost if they were all in the context (they are not, tool_search loads them on demand)
  schema_tokens: number | null;
  error: string; // exit code and the tail of stderr
  command: string; // "npx -y rea-agents@6.5.0 mcp", for an http server its url
  transport: "stdio" | "http";
  url: string; // http only, without the query string
  source: string; // "user", "project" or "plugin" (switched by its plugin), only a "user" server is edited here
}
export interface McpServerSpecInput {
  name: string;
  command: string;
  args: string[];
  env: { key: string; value: string }[]; // value may be ${VAR}
  timeout: number; // seconds
  transport: "stdio" | "http";
  url: string; // http only
  headers: { key: string; value: string }[]; // a secret value must be Bearer ${VAR}
}

export interface McpCatalogRow {
  id: string;
  title: string;
  description: string;
  transport: "stdio" | "http";
  requires: string[]; // programs that must be on PATH, "npx"
  available: boolean;
  missing: string[]; // the part of requires that was not found
  secrets: { var: string; hint: string; set: boolean }[];
  homepage: string;
  note: string;
  added: boolean;
  added_as: string;
}

export type McpImportOutcome = { ok: true; result: McpImportResult } | { ok: false; error: string };

// the answer of `mcp import claude|codex [--dry-run]`: what was (or would be) copied, what was left and which secrets became ${VAR}
export interface McpImportResult {
  source: "claude" | "codex";
  dry_run: boolean;
  imported: string[];
  replaced: string[];
  skipped: { name: string; reason: string }[];
  secrets: { server: string; field: string; var: string }[];
  warnings: string[];
}

export interface ChatSummary {
  id: string; // chat:1a2b3c4d
  started: string; // "2026-10-31 11:33:02" UTC
  last: string;
  messages: number;
  title: string; // the first thing the person typed, 80 characters
}
export interface ChatHit {
  chat: string;
  when: string;
  role: string; // user, assistant, tool
  tool: string;
  snippet: string; // matched words are wrapped in [ ]
  line: number; // where the message starts in the readable transcript
}

export interface ContextSettings {
  window: number; // 0 = unknown, the default guess is used
  autoCompact: boolean;
  compactModel: string; // provider/model, empty = same as the chat
  saveChats: boolean;
  maxAgents: number; // sub-agents running at once, 1..16
  codeMode: boolean; // the model works through python scripts (run_script)
}

// ---------------------------------------------------------------- tasks list

export type TaskSortKey = "status" | "period";
export interface TaskSort {
  key: TaskSortKey;
  dir: "asc" | "desc";
}

// ---------------------------------------------------------------- admin

export type UserRole = "user" | "admin";
export interface AdminUser {
  id: string;
  login: string;
  role: UserRole;
  disabled: boolean;
  must_change: boolean;
  created_at: number; // unix seconds
}

export type TicketKind = "bug" | "password_reset" | "question";
export type TicketStatus = "open" | "in_progress" | "closed";
export interface TicketRow {
  id: number;
  kind: TicketKind;
  status: TicketStatus;
  login: string; // empty for an anonymous password reset
  title: string;
  contact: string;
  created_at: number;
  updated_at: number;
}
export interface TicketComment {
  id: number;
  author: string; // user id or "anonymous"
  is_admin: boolean;
  body: string;
  created_at: number;
}
export interface TicketDetail extends TicketRow {
  body: string;
  meta: Record<string, unknown>; // { version, platform }
  closed_by: string;
  comments: TicketComment[];
}
export type TicketCounts = Record<TicketStatus, number>;
export type TicketSortKey = "newest" | "oldest" | "updated";

// the cause of a failed request, shown as a calm inline notice, never as a crash
export interface Failure {
  message: string;
  // unauthorized, forbidden, not_found, conflict, rate_limited, unreachable ...
  reason?: string;
}
