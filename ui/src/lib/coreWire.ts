// what `harness memory|skill|mcp|chats|compact-model|files|admin ... --json` answer with (docs/API_CONTRACT.md), parsed defensively into the
// shapes of uiTypes.ts, and the argument lists that ask for them. no runtime imports: node tests load it, chatApi.ts is the thin glue.

import type {
  AdminUser, ChatHit, ChatSummary, ImportRow, ImportStatus, MarketplaceRow, MarketplaceUpdateRow, McpCatalogRow, McpImportResult, McpServerRow, MemoryEntry, MemoryScope, PluginImport, PluginRow, SkillRow, TicketCounts, TicketDetail, TicketKind, TicketRow, TicketStatus,
} from "./uiTypes";

export type Wire = { ok: boolean; [k: string]: unknown };
export interface Failed {
  ok: false;
  error: string;
  reason: string;
}
export type Result<T> = ({ ok: true } & T) | Failed;

const str = (v: unknown, d = ""): string => (typeof v === "string" ? v : d);
const num = (v: unknown, d = 0): number => (typeof v === "number" && Number.isFinite(v) ? v : d);
const arr = (v: unknown): unknown[] => (Array.isArray(v) ? v : []);
const rec = (v: unknown): Record<string, unknown> => (typeof v === "object" && v !== null && !Array.isArray(v) ? (v as Record<string, unknown>) : {});
const oneOf = <T extends string>(v: unknown, allowed: readonly T[], d: T): T => (allowed.includes(v as T) ? (v as T) : d);

// "--name=value": a value that starts with a dash is still a value
export const eq = (name: string, value: string) => `${name}=${value}`;

export function failed(wire: Wire, fallback = "Ядро не ответило"): Failed {
  return { ok: false, error: str(wire["error"], fallback), reason: str(wire["reason"], str(wire["code"], "core_error")) };
}

function parsed<T>(wire: Wire, build: () => T): Result<T> {
  if (wire.ok !== true) return failed(wire);
  return { ok: true, ...build() };
}

// ---- memory
export const memoryEntry = (raw: unknown): MemoryEntry => {
  const e = rec(raw);
  return {
    id: str(e["id"]), scope: oneOf<MemoryScope>(e["scope"], ["global", "project"], "project"), text: str(e["text"]),
    source: e["source"] === "user_said" ? "user_said" : "inferred", quote: str(e["quote"]), chat: str(e["chat"]),
    message_id: num(e["message_id"], -1), created_at: num(e["created_at"]), enabled: e["enabled"] !== false,
  };
};
export const parseMemoryList = (wire: Wire): Result<{ entries: MemoryEntry[] }> => parsed(wire, () => ({ entries: arr(wire["entries"]).map(memoryEntry) }));
export const parseMemoryEntry = (wire: Wire): Result<{ entry: MemoryEntry | null }> =>
  parsed(wire, () => ({ entry: wire["entry"] ? memoryEntry(wire["entry"]) : null }));

// ---- skills
export const skillRow = (raw: unknown): SkillRow => {
  const s = rec(raw);
  return {
    name: str(s["name"]), status: oneOf(s["status"], ["on", "off", "invalid", "shadowed"] as const, "invalid"), source: oneOf(s["source"], ["user", "project", "plugin"] as const, "user"),
    auto: s["auto"] !== false, description: str(s["description"]), path: str(s["path"]), error: str(s["error"]),
    listing_tokens: num(s["listing_tokens"]), body_tokens: num(s["body_tokens"]),
  };
};
export const parseSkillList = (wire: Wire): Result<{ skills: SkillRow[] }> => parsed(wire, () => ({ skills: arr(wire["skills"]).map(skillRow) }));
export const parseSkillShow = (wire: Wire): Result<{ skill: SkillRow; text: string }> => parsed(wire, () => ({ skill: skillRow(wire["skill"]), text: str(wire["text"]) }));

// ---- mcp
export const mcpRow = (raw: unknown): McpServerRow => {
  const r = rec(raw);
  const tools = r["tools"];
  const tokens = r["schema_tokens"];
  return {
    name: str(r["name"]), enabled: r["enabled"] !== false, state: oneOf(r["state"], ["off", "idle", "ok", "down"] as const, "idle"),
    tools: typeof tools === "number" ? tools : null, schema_tokens: typeof tokens === "number" ? tokens : null, error: str(r["error"]), command: str(r["command"]),
    // the contract says plugin:NAME, the core prints plain "plugin": both are plugin servers
    transport: r["transport"] === "http" ? "http" : "stdio", url: str(r["url"]), source: str(r["source"], "user").startsWith("plugin") ? "plugin" : (str(r["source"], "user") || "user"),
  };
};
export interface McpConfigRow {
  name: string;
  enabled: boolean;
  command: string;
  args: string[];
  env: { key: string; value: string }[];
  timeout: number;
  transport: "stdio" | "http";
  url: string;
  headers: { key: string; value: string }[];
}
const pairs = (v: unknown): { key: string; value: string }[] => arr(v).map((e) => ({ key: str(rec(e)["key"]), value: str(rec(e)["value"]) }));
export const parseMcpConfig = (wire: Wire): Result<{ servers: McpConfigRow[] }> =>
  parsed(wire, () => ({
    servers: arr(wire["servers"]).map((raw) => {
      const r = rec(raw);
      return {
        name: str(r["name"]), enabled: r["enabled"] !== false, command: str(r["command"]), args: arr(r["args"]).map((a) => str(a)),
        env: pairs(r["env"]), timeout: num(r["timeout"], 30), transport: r["transport"] === "http" ? "http" as const : "stdio" as const,
        url: str(r["url"]), headers: pairs(r["headers"]),
      };
    }),
  }));
export const parseMcpCheck = (wire: Wire): Result<{ servers: McpServerRow[] }> => parsed(wire, () => ({ servers: arr(wire["servers"]).map(mcpRow) }));

export const parseMcpCatalog = (wire: Wire): Result<{ catalog: McpCatalogRow[] }> =>
  parsed(wire, () => ({
    catalog: arr(wire["catalog"]).map((raw) => {
      const r = rec(raw);
      return {
        id: str(r["id"]), title: str(r["title"]), description: str(r["description"]), transport: r["transport"] === "http" ? "http" as const : "stdio" as const,
        requires: arr(r["requires"]).map((x) => str(x)), available: r["available"] === true, missing: arr(r["missing"]).map((x) => str(x)),
        secrets: arr(r["secrets"]).map((s) => ({ var: str(rec(s)["var"]), hint: str(rec(s)["hint"]), set: rec(s)["set"] === true })),
        homepage: str(r["homepage"]), note: str(r["note"]), added: r["added"] === true, added_as: str(r["added_as"]),
      };
    }).filter((c) => c.id),
  }));

// no secret value is in the answer: `secrets` carries variable names only
export const parseMcpImport = (wire: Wire): Result<{ result: McpImportResult }> =>
  parsed(wire, () => ({
    result: {
      source: wire["source"] === "codex" ? "codex" as const : "claude" as const, dry_run: wire["dry_run"] === true,
      imported: arr(wire["imported"]).map((x) => str(x)), replaced: arr(wire["replaced"]).map((x) => str(x)),
      skipped: arr(wire["skipped"]).map((s) => ({ name: str(rec(s)["name"]), reason: str(rec(s)["reason"]) })),
      secrets: arr(wire["secrets"]).map((s) => ({ server: str(rec(s)["server"]), field: str(rec(s)["field"]), var: str(rec(s)["var"]) })),
      warnings: arr(wire["warnings"]).map((x) => str(x)),
    },
  }));

// the config says what is written, the check says what runs: one row per server for the settings screen. servers that come from a project or a
// plugin are not in the user's mcp.json, the check is the only place that knows them
export function mergeMcp(config: McpConfigRow[], check: McpServerRow[]): McpServerRow[] {
  const byName = new Map(check.map((r) => [r.name, r]));
  const rows = config.map((c): McpServerRow => {
    const where = c.transport === "http" ? c.url : [c.command, ...c.args].join(" ");
    const probed = byName.get(c.name);
    if (probed) return { ...probed, command: probed.command || where, transport: c.transport, url: probed.url || c.url, source: "user" };
    return { name: c.name, enabled: c.enabled, state: c.enabled ? "idle" : "off", tools: null, schema_tokens: null, error: "", command: where, transport: c.transport, url: c.url, source: "user" };
  });
  const known = new Set(config.map((c) => c.name));
  return [...rows, ...check.filter((r) => !known.has(r.name) && r.source !== "user")];
}

// ---- chats
export const parseChatList = (wire: Wire): Result<{ chats: ChatSummary[] }> =>
  parsed(wire, () => ({
    chats: arr(wire["chats"]).map((raw) => {
      const c = rec(raw);
      return { id: str(c["id"]), started: str(c["started"]), last: str(c["last"]), messages: num(c["messages"]), title: str(c["title"]) };
    }),
  }));
export const parseChatHits = (wire: Wire): Result<{ hits: ChatHit[] }> =>
  parsed(wire, () => ({
    hits: arr(wire["hits"]).map((raw) => {
      const h = rec(raw);
      return { chat: str(h["chat"]), when: str(h["when"]), role: str(h["role"]), tool: str(h["tool"]), snippet: str(h["snippet"]), line: num(h["line"], 1) };
    }),
  }));
export const parseChatShow = (wire: Wire): Result<{ chat: string; total: number; from: number; lines: string[] }> =>
  parsed(wire, () => ({ chat: str(wire["chat"]), total: num(wire["total_lines"]), from: num(wire["from"], 1), lines: arr(wire["lines"]).map((l) => str(l)) }));

// ---- compact model
export const parseCompactModel = (wire: Wire): Result<{ model: { provider: string; model: string } | null }> =>
  parsed(wire, () => {
    const m = rec(wire["compact_model"]);
    return { model: m["model"] ? { provider: str(m["provider"]), model: str(m["model"]) } : null };
  });

// ---- admin
export const adminUser = (raw: unknown): AdminUser => {
  const u = rec(raw);
  return { id: str(u["id"]), login: str(u["login"]), role: u["role"] === "admin" ? "admin" : "user", disabled: u["disabled"] === true, must_change: u["must_change"] === true, created_at: num(u["created_at"]) };
};
export const parseUsers = (wire: Wire): Result<{ users: AdminUser[] }> => parsed(wire, () => ({ users: arr(wire["users"]).map(adminUser) }));
export const parseTempPassword = (wire: Wire): Result<{ password: string }> => parsed(wire, () => ({ password: str(wire["temp_password"]) }));

const STATUSES = ["open", "in_progress", "closed"] as const;
const KINDS = ["bug", "password_reset", "question"] as const;
export const ticketRow = (raw: unknown): TicketRow => {
  const t = rec(raw);
  return {
    id: num(t["id"]), kind: oneOf<TicketKind>(t["kind"], KINDS, "question"), status: oneOf<TicketStatus>(t["status"], STATUSES, "open"), login: str(t["login"]),
    title: str(t["title"]), contact: str(t["contact"]), created_at: num(t["created_at"]), updated_at: num(t["updated_at"]),
  };
};
export const ticketDetail = (raw: unknown): TicketDetail => {
  const t = rec(raw);
  return {
    ...ticketRow(t), body: str(t["body"]), meta: rec(t["meta"]), closed_by: str(t["closed_by"]),
    comments: arr(t["comments"]).map((c) => {
      const k = rec(c);
      return { id: num(k["id"]), author: str(k["author"]), is_admin: k["is_admin"] === true, body: str(k["body"]), created_at: num(k["created_at"]) };
    }),
  };
};
export const parseTickets = (wire: Wire): Result<{ tickets: TicketRow[]; counts: TicketCounts }> =>
  parsed(wire, () => {
    const c = rec(wire["counts"]);
    return { tickets: arr(wire["tickets"]).map(ticketRow), counts: { open: num(c["open"]), in_progress: num(c["in_progress"]), closed: num(c["closed"]) } };
  });
export const parseTicket = (wire: Wire): Result<{ ticket: TicketDetail }> => parsed(wire, () => ({ ticket: ticketDetail(wire["ticket"]) }));

// ---- plugins and marketplaces
export const marketplaceRow = (raw: unknown): MarketplaceRow => {
  const m = rec(raw);
  return {
    name: str(m["name"]), source: str(m["source"]), kind: oneOf(m["kind"], ["github", "git", "directory"] as const, "git"), path: str(m["path"]),
    updated: str(m["updated"]), commit: str(m["commit"]), plugins: num(m["plugins"]), error: str(m["error"]), description: str(m["description"]),
  };
};
export const parseMarketplaces = (wire: Wire): Result<{ marketplaces: MarketplaceRow[] }> => parsed(wire, () => ({ marketplaces: arr(wire["marketplaces"]).map(marketplaceRow) }));
export const parseMarketplaceOne = (wire: Wire): Result<{ marketplace: MarketplaceRow }> => parsed(wire, () => ({ marketplace: marketplaceRow(wire["marketplace"]) }));
export const parseMarketplaceUpdate = (wire: Wire): Result<{ rows: MarketplaceUpdateRow[] }> =>
  parsed(wire, () => ({
    rows: arr(wire["marketplaces"]).map((raw) => {
      const u = rec(raw);
      return { name: str(u["name"]), status: oneOf(u["status"], ["updated", "unchanged", "local", "error"] as const, "error"), error: str(u["error"]), commit: str(u["commit"]) };
    }),
  }));

// a row of "plugin list", a marketplace entry of "plugin list --available" or the answer of "plugin show": one shape
export const pluginRow = (raw: unknown): PluginRow => {
  const p = rec(raw);
  const un = rec(p["unsupported"]);
  const cmds: Record<string, string> = {};
  for (const [k, v] of Object.entries(rec(p["mcp_commands"]))) cmds[k] = str(v);
  const strs = (v: unknown) => arr(v).filter((x): x is string => typeof x === "string");
  return {
    plugin: str(p["plugin"]), name: str(p["name"]), marketplace: str(p["marketplace"]), version: str(p["version"]), description: str(p["description"]),
    author: str(p["author"]), installed: p["installed"] === true, enabled: p["enabled"] === true, missing: p["missing"] === true, supported: p["supported"] !== false,
    reason: str(p["reason"]), source: str(p["source"]), skills: strs(p["skills"]), commands: strs(p["commands"]), mcp_servers: strs(p["mcp_servers"]), mcp_commands: cmds,
    hooks: un["hooks"] === true, agents: num(un["agents"]), warnings: strs(p["warnings"]),
  };
};
export const parsePluginList = (wire: Wire): Result<{ plugins: PluginRow[] }> => parsed(wire, () => ({ plugins: arr(wire["plugins"]).map(pluginRow) }));
export const parsePluginOne = (wire: Wire): Result<{ plugin: PluginRow }> => parsed(wire, () => ({ plugin: pluginRow(wire["plugin"]) }));

const IMPORT_STATUS = ["added", "exists", "would_add", "installed", "would_install", "skipped", "error"] as const;
export const parsePluginImport = (wire: Wire): Result<{ result: PluginImport }> =>
  parsed(wire, () => {
    const row = (kind: ImportRow["kind"], key: string) => (raw: unknown): ImportRow => {
      const r = rec(raw);
      return { kind, name: str(r[key]), source: str(r["source"]), status: oneOf<ImportStatus>(r["status"], IMPORT_STATUS, "skipped"), reason: str(r["reason"]) };
    };
    return {
      result: {
        dry_run: wire["dry_run"] === true,
        rows: [...arr(wire["marketplaces"]).map(row("marketplace", "marketplace")), ...arr(wire["plugins"]).map(row("plugin", "plugin"))],
      },
    };
  });

// the core's own words, cut for a notice: the first lines, at most n characters, the full text stays in a tooltip
export function shortError(text: string, n = 260): string {
  const flat = text.trim().split(/\r?\n/).filter(Boolean).slice(0, 3).join(" / ");
  return flat.length > n ? `${flat.slice(0, n - 1)}…` : flat;
}

// ---- argument lists
const R = (root: string) => ["--root", root];
export const args = {
  // "--" keeps a file name that starts with a dash from being read as a flag
  filesAct: (action: "open" | "reveal", root: string, path: string): string[] => ["files", action, ...R(root), "--json", "--", path],
  memoryList: (root: string): string[] => ["memory", "list", ...R(root), "--all", "--json"],
  memoryAdd: (root: string, scope: MemoryScope, text: string): string[] => ["memory", "add", ...R(root), eq("--scope", scope), eq("--text", text), "--json"],
  memoryEdit: (root: string, id: string, text: string): string[] => ["memory", "edit", id, ...R(root), eq("--text", text), "--json"],
  memoryToggle: (root: string, id: string, on: boolean): string[] => ["memory", on ? "on" : "off", id, ...R(root), "--json"],
  memoryRemove: (root: string, id: string): string[] => ["memory", "rm", id, ...R(root), "--json"],
  skillList: (root: string): string[] => ["skill", "list", ...R(root), "--json"],
  skillCheck: (root: string): string[] => ["skill", "check", ...R(root), "--json"],
  skillShow: (root: string, name: string): string[] => ["skill", "show", name, ...R(root), "--json"],
  skillToggle: (root: string, name: string, on: boolean): string[] => ["skill", on ? "on" : "off", name, ...R(root), "--json"],
  mcpList: (): string[] => ["mcp", "list", "--json"],
  mcpCheck: (): string[] => ["mcp", "check", "--json"],
  mcpAdd: (name: string, command: string, cmdArgs: string[], env: { key: string; value: string }[], timeout: number): string[] => [
    "mcp", "add", name, eq("--command", command), ...cmdArgs.map((a) => eq("--arg", a)), ...env.map((e) => eq("--env", `${e.key}=${e.value}`)), eq("--timeout", String(timeout)), "--json",
  ],
  // an http server: a url and headers instead of a command, the core refuses a secret-looking header value that is not ${VAR}
  mcpAddHttp: (name: string, url: string, headers: { key: string; value: string }[], timeout: number): string[] => [
    "mcp", "add", name, eq("--type", "http"), eq("--url", url), ...headers.map((h) => eq("--header", `${h.key}=${h.value}`)), eq("--timeout", String(timeout)), "--json",
  ],
  mcpCatalog: (): string[] => ["mcp", "catalog", "--json"],
  mcpAddCatalog: (id: string): string[] => ["mcp", "add", eq("--from-catalog", id), "--json"],
  mcpImport: (source: "claude" | "codex", dryRun: boolean): string[] => ["mcp", "import", source, ...(dryRun ? ["--dry-run"] : []), "--json"],
  mcpRemove: (name: string): string[] => ["mcp", "remove", name, "--json"],
  mcpToggle: (name: string, on: boolean): string[] => ["mcp", on ? "on" : "off", name, "--json"],
  // free text goes after "--", so a source that starts with a dash is never read as a flag
  pluginMarketAdd: (source: string): string[] => ["plugin", "marketplace", "add", "--json", "--", source],
  pluginMarketList: (): string[] => ["plugin", "marketplace", "list", "--json"],
  pluginMarketUpdate: (name: string | null): string[] => ["plugin", "marketplace", "update", "--json", ...(name ? ["--", name] : [])],
  pluginMarketRemove: (name: string): string[] => ["plugin", "marketplace", "remove", "--json", "--", name],
  pluginList: (available: boolean): string[] => ["plugin", "list", ...(available ? ["--available"] : []), "--json"],
  pluginInstall: (plugin: string, enable: boolean): string[] => ["plugin", "install", ...(enable ? ["--enable"] : []), "--json", "--", plugin],
  pluginSwitch: (plugin: string, on: boolean): string[] => ["plugin", on ? "enable" : "disable", "--json", "--", plugin],
  pluginUninstall: (plugin: string): string[] => ["plugin", "uninstall", "--json", "--", plugin],
  pluginShow: (plugin: string): string[] => ["plugin", "show", "--json", "--", plugin],
  pluginImport: (withPlugins: boolean, dryRun: boolean): string[] => ["plugin", "import", "claude", ...(withPlugins ? ["--with-plugins"] : []), ...(dryRun ? ["--dry-run"] : []), "--json"],
  chatsList: (root: string): string[] => ["chats", "list", ...R(root), "--json"],
  chatsSearch: (root: string, query: string): string[] => ["chats", "search", ...R(root), "--json", "--", query],
  chatsShow: (root: string, id: string, from: number, to: number): string[] => ["chats", "show", id, ...R(root), eq("--lines", `${from}-${to}`), "--json"],
  chatsRemove: (root: string, id: string): string[] => ["chats", "rm", id, ...R(root), "--json"],
  compactModelGet: (): string[] => ["compact-model", "get", "--json"],
  compactModelSet: (provider: string, model: string): string[] => ["compact-model", "set", eq("--provider", provider), eq("--model", model), "--json"],
  compactModelClear: (): string[] => ["compact-model", "set", "--clear", "--json"],
  adminUsers: (root: string): string[] => ["admin", "users", ...R(root), "--json"],
  adminRole: (root: string, id: string, role: string): string[] => ["admin", "role", ...R(root), eq("--id", id), eq("--role", role), "--json"],
  adminDisable: (root: string, id: string, disabled: boolean): string[] => ["admin", "disable", ...R(root), eq("--id", id), ...(disabled ? [] : ["--enable"]), "--json"],
  adminReset: (root: string, id: string): string[] => ["admin", "reset-password", ...R(root), eq("--id", id), "--json"],
  adminTickets: (root: string, status: string, kind: string, limit: number, offset: number): string[] => [
    "admin", "tickets", ...R(root), ...(status !== "all" ? [eq("--status", status)] : []), ...(kind !== "all" ? [eq("--kind", kind)] : []), eq("--limit", String(limit)), eq("--offset", String(offset)), "--json",
  ],
  adminTicket: (root: string, id: number): string[] => ["admin", "ticket", ...R(root), eq("--id", String(id)), "--json"],
  adminComment: (root: string, id: number, body: string): string[] => ["admin", "ticket-comment", ...R(root), eq("--id", String(id)), eq("--body", body), "--json"],
  adminStatus: (root: string, id: number, status: string): string[] => ["admin", "ticket-status", ...R(root), eq("--id", String(id)), eq("--status", status), "--json"],
};
