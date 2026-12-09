// the wire parsers, the argument lists, the browser stub of the one-shot core commands, and the chat settings: `npm run test:events`
import assert from "node:assert/strict";
import { test } from "node:test";
import { chatArgs, flagArgs } from "../src/lib/chatProtocol.ts";
import { DEFAULT_SETTINGS, loadSettings, parseSettings, saveSettings } from "../src/lib/chatSettings.ts";
import {
  args, mergeMcp, parseChatHits, parseChatList, parseChatShow, parseCompactModel, parseMcpCatalog, parseMcpCheck, parseMcpConfig, parseMcpImport, parseMemoryEntry, parseMemoryList,
  parseMarketplaceOne, parseMarketplaces, parseMarketplaceUpdate, parsePluginImport, parsePluginList, parsePluginOne, parseSkillList, shortError, parseTempPassword, parseTicket, parseTickets, parseUsers, type Wire,
} from "../src/lib/coreWire.ts";
import { mockCore } from "../src/mocks/core-stub.ts";

const ok = <T extends { ok: boolean }>(r: T): Extract<T, { ok: true }> => {
  assert.equal(r.ok, true, JSON.stringify(r));
  return r as Extract<T, { ok: true }>;
};

test("a failed answer keeps the core's text and reason, whatever the command", () => {
  for (const parse of [parseMemoryList, parseSkillList, parseUsers, parseTickets, parseChatList, parseMcpCheck]) {
    const r = parse({ ok: false, error: "forbidden for you", reason: "forbidden" } as Wire);
    assert.deepEqual(r, { ok: false, error: "forbidden for you", reason: "forbidden" });
  }
  assert.deepEqual(parseUsers({ ok: false } as Wire), { ok: false, error: "Ядро не ответило", reason: "core_error" });
  assert.equal((parseUsers({ ok: false, code: "unauthorized", error: "x" } as Wire) as { reason: string }).reason, "unauthorized");
});

test("memory entries are coerced: unknown scope and source fall back to the safe side", () => {
  const { entries } = ok(parseMemoryList({ ok: true, entries: [
    { id: "g1", scope: "global", text: "a", source: "user_said", quote: "q", chat: "chat:1a2b3c4d", message_id: 3, created_at: 9, enabled: true },
    { id: "x", scope: "team", text: 5, source: "robot" },
    "junk",
  ] }));
  assert.deepEqual(entries[0], { id: "g1", scope: "global", text: "a", source: "user_said", quote: "q", chat: "chat:1a2b3c4d", message_id: 3, created_at: 9, enabled: true });
  // an unknown source is never "the person's words"
  assert.deepEqual([entries[1]!.scope, entries[1]!.source, entries[1]!.text, entries[1]!.message_id, entries[1]!.enabled], ["project", "inferred", "", -1, true]);
  assert.equal(entries.length, 3);
  assert.equal(ok(parseMemoryEntry({ ok: true, entry: null })).entry, null);
});

test("skills and mcp rows", () => {
  const { skills } = ok(parseSkillList({ ok: true, skills: [{ name: "a", status: "weird", source: "project", auto: false, listing_tokens: 4 }] }));
  assert.deepEqual([skills[0]!.status, skills[0]!.source, skills[0]!.auto, skills[0]!.listing_tokens], ["invalid", "project", false, 4]);
  const check = ok(parseMcpCheck({ ok: true, servers: [{ name: "rea", enabled: true, state: "ok", tools: 207, schema_tokens: 469200, error: "", command: "npx x" }, { name: "n", state: "boom" }] })).servers;
  assert.deepEqual([check[0]!.tools, check[0]!.schema_tokens, check[1]!.state, check[1]!.tools], [207, 469200, "idle", null]);
  const cfg = ok(parseMcpConfig({ ok: true, servers: [{ name: "rea", enabled: true, command: "npx", args: ["-y", "pkg"], env: [{ key: "T", value: "${T}" }], timeout: 90, transport: "stdio" }, { name: "old", enabled: false, command: "x", args: [] }] })).servers;
  const merged = mergeMcp(cfg, [check[0]!]);
  assert.deepEqual(merged.map((r) => [r.name, r.state, r.tools]), [["rea", "ok", 207], ["old", "off", null]]);
  assert.equal(merged[1]!.command, "x");
  assert.equal(mergeMcp(cfg, [])[0]!.state, "idle");
});

test("chats, compact model, users and tickets", () => {
  assert.deepEqual(ok(parseChatList({ ok: true, chats: [{ id: "chat:1a2b3c4d", messages: 9, title: "t", started: "s", last: "l" }] })).chats[0], { id: "chat:1a2b3c4d", started: "s", last: "l", messages: 9, title: "t" });
  assert.equal(ok(parseChatHits({ ok: true, hits: [{ chat: "c", snippet: "[a] b" }] })).hits[0]!.line, 1);
  assert.deepEqual(ok(parseChatShow({ ok: true, chat: "c", total_lines: 31, from: 1, lines: ["[user] hi"] })), { ok: true, chat: "c", total: 31, from: 1, lines: ["[user] hi"] });
  assert.deepEqual(ok(parseCompactModel({ ok: true, compact_model: { provider: "p", model: "m" } })).model, { provider: "p", model: "m" });
  assert.equal(ok(parseCompactModel({ ok: true, compact_model: null })).model, null);
  assert.equal(ok(parseTempPassword({ ok: true, temp_password: "abc" })).password, "abc");
  const { users } = ok(parseUsers({ ok: true, users: [{ id: "u1", login: "a", role: "root", disabled: 1, must_change: true, created_at: 5 }] }));
  assert.deepEqual([users[0]!.role, users[0]!.disabled, users[0]!.must_change], ["user", false, true]);
  const t = ok(parseTickets({ ok: true, tickets: [{ id: 3, kind: "x", status: "y", title: "T" }], counts: { open: 2 } }));
  assert.deepEqual([t.tickets[0]!.kind, t.tickets[0]!.status, t.counts], ["question", "open", { open: 2, in_progress: 0, closed: 0 }]);
  const d = ok(parseTicket({ ok: true, ticket: { id: 1, body: "b", meta: { v: 1 }, comments: [{ id: 2, author: "u", is_admin: true, body: "c", created_at: 1 }, null] } })).ticket;
  assert.deepEqual([d.comments.length, d.comments[0]!.is_admin, d.meta], [2, true, { v: 1 }]);
});

test("argument lists use the = form for values and -- before free text", () => {
  assert.deepEqual(args.memoryAdd("/p", "global", "-x text"), ["memory", "add", "--root", "/p", "--scope=global", "--text=-x text", "--json"]);
  assert.deepEqual(args.memoryToggle("/p", "p3", false), ["memory", "off", "p3", "--root", "/p", "--json"]);
  assert.deepEqual(args.chatsSearch("/p", "-rf deploy"), ["chats", "search", "--root", "/p", "--json", "--", "-rf deploy"]);
  assert.deepEqual(args.mcpAdd("rea", "npx", ["-y", "pkg"], [{ key: "T", value: "${T}" }], 90), ["mcp", "add", "rea", "--command=npx", "--arg=-y", "--arg=pkg", "--env=T=${T}", "--timeout=90", "--json"]);
  assert.deepEqual(args.adminDisable("/p", "u1", false), ["admin", "disable", "--root", "/p", "--id=u1", "--enable", "--json"]);
  assert.deepEqual(args.adminDisable("/p", "u1", true), ["admin", "disable", "--root", "/p", "--id=u1", "--json"]);
  assert.deepEqual(args.adminTickets("/p", "all", "all", 50, 0), ["admin", "tickets", "--root", "/p", "--limit=50", "--offset=0", "--json"]);
  assert.deepEqual(args.adminTickets("/p", "open", "bug", 20, 40), ["admin", "tickets", "--root", "/p", "--status=open", "--kind=bug", "--limit=20", "--offset=40", "--json"]);
  assert.deepEqual(args.compactModelClear(), ["compact-model", "set", "--clear", "--json"]);
});

test("chat flags go onto the command line, the agent limit and code mode always and the rest only when they differ from the defaults", () => {
  assert.deepEqual(flagArgs({ window: 0, autoCompact: true, history: true, maxAgents: 3, codeMode: false }), ["--max-agents=3", "--code-mode=off"]);
  assert.deepEqual(flagArgs({ window: 200000, autoCompact: false, history: false, maxAgents: 8, codeMode: true }), ["--context-window=200000", "--auto-compact=off", "--history=off", "--max-agents=8", "--code-mode=on"]);
  assert.deepEqual(chatArgs({ root: "/p", mode: "direct", flags: { window: 32000, autoCompact: true, history: true, maxAgents: 3, codeMode: false } }), ["chat", "--events", "--root", "/p", "--mode=direct", "--context-window=32000", "--max-agents=3", "--code-mode=off"]);
});

test("chat settings survive garbage, a blocked storage and a round trip", () => {
  assert.deepEqual(parseSettings(null), DEFAULT_SETTINGS);
  assert.deepEqual(parseSettings({ window: -5, autoCompact: "yes", history: 0, mode: "root" }), DEFAULT_SETTINGS);
  assert.deepEqual(parseSettings({ window: 128000.4, autoCompact: false, mode: "direct" }), { window: 128000, autoCompact: false, history: true, maxAgents: 3, codeMode: false, mode: "direct" });
  assert.equal(parseSettings({ codeMode: true }).codeMode, true);
  assert.equal(parseSettings({ codeMode: "on" }).codeMode, false);
  const store = new Map<string, string>();
  const storage = { getItem: (k: string) => store.get(k) ?? null, setItem: (k: string, v: string) => void store.set(k, v) };
  saveSettings(storage, { window: 64000, autoCompact: false, history: false, maxAgents: 5, codeMode: true, mode: "direct" });
  assert.deepEqual(loadSettings(storage), { window: 64000, autoCompact: false, history: false, maxAgents: 5, codeMode: true, mode: "direct" });
  assert.deepEqual(loadSettings(null), DEFAULT_SETTINGS);
  assert.deepEqual(loadSettings({ getItem: () => "{broken", setItem: () => undefined }), DEFAULT_SETTINGS);
  saveSettings({ getItem: () => null, setItem: () => { throw new Error("quota"); } }, DEFAULT_SETTINGS);
});

// ---- the stub
test("stub memory: add, edit turns an entry into the person's own words, toggle, remove, secrets refused", () => {
  const before = ok(parseMemoryList(mockCore(args.memoryList("/p")))).entries.length;
  const added = ok(parseMemoryEntry(mockCore(args.memoryAdd("/p", "project", "новая запись")))).entry!;
  assert.deepEqual([added.source, added.scope, added.enabled], ["user_said", "project", true]);
  assert.equal(ok(parseMemoryList(mockCore(args.memoryList("/p")))).entries.length, before + 1);
  assert.equal(mockCore(args.memoryAdd("/p", "project", "key sk-abcdefghijklmnopqrstu")).ok, false);
  assert.equal(mockCore(args.memoryAdd("/p", "project", "  ")).ok, false);
  const edited = ok(parseMemoryEntry(mockCore(args.memoryEdit("/p", "p2", "поправлено")))).entry!;
  assert.deepEqual([edited.text, edited.source, edited.quote], ["поправлено", "user_said", ""]);
  assert.equal(ok(parseMemoryEntry(mockCore(args.memoryToggle("/p", "p2", false)))).entry!.enabled, false);
  assert.equal(ok(parseMemoryList(mockCore(["memory", "list", "--root", "/p", "--json"]))).entries.some((e) => e.id === "p2"), false);
  assert.equal(mockCore(args.memoryRemove("/p", added.id)).ok, true);
  assert.equal(mockCore(args.memoryRemove("/p", added.id)).ok, false);
});

test("stub skills: invalid and shadowed ones cannot be switched on", () => {
  const skills = ok(parseSkillList(mockCore(args.skillList("/p")))).skills;
  assert.ok(skills.some((s) => s.status === "invalid") && skills.some((s) => s.status === "shadowed") && skills.some((s) => !s.auto));
  assert.equal(mockCore(args.skillToggle("/p", "broken", true)).ok, false);
  assert.equal(mockCore(args.skillToggle("/p", "pdf-tools", true)).ok, true);
  assert.equal(ok(parseSkillList(mockCore(args.skillList("/p")))).skills.find((s) => s.name === "pdf-tools")!.status, "on");
  assert.match(String(mockCore(args.skillShow("/p", "reviewer")).text), /\[skill reviewer/);
  assert.equal(mockCore(args.skillShow("/p", "ghost")).ok, false);
});

test("stub mcp: config and check differ, add validates, remove and toggle work", () => {
  const cfg = ok(parseMcpConfig(mockCore(args.mcpList()))).servers;
  const check = ok(parseMcpCheck(mockCore(args.mcpCheck()))).servers;
  const merged = mergeMcp(cfg, check);
  // the plugin server is not in the user's file: the check is the only place that lists it
  assert.deepEqual(merged.map((r) => r.state), ["ok", "down", "off", "ok", "ok"]);
  assert.deepEqual(merged.map((r) => r.source), ["user", "user", "user", "user", "plugin"]);
  assert.deepEqual([merged[3]!.transport, merged[3]!.command], ["http", "https://mcp.deepwiki.com/mcp"]);
  assert.match(merged[1]!.error, /ModuleNotFoundError/);
  assert.equal(merged[0]!.tools, 207);
  assert.equal(mockCore(args.mcpAdd("bad name", "x", [], [], 30)).ok, false);
  assert.equal(mockCore(args.mcpAdd("rea", "x", [], [], 30)).ok, false);
  assert.equal(mockCore(args.mcpAdd("fresh", "uvx", ["tool"], [], 30)).ok, true);
  assert.equal(ok(parseMcpConfig(mockCore(args.mcpList()))).servers.at(-1)!.args[0], "tool");
  assert.equal(mockCore(args.mcpToggle("fresh", false)).ok, true);
  assert.equal(mockCore(args.mcpRemove("fresh")).ok, true);
  assert.equal(mockCore(args.mcpRemove("fresh")).ok, false);
});

test("mcp transport, source and defaults of an old core that does not send them", () => {
  const row = ok(parseMcpCheck({ ok: true, servers: [{ name: "a", state: "ok", transport: "http", url: "https://x.example/mcp", source: "project" }, { name: "b" }] })).servers;
  assert.deepEqual([row[0]!.transport, row[0]!.url, row[0]!.source], ["http", "https://x.example/mcp", "project"]);
  assert.deepEqual([row[1]!.transport, row[1]!.url, row[1]!.source], ["stdio", "", "user"]);
  const cfg = ok(parseMcpConfig({ ok: true, servers: [{ name: "w", enabled: true, transport: "http", url: "https://x.example/mcp", headers: [{ key: "Authorization", value: "Bearer ${T}" }] }] })).servers;
  assert.deepEqual([cfg[0]!.url, cfg[0]!.headers], ["https://x.example/mcp", [{ key: "Authorization", value: "Bearer ${T}" }]]);
  assert.equal(mergeMcp(cfg, [])[0]!.command, "https://x.example/mcp");
});

test("mcp catalog: parser, unknown keys dropped, add from the catalog marks the card", () => {
  const rows = ok(parseMcpCatalog({ ok: true, catalog: [{ id: "x", title: "X", available: false, missing: ["npx"], secrets: [{ var: "T", hint: "h", set: 1 }], extra: 1 }, { title: "no id" }, "junk"] })).catalog;
  assert.equal(rows.length, 1);
  assert.deepEqual([rows[0]!.available, rows[0]!.missing, rows[0]!.secrets, rows[0]!.added, rows[0]!.transport], [false, ["npx"], [{ var: "T", hint: "h", set: false }], false, "stdio"]);
  assert.deepEqual(args.mcpAddCatalog("github"), ["mcp", "add", "--from-catalog=github", "--json"]);
  const stub = ok(parseMcpCatalog(mockCore(args.mcpCatalog()))).catalog;
  assert.deepEqual(stub.map((c) => c.id), ["playwright", "chrome-devtools", "deepwiki", "context7", "github"]);
  assert.equal(stub.find((c) => c.id === "deepwiki")!.added, true);
  assert.equal(stub.find((c) => c.id === "playwright")!.available, true);
  assert.equal(mockCore(args.mcpAddCatalog("nope")).ok, false);
  assert.equal(mockCore(args.mcpAddCatalog("context7")).ok, true);
  assert.equal(mockCore(args.mcpAddCatalog("context7")).ok, false);
  const after = ok(parseMcpCatalog(mockCore(args.mcpCatalog()))).catalog;
  assert.equal(after.find((c) => c.id === "context7")!.added, true);
  assert.equal(ok(parseMcpConfig(mockCore(args.mcpList()))).servers.find((s) => s.name === "context7")!.transport, "http");
});

test("mcp http add: argument list and the core's refusal of a literal secret", () => {
  assert.deepEqual(args.mcpAddHttp("web", "https://x.example/mcp", [{ key: "Authorization", value: "Bearer ${T}" }], 30), ["mcp", "add", "web", "--type=http", "--url=https://x.example/mcp", "--header=Authorization=Bearer ${T}", "--timeout=30", "--json"]);
  const bad = mockCore(args.mcpAddHttp("web", "https://x.example/mcp", [{ key: "Authorization", value: "Bearer sk-abc" }], 30));
  assert.equal(bad.ok, false);
  assert.match(String(bad["error"]), /looks like a secret, write \$\{VAR\}/);
  assert.equal(mockCore(args.mcpAddHttp("web", "ftp://x", [], 30)).ok, false);
  assert.equal(mockCore(args.mcpAddHttp("web", "https://x.example/mcp", [{ key: "Authorization", value: "Bearer ${T}" }], 30)).ok, true);
});

test("mcp import: dry run writes nothing, the real run adds, secrets are names only", () => {
  assert.deepEqual(args.mcpImport("claude", true), ["mcp", "import", "claude", "--dry-run", "--json"]);
  assert.deepEqual(args.mcpImport("codex", false), ["mcp", "import", "codex", "--json"]);
  const before = ok(parseMcpConfig(mockCore(args.mcpList()))).servers.length;
  const dry = ok(parseMcpImport(mockCore(args.mcpImport("claude", true)))).result;
  assert.deepEqual([dry.dry_run, dry.imported, dry.skipped.map((s) => s.name)], [true, ["linear", "sentry"], ["rea"]]);
  assert.deepEqual(dry.secrets, [{ server: "linear", field: "header Authorization", var: "MCP_LINEAR_AUTHORIZATION" }]);
  assert.equal(ok(parseMcpConfig(mockCore(args.mcpList()))).servers.length, before);
  const real = ok(parseMcpImport(mockCore(args.mcpImport("claude", false)))).result;
  assert.deepEqual([real.dry_run, real.imported], [false, ["linear", "sentry"]]);
  assert.equal(ok(parseMcpConfig(mockCore(args.mcpList()))).servers.length, before + 2);
  assert.deepEqual(ok(parseMcpImport(mockCore(args.mcpImport("claude", false)))).result.imported, []);
  assert.equal(parseMcpImport({ ok: false, error: "/x/.claude.json not found" }).ok, false);
});

test("stub chats: list, search with the match in brackets, read by range, remove", () => {
  const list = ok(parseChatList(mockCore(args.chatsList("/p")))).chats;
  assert.ok(list.length >= 4 && list[0]!.id.startsWith("chat:"));
  const hits = ok(parseChatHits(mockCore(args.chatsSearch("/p", "compact")))).hits;
  assert.ok(hits.length >= 1 && hits[0]!.snippet.includes("[compact]"));
  const shown = ok(parseChatShow(mockCore(args.chatsShow("/p", list[0]!.id, 1, 6))));
  assert.deepEqual([shown.lines.length, shown.total > 6], [6, true]);
  assert.equal(mockCore(args.chatsShow("/p", "chat:deadbeef", 1, 5)).ok, false);
  assert.equal(mockCore(args.chatsRemove("/p", list.at(-1)!.id)).ok, true);
  assert.equal(ok(parseChatList(mockCore(args.chatsList("/p")))).chats.length, list.length - 1);
});

test("stub compact model: set, get, clear", () => {
  assert.equal(ok(parseCompactModel(mockCore(args.compactModelGet()))).model, null);
  assert.deepEqual(ok(parseCompactModel(mockCore(args.compactModelSet("p", "cheap")))).model, { provider: "p", model: "cheap" });
  assert.equal(ok(parseCompactModel(mockCore(args.compactModelClear()))).model, null);
});

test("stub admin: users, role and block changes, self protection, a one-time password", () => {
  const users = ok(parseUsers(mockCore(args.adminUsers("/p")))).users;
  assert.ok(users.length >= 12 && users.some((u) => u.login.length >= 40) && users.some((u) => u.disabled) && users.some((u) => u.must_change));
  const anna = users.find((u) => u.login === "anna")!;
  const boris = users.find((u) => u.login === "boris")!;
  const denied = mockCore(args.adminDisable("/p", anna.id, true));
  assert.deepEqual([denied.ok, denied.reason], [false, "forbidden"]);
  assert.equal(mockCore(args.adminRole("/p", boris.id, "admin")).ok, true);
  assert.equal(ok(parseUsers(mockCore(args.adminUsers("/p")))).users.find((u) => u.id === boris.id)!.role, "admin");
  assert.equal(mockCore(args.adminDisable("/p", boris.id, true)).ok, true);
  assert.equal(ok(parseUsers(mockCore(args.adminUsers("/p")))).users.find((u) => u.id === boris.id)!.disabled, true);
  assert.equal(mockCore(args.adminDisable("/p", boris.id, false)).ok, true);
  assert.match(ok(parseTempPassword(mockCore(args.adminReset("/p", boris.id)))).password, /^[A-Za-z0-9]{16}$/);
  assert.equal(mockCore(args.adminReset("/p", "nobody")).ok, false);
});

test("stub admin tickets: counts follow the filters' source, details, comments, a closed ticket refuses replies", () => {
  const all = ok(parseTickets(mockCore(args.adminTickets("/p", "all", "all", 50, 0))));
  assert.equal(all.tickets.length, 23);
  assert.equal(all.counts.open + all.counts.in_progress + all.counts.closed, 23);
  const open = ok(parseTickets(mockCore(args.adminTickets("/p", "open", "all", 50, 0))));
  assert.ok(open.tickets.every((t) => t.status === "open") && open.tickets.length === all.counts.open);
  assert.deepEqual(open.counts, all.counts, "counts always describe every ticket, not the page");
  const page = ok(parseTickets(mockCore(args.adminTickets("/p", "all", "bug", 3, 3))));
  assert.ok(page.tickets.length <= 3 && page.tickets.every((t) => t.kind === "bug"));
  const first = all.tickets[0]!;
  const detail = ok(parseTicket(mockCore(args.adminTicket("/p", first.id)))).ticket;
  assert.ok(detail.body.length > 0 && detail.meta["version"] === "0.2.0");
  assert.equal(mockCore(args.adminStatus("/p", first.id, "in_progress")).ok, true);
  assert.equal(mockCore(args.adminComment("/p", first.id, "Ответ")).ok, true);
  assert.equal(ok(parseTicket(mockCore(args.adminTicket("/p", first.id)))).ticket.comments.at(-1)!.body, "Ответ");
  assert.equal(mockCore(args.adminStatus("/p", first.id, "closed")).ok, true);
  const refused = mockCore(args.adminComment("/p", first.id, "поздно"));
  assert.deepEqual([refused.ok, refused.reason], [false, "conflict"]);
  assert.equal(ok(parseTicket(mockCore(args.adminTicket("/p", first.id)))).ticket.closed_by, "u01");
  assert.equal(mockCore(args.adminTicket("/p", 9999)).ok, false);
});

test("stub: an unknown command fails clearly", () => {
  assert.equal(mockCore(["warp", "drive"]).ok, false);
});

// ---- plugins and marketplaces: the shapes are the ones `harness plugin ... --json` printed against a local git marketplace and
// against anthropics/claude-plugins-official (docs/API_CONTRACT.md)

test("marketplace rows keep what the core says and survive missing fields", () => {
  const { marketplaces } = ok(parseMarketplaces({ ok: true, marketplaces: [
    { name: "claude-plugins-official", source: "anthropics/claude-plugins-official", kind: "github", path: "/h/p", updated: "2026-12-06T19:10:45Z", commit: "6690391", plugins: 316, error: "", description: "Directory" },
    { name: "x", kind: "ftp" },
    "junk",
  ] }));
  assert.equal(marketplaces[0]!.plugins, 316);
  assert.equal(marketplaces[0]!.kind, "github");
  // an unknown kind is read as a git source, nothing else is guessed
  assert.deepEqual([marketplaces[1]!.kind, marketplaces[1]!.plugins, marketplaces[1]!.error], ["git", 0, ""]);
  assert.equal(marketplaces.length, 3);
  assert.equal(ok(parseMarketplaceOne({ ok: true, marketplace: { name: "a", kind: "directory" } })).marketplace.kind, "directory");
});

test("marketplace update rows: unknown status is an error, never a quiet success", () => {
  const { rows } = ok(parseMarketplaceUpdate({ ok: true, marketplaces: [{ name: "a", status: "unchanged", commit: "1" }, { name: "b", status: "boom", error: "git failed" }] }));
  assert.deepEqual(rows.map((r) => r.status), ["unchanged", "error"]);
  assert.equal(rows[1]!.error, "git failed");
});

test("plugin rows: installed, available and show answers share one shape", () => {
  const installed = ok(parsePluginList({ ok: true, plugins: [{
    plugin: "demo@local-mk", name: "demo", marketplace: "local-mk", version: "1.2.0", commit: "6f2165c", enabled: false, installed: true, missing: false, description: "Demo plugin",
    author: "me", warnings: [], skills: ["demo:hello"], commands: ["demo:go"], mcp_servers: ["tools"], unsupported: { hooks: true, agents: 1 },
  }] })).plugins[0]!;
  assert.deepEqual([installed.enabled, installed.installed, installed.hooks, installed.agents, installed.mcp_servers], [false, true, true, 1, ["tools"]]);
  assert.deepEqual(installed.mcp_commands, {});

  const [offered, npm] = ok(parsePluginList({ ok: true, plugins: [
    { plugin: "a@m", name: "a", marketplace: "m", description: "d", version: "", source: "git-subdir", supported: true, reason: "", installed: false },
    { plugin: "npmy@m", name: "npmy", marketplace: "m", source: "npm", supported: false, reason: "unsupported source type 'npm'", installed: false },
  ] })).plugins;
  assert.deepEqual([offered!.supported, offered!.source, offered!.skills], [true, "git-subdir", []]);
  assert.deepEqual([npm!.supported, npm!.reason], [false, "unsupported source type 'npm'"]);

  // show fills the command line of each mcp server; a non-string value is dropped to an empty string
  const shown = ok(parsePluginOne({ ok: true, plugin: { plugin: "demo@local-mk", installed: true, mcp_servers: ["tools"], mcp_commands: { tools: "python x.py", bad: 5 } } })).plugin;
  assert.deepEqual(shown.mcp_commands, { tools: "python x.py", bad: "" });
  // a row that does not say "supported" is not blocked, only an explicit false is
  assert.equal(parsePluginOne({ ok: true, plugin: {} }).ok && ok(parsePluginOne({ ok: true, plugin: {} })).plugin.supported, true);
});

test("plugin import: marketplaces and plugins become one list, unknown statuses are skipped", () => {
  const { result } = ok(parsePluginImport({ ok: true, dry_run: true, marketplaces: [{ marketplace: "m", source: "o/r", status: "would_add", reason: "" }], plugins: [{ plugin: "p@m", status: "weird", reason: "x" }] }));
  assert.equal(result.dry_run, true);
  assert.deepEqual(result.rows.map((r) => [r.kind, r.name, r.status]), [["marketplace", "m", "would_add"], ["plugin", "p@m", "skipped"]]);
  // the refusal when Claude Code has nothing to import keeps its text
  const refused = parsePluginImport({ ok: false, error: "no Claude Code marketplaces found in /x/known_marketplaces.json" } as Wire);
  assert.deepEqual(refused, { ok: false, error: "no Claude Code marketplaces found in /x/known_marketplaces.json", reason: "core_error" });
});

test("plugin argument lists: free text goes after the dashes, flags before", () => {
  assert.deepEqual(args.pluginMarketAdd("--evil"), ["plugin", "marketplace", "add", "--json", "--", "--evil"]);
  assert.deepEqual(args.pluginMarketUpdate(null), ["plugin", "marketplace", "update", "--json"]);
  assert.deepEqual(args.pluginMarketUpdate("m"), ["plugin", "marketplace", "update", "--json", "--", "m"]);
  assert.deepEqual(args.pluginInstall("a@m", false), ["plugin", "install", "--json", "--", "a@m"]);
  assert.deepEqual(args.pluginInstall("a@m", true), ["plugin", "install", "--enable", "--json", "--", "a@m"]);
  assert.deepEqual(args.pluginSwitch("a@m", false), ["plugin", "disable", "--json", "--", "a@m"]);
  assert.deepEqual(args.pluginList(true), ["plugin", "list", "--available", "--json"]);
  assert.deepEqual(args.pluginImport(true, true), ["plugin", "import", "claude", "--with-plugins", "--dry-run", "--json"]);
  assert.deepEqual(args.pluginImport(false, false), ["plugin", "import", "claude", "--json"]);
});

test("shortError keeps the first lines of the core's text and cuts the rest", () => {
  assert.equal(shortError("one\ntwo\n\nthree\nfour"), "one / two / three");
  assert.equal(shortError("x".repeat(400), 50).length, 50);
  assert.equal(shortError("  fatal: not found  "), "fatal: not found");
});

test("the plugin stub answers the way the core does: install leaves a plugin off, enable flips it, bad sources are refused", () => {
  const call = (...a: string[]) => mockCore(a) as Wire & Record<string, any>; // eslint-disable-line
  const avail = ok(parsePluginList(call("plugin", "list", "--available", "--json"))).plugins;
  assert.ok(avail.length >= 8);
  assert.ok(avail.some((p) => !p.supported && p.reason));
  const before = ok(parsePluginList(call("plugin", "list", "--json"))).plugins.length;

  const installed = ok(parsePluginOne(call("plugin", "install", "--json", "--", "github@claude-plugins-official"))).plugin;
  assert.deepEqual([installed.enabled, installed.mcp_servers], [false, ["github"]]);
  assert.equal(ok(parsePluginList(call("plugin", "list", "--json"))).plugins.length, before + 1);
  assert.equal(ok(parsePluginOne(call("plugin", "show", "--json", "--", "github@claude-plugins-official"))).plugin.mcp_commands["github"]?.startsWith("docker"), true);
  assert.equal(ok(parsePluginOne(call("plugin", "enable", "--json", "--", "github@claude-plugins-official"))).plugin.enabled, true);
  assert.equal(ok(parsePluginOne(call("plugin", "disable", "--json", "--", "github@claude-plugins-official"))).plugin.enabled, false);
  assert.equal(call("plugin", "uninstall", "--json", "--", "github@claude-plugins-official").ok, true);
  assert.equal(call("plugin", "install", "--json", "--", "xcode@claude-plugins-official").ok, false);
  assert.equal(call("plugin", "install", "--json", "--", "nope@claude-plugins-official").ok, false);

  assert.equal(call("plugin", "marketplace", "add", "--json", "--", "nope/nope").ok, false);
  const added = ok(parseMarketplaceOne(call("plugin", "marketplace", "add", "--json", "--", "acme/tools"))).marketplace;
  assert.deepEqual([added.name, added.kind], ["tools", "github"]);
  assert.equal(ok(parseMarketplaces(call("plugin", "marketplace", "list", "--json"))).marketplaces.some((m) => m.name === "tools"), true);
  assert.equal(call("plugin", "marketplace", "remove", "--json", "--", "tools").ok, true);

  // the import shows a dry run first and changes nothing, then does it and says "exists" the second time
  const dry = ok(parsePluginImport(call("plugin", "import", "claude", "--with-plugins", "--dry-run", "--json"))).result;
  assert.equal(dry.rows.some((r) => r.status === "would_add"), true);
  const real = ok(parsePluginImport(call("plugin", "import", "claude", "--with-plugins", "--json"))).result;
  assert.equal(real.rows.some((r) => r.status === "installed"), true);
  const again = ok(parsePluginImport(call("plugin", "import", "claude", "--json"))).result;
  assert.equal(again.rows.every((r) => r.status === "exists"), true);
});

test("mcp servers of enabled plugins come from the check only and are marked, a config row is never doubled", () => {
  const config = parseMcpConfig({ ok: true, servers: [{ name: "rea", command: "npx", args: [] }] });
  const check = parseMcpCheck({ ok: true, servers: [
    { name: "rea", enabled: true, state: "ok", command: "npx", source: "user" },
    { name: "demo-tools", enabled: true, state: "down", command: "python x.py", source: "plugin", error: "exit 2" },
  ] });
  const rows = mergeMcp(ok(config).servers, ok(check).servers);
  assert.deepEqual(rows.map((r) => [r.name, r.source]), [["rea", "user"], ["demo-tools", "plugin"]]);
  // without a check the plugin server is not known yet
  assert.equal(mergeMcp(ok(config).servers, []).length, 1);
});

test("a skill that comes from a plugin keeps its source", () => {
  const { skills } = ok(parseSkillList({ ok: true, skills: [{ name: "demo:hello", status: "on", source: "plugin", plugin: "demo" }, { name: "x", source: "weird" }] }));
  assert.deepEqual(skills.map((s) => s.source), ["plugin", "user"]);
});
