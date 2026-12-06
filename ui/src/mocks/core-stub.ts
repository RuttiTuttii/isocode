// stand-in for the one-shot core commands in a browser tab (no sidecar): memory, skill, mcp, chats, compact-model, admin. same wire shapes as
// docs/API_CONTRACT.md, so lib/coreWire.ts and lib/chatApi.ts run in both worlds. state lives in memory, a reload resets it. never loaded inside the
// app. imports nothing by value, scripts/corewire.test.ts runs it in node. a hash flag `#/...?corefail` makes every call fail like an unreachable core.

import type { Wire } from "../lib/coreWire";

type Row = Record<string, any>; // eslint-disable-line

const NOW = 1793440000;
const day = 86400;

const flag = (args: string[], name: string): string => {
  const i = args.findIndex((a) => a === name || a.startsWith(`${name}=`));
  const hit = args[i];
  if (hit === undefined) return "";
  return hit.includes("=") ? hit.slice(name.length + 1) : (args[i + 1] ?? "");
};
const has = (args: string[], name: string) => args.includes(name);
const fail = (error: string, reason = "bad_request"): Wire => ({ ok: false, error, reason });
const positional = (args: string[], from: number): string => {
  const rest = args.slice(from);
  const dash = rest.indexOf("--");
  if (dash >= 0) return rest[dash + 1] ?? "";
  const skipValue = new Set(["--root", "--id", "--role", "--status", "--kind", "--limit", "--offset", "--lines", "--scope", "--text", "--body", "--command", "--timeout", "--from-catalog", "--url", "--header", "--type"]);
  for (let i = 0; i < rest.length; i++) {
    const a = rest[i] ?? "";
    if (skipValue.has(a)) i++;
    else if (!a.startsWith("-")) return a;
  }
  return "";
};

// ---------------------------------------------------------------- state
const memory: Row[] = [
  { id: "g1", scope: "global", text: "Отвечает по-русски, коротко, без официоза", source: "user_said", quote: "отвечай коротко и по-русски", chat: "chat:3a91c0de", message_id: 0, created_at: NOW - 9 * day, enabled: true },
  { id: "g2", scope: "global", text: "Инженер-практик, не нужны базовые объяснения", source: "inferred", quote: "", chat: "", message_id: -1, created_at: NOW - 6 * day, enabled: true },
  { id: "g3", scope: "global", text: "Любит конкретные цифры и проверяемые факты", source: "user_said", quote: "цифры и факты, без воды", chat: "chat:8c20f411", message_id: 2, created_at: NOW - 3 * day, enabled: true },
  { id: "p1", scope: "project", text: "Тесты запускаются командой pytest -q из venv вне репозитория", source: "user_said", quote: "гоняй тесты через pytest -q", chat: "chat:3a91c0de", message_id: 1, created_at: NOW - 5 * day, enabled: true },
  { id: "p2", scope: "project", text: "Порог compact считается в tools/context.py", source: "inferred", quote: "", chat: "", message_id: -1, created_at: NOW - 2 * day, enabled: true },
  { id: "p3", scope: "project", text: "Шлюз выкатывается только через deploy.sh после зелёных тестов", source: "user_said", quote: "на прод только через deploy.sh", chat: "", message_id: -1, created_at: NOW - 8 * day, enabled: false },
];

const skills: Row[] = [
  { name: "answer-style", status: "on", source: "user", auto: true, description: "Как оформлять итоговый ответ: коротко, без повторов, с проверяемыми числами.", path: "~/.harness/skills/answer-style/SKILL.md", error: "", listing_tokens: 38, body_tokens: 90 },
  { name: "reviewer", status: "on", source: "user", auto: true, description: "Проверить изменения перед слиянием: риски, тесты, секреты, границы ветки.", path: "~/.harness/skills/reviewer/SKILL.md", error: "", listing_tokens: 41, body_tokens: 240 },
  { name: "release-notes", status: "on", source: "project", auto: false, description: "Собрать заметки к релизу из коммитов. Запускается только вручную командой /skill:release-notes.", path: ".harness/skills/release-notes/SKILL.md", error: "", listing_tokens: 0, body_tokens: 310 },
  { name: "pdf-tools", status: "off", source: "user", auto: true, description: "Извлечь текст и таблицы из PDF. Использовать при чтении и конвертации PDF.", path: "~/.harness/skills/pdf-tools/SKILL.md", error: "", listing_tokens: 36, body_tokens: 410 },
  { name: "broken", status: "invalid", source: "user", auto: true, description: "", path: "~/.harness/skills/broken/SKILL.md", error: "missing frontmatter (--- block with name and description)", listing_tokens: 0, body_tokens: 0 },
  { name: "reviewer", status: "shadowed", source: "user", auto: true, description: "Старая версия ревьюера", path: "~/.harness/skills/old/reviewer/SKILL.md", error: "shadowed by the skill in .harness/skills/reviewer/SKILL.md", listing_tokens: 0, body_tokens: 0 },
];

// the catalog of the core (src/harness/mcp/catalog.py); #...?nonode in the url pretends the machine has no node
const noNode = typeof location !== "undefined" && location.hash.includes("nonode");
const catalog: Row[] = [
  { id: "playwright", title: "Playwright (браузер)", description: "Управление браузером: открыть страницу, прочитать, нажать, заполнить форму.", transport: "stdio", requires: ["npx"], homepage: "https://github.com/microsoft/playwright-mcp", note: "Нужен установленный Chrome.", match: "@playwright/mcp@latest" },
  { id: "chrome-devtools", title: "Chrome DevTools", description: "Отладка страниц в Chrome: консоль, сеть, производительность, снимки.", transport: "stdio", requires: ["npx"], homepage: "https://github.com/ChromeDevTools/chrome-devtools-mcp", note: "", match: "chrome-devtools-mcp@latest" },
  { id: "deepwiki", title: "DeepWiki", description: "Вопросы по документации и коду открытых репозиториев GitHub.", transport: "http", requires: [], homepage: "https://deepwiki.com", note: "", match: "https://mcp.deepwiki.com/mcp" },
  { id: "context7", title: "Context7", description: "Свежая документация библиотек и фреймворков по запросу.", transport: "http", requires: [], homepage: "https://context7.com", note: "", match: "https://mcp.context7.com/mcp" },
  { id: "github", title: "GitHub", description: "Репозитории, issues и pull requests через официальный сервер GitHub.", transport: "http", requires: [], homepage: "https://github.com/github/github-mcp-server", note: "", match: "https://api.githubcopilot.com/mcp/", secrets: [{ var: "GITHUB_TOKEN", hint: "персональный токен: github.com/settings/tokens", set: false }] },
];
const catalogEntry = (id: string): Row | undefined => catalog.find((c) => c.id === id);
const mcp: Row[] = [
  { name: "rea", enabled: true, command: "npx", args: ["-y", "rea-agents@6.5.0", "mcp"], env: [{ key: "REA_TOKEN", value: "${REA_TOKEN}" }], timeout: 90, transport: "stdio", url: "", headers: [], source: "user", state: "ok", tools: 207, schema_tokens: 469200, error: "" },
  { name: "docs", enabled: true, command: "uvx", args: ["docs-mcp"], env: [], timeout: 30, transport: "stdio", url: "", headers: [], source: "user", state: "down", tools: null, schema_tokens: null, error: "mcp server docs: initialize failed (exit 1), stderr: ModuleNotFoundError: No module named 'docs_mcp'" },
  { name: "old-graph", enabled: false, command: "graphify-mcp", args: [], env: [], timeout: 30, transport: "stdio", url: "", headers: [], source: "user", state: "off", tools: null, schema_tokens: null, error: "" },
  { name: "deepwiki", enabled: true, command: "", args: [], env: [], timeout: 30, transport: "http", url: "https://mcp.deepwiki.com/mcp", headers: [], source: "user", state: "ok", tools: 3, schema_tokens: 1180, error: "" },
];
// a server of a plugin: only `mcp check` knows it, it is not in the user's mcp.json
const pluginRow: Row = { name: "graphify", enabled: true, command: "graphify mcp", transport: "stdio", url: "", source: "plugin:graph-tools", state: "ok", tools: 8, schema_tokens: 2400, error: "" };
// what the import of Claude Code and Codex finds in the preview: the same shape as `mcp import ... --json`
const importable: Record<string, Row[]> = {
  claude: [{ name: "rea", exists: true }, { name: "linear", secret: "header Authorization", var: "MCP_LINEAR_AUTHORIZATION" }, { name: "sentry" }],
  codex: [{ name: "fs" }, { name: "remote", secret: "env API_KEY", var: "API_KEY" }],
};
const HEADER_SECRET = /(token|secret|key|auth)/i;

const chatLines = (title: string) => [`[user] ${title}`, "[assistant] Смотрю, где это лежит.", "[tool read_file] call {\"path\": \"src/harness/tools/loop.py\"}", "[tool read_file] [tool read_file: ok]", "    loop.py (330 lines)", "[assistant] Нашёл: порог считается в `_maybe_compact`."];
const chats: Row[] = [
  { id: "chat:3a91c0de", started: "2026-10-31 11:33:02", last: "2026-10-31 11:41:17", messages: 14, title: "Как считается порог compact и где его менять" },
  { id: "chat:8c20f411", started: "2026-10-30 18:02:40", last: "2026-10-30 18:20:05", messages: 31, title: "Починить падающий тест test_tools_git на ubuntu" },
  { id: "chat:51ad77be", started: "2026-10-29 09:15:12", last: "2026-10-29 09:16:30", messages: 4, title: "Список ключей конфига провайдера" },
  { id: "chat:0f4be912", started: "2026-10-27 22:48:01", last: "2026-10-28 00:12:44", messages: 58, title: "Перенос заметок аккаунтов в docs/ACCOUNTS.md и проверка ролей" },
];

const logins = ["anna", "boris", "chernyshevsky-the-very-long-login-name-40", "dasha", "egor", "fedya", "galina", "ivan", "kolya", "lena", "maxim", "nina"];
const users: Row[] = logins.map((login, i) => ({ id: `u${(i + 1).toString(16).padStart(2, "0")}`.padEnd(32, "0"), login, role: i === 0 || i === 4 ? "admin" : "user", disabled: i === 3 || i === 9, must_change: i === 5, created_at: NOW - (40 - i * 3) * day })) as Record<string, unknown>[];

const kinds = ["bug", "question", "password_reset"];
const statuses = ["open", "in_progress", "closed"];
const tickets: Row[] = Array.from({ length: 23 }, (_, i) => ({
  id: 23 - i, kind: kinds[i % 3], status: statuses[(i * 7) % 3], login: i % 3 === 2 && i % 2 ? "" : logins[(i * 5) % logins.length],
  title: ["Падает вход после обновления", "Как поменять модель по умолчанию", "Сбросить пароль", "Не открывается проект на Windows", "Квота кончилась раньше времени"][i % 5] + (i > 15 ? " (повтор)" : ""),
  body: "Подробное описание проблемы.\nШаги: открыть приложение, нажать «Войти», получить ошибку.", contact: i % 3 === 2 ? "@telegram_user" : "", meta: { version: "0.2.0", platform: i % 2 ? "win32" : "darwin" },
  created_at: NOW - (30 - i) * day, updated_at: NOW - (20 - i) * 3600 * 5, closed_by: "", comments: [] as Record<string, unknown>[],
})) as Record<string, unknown>[];
tickets[0]!.comments = [
  { id: 1, author: "u03", is_admin: false, body: "Подскажите, как восстановить доступ?", created_at: NOW - 2 * day },
  { id: 2, author: "u01", is_admin: true, body: "Сбросил пароль, временный передам лично.", created_at: NOW - day },
];

// ---------------------------------------------------------------- dispatch
let comment = 100;
function admin(args: string[]): Wire {
  const sub = args[1];
  const id = flag(args, "--id");
  if (sub === "users") return { ok: true, users: users.map((u) => ({ ...u })) };
  if (sub === "role" || sub === "disable" || sub === "reset-password") {
    const user = users.find((u) => u.id === id);
    if (!user) return fail("user not found", "not_found");
    if (user.login === "anna" && sub !== "reset-password") return fail("нельзя понизить или заблокировать себя", "forbidden");
    if (sub === "role") user.role = flag(args, "--role");
    else if (sub === "disable") user.disabled = !has(args, "--enable");
    else return { ok: true, temp_password: "k4Q9v2LxWm7ZpR3T" };
    return { ok: true };
  }
  if (sub === "tickets") {
    const status = flag(args, "--status");
    const kind = flag(args, "--kind");
    const limit = Number(flag(args, "--limit") || 50);
    const offset = Number(flag(args, "--offset") || 0);
    const list = tickets.filter((t) => (!status || t.status === status) && (!kind || t.kind === kind));
    const counts: Record<string, number> = { open: 0, in_progress: 0, closed: 0 };
    for (const t of tickets) counts[t.status] = (counts[t.status] ?? 0) + 1;
    return { ok: true, tickets: list.slice(offset, offset + limit).map(({ body: _b, meta: _m, comments: _c, ...row }) => row), counts };
  }
  const ticket = tickets.find((t) => String(t.id) === id);
  if (!ticket) return fail("ticket not found", "not_found");
  if (sub === "ticket") return { ok: true, ticket };
  if (sub === "ticket-comment") {
    if (ticket.status === "closed") return fail("ticket is closed", "conflict");
    ticket.comments.push({ id: ++comment, author: "u01", is_admin: true, body: flag(args, "--body"), created_at: NOW });
    return { ok: true };
  }
  if (sub === "ticket-status") {
    ticket.status = flag(args, "--status");
    ticket.closed_by = ticket.status === "closed" ? "u01" : "";
    return { ok: true };
  }
  return fail(`unknown admin command: ${sub}`);
}

export function mockCore(args: string[], delayMs = 0): Wire {
  void delayMs;
  if (typeof location !== "undefined" && location.hash.includes("corefail")) return fail("Ядро не отвечает", "unreachable");
  const [group, sub] = args;
  if (group === "admin") return admin(args);
  if (group === "memory") {
    if (sub === "list") return { ok: true, entries: memory.filter((e) => has(args, "--all") || e.enabled).map((e) => ({ ...e })) };
    if (sub === "add") {
      const scope = flag(args, "--scope");
      const text = flag(args, "--text").trim();
      if (!text) return fail("memory text must be 1..500 chars");
      if (/sk-[A-Za-z0-9]{16,}|token=/.test(text)) return fail("text looks like a secret, memory does not store those");
      const entry = { id: `${scope[0]}${memory.filter((m) => m.scope === scope).length + 4}`, scope, text, source: "user_said", quote: "", chat: "", message_id: -1, created_at: NOW, enabled: true };
      memory.push(entry);
      return { ok: true, entry };
    }
    const id = positional(args, 2);
    const index = memory.findIndex((e) => e.id === id);
    if (index < 0) return fail(`unknown memory entry: ${id}`);
    const entry = memory[index]!;
    if (sub === "rm") {
      memory.splice(index, 1);
      return { ok: true, entry: null, removed: id };
    }
    if (sub === "edit") Object.assign(entry, { text: flag(args, "--text"), source: "user_said", quote: "", chat: "", message_id: -1 });
    else entry.enabled = sub === "on";
    return { ok: true, entry: { ...entry } };
  }
  if (group === "skill") {
    if (sub === "list" || sub === "check") return { ok: true, skills: skills.map((s) => ({ ...s })), invalid: skills.filter((s) => s.status === "invalid").length };
    const skill = skills.find((s) => s.name === positional(args, 2) && s.status !== "shadowed");
    if (!skill) return fail(`unknown skill ${positional(args, 2)}`);
    if (sub === "show") return { ok: true, skill: { ...skill }, text: `[skill ${skill.name} from ${skill.source}]\n# ${skill.name}\n\n${skill.description}\n\nШаги:\n1. Прочитай изменения.\n2. Выпиши риски.\n3. Предложи правки.` };
    if (skill.status === "invalid") return fail("skill is invalid");
    skill.status = sub === "on" ? "on" : "off";
    return { ok: true, skill: { ...skill } };
  }
  if (group === "mcp") {
    const config = () => mcp.map(({ state: _s, tools: _t, schema_tokens: _k, error: _e, source: _o, ...cfg }) => cfg);
    if (sub === "list") return { ok: true, servers: config() };
    if (sub === "check") {
      const rows = mcp.map((m) => ({ name: m.name, enabled: m.enabled, state: m.enabled ? m.state : "off", tools: m.tools, schema_tokens: m.schema_tokens, error: m.error, command: m.transport === "http" ? m.url : [m.command, ...m.args].join(" "), transport: m.transport, url: m.url, source: m.source }));
      return { ok: true, servers: [...rows, pluginRow], warnings: [] };
    }
    if (sub === "catalog") {
      return { ok: true, catalog: catalog.map(({ match, ...c }) => {
        const added = mcp.find((m) => (m.url || m.args.find((a: string) => !a.startsWith("-"))) === match);
        const missing = noNode ? c.requires : [];
        return { ...c, entry: {}, available: missing.length === 0, missing, secrets: c.secrets ?? [], added: Boolean(added), added_as: added?.name ?? "" };
      }) };
    }
    if (sub === "import") {
      const source = positional(args, 2);
      const found = importable[source];
      if (!found) return fail("source must be claude or codex");
      const fresh = found.filter((f) => !f.exists && !mcp.some((m) => m.name === f.name));
      const result = {
        ok: true, source, dry_run: has(args, "--dry-run"), imported: fresh.map((f) => f.name), replaced: [],
        skipped: found.filter((f) => !fresh.includes(f)).map((f) => ({ name: f.name, reason: "already in mcp.json, use --replace" })),
        secrets: fresh.filter((f) => f.secret).map((f) => ({ server: f.name, field: f.secret, var: f.var })),
        warnings: fresh.filter((f) => f.secret).map((f) => `${f.name}: ${f.secret} looked like a secret and was replaced by \${${f.var}}, set ${f.var} in your shell`),
      };
      if (!result.dry_run) for (const f of fresh) mcp.push({ name: f.name, enabled: true, command: "npx", args: ["-y", f.name], env: [], timeout: 30, transport: "stdio", url: "", headers: [], source: "user", state: "idle", tools: null, schema_tokens: null, error: "" });
      return result;
    }
    const name = positional(args, 2);
    if (sub === "add") {
      const from = flag(args, "--from-catalog");
      if (from) {
        const item = catalogEntry(from);
        if (!item) return fail(`unknown catalog id: ${from}, known: ${catalog.map((c) => c.id).join(", ")}`);
        if (mcp.some((m) => m.name === item.id)) return fail(`server ${item.id} already exists, remove it first`);
        const http = item.transport === "http";
        mcp.push({ name: item.id, enabled: true, command: http ? "" : "npx", args: http ? [] : ["-y", item.match], env: [], timeout: 30, transport: item.transport, url: http ? item.match : "", headers: [], source: "user", state: "idle", tools: null, schema_tokens: null, error: "" });
        return { ok: true, added: { id: item.id, name: item.id }, warnings: [], servers: config() };
      }
      if (!/^[A-Za-z0-9_-]{1,40}$/.test(name)) return fail("name must be 1 to 40 characters: letters, digits, _ and -");
      if (mcp.some((m) => m.name === name)) return fail(`server ${name} already exists, remove it first`);
      const url = flag(args, "--url");
      if (url) {
        if (!/^https?:\/\/[^/]+/.test(url)) return fail("url must start with http:// or https://");
        const headers = args.filter((a) => a.startsWith("--header=")).map((a) => a.slice(9)).map((h) => ({ key: h.split("=")[0]!, value: h.slice(h.indexOf("=") + 1) }));
        // the same refusal the core gives for a literal secret
        const bad = headers.find((h) => HEADER_SECRET.test(h.key) && !/\$\{[A-Za-z_]\w*\}/.test(h.value));
        if (bad) return fail(`header ${bad.key} looks like a secret, write \${VAR} (for example Bearer \${TOKEN}) and keep the value in your shell`);
        mcp.push({ name, enabled: true, command: "", args: [], env: [], timeout: Number(flag(args, "--timeout") || 30), transport: "http", url, headers, source: "user", state: "idle", tools: null, schema_tokens: null, error: "" });
      } else {
        mcp.push({ name, enabled: true, command: flag(args, "--command"), args: args.filter((a) => a.startsWith("--arg=")).map((a) => a.slice(6)), env: [], timeout: Number(flag(args, "--timeout") || 30), transport: "stdio", url: "", headers: [], source: "user", state: "idle", tools: null, schema_tokens: null, error: "" });
      }
    } else {
      const index = mcp.findIndex((m) => m.name === name);
      if (index < 0) return fail(`unknown mcp server: ${name}`);
      if (sub === "remove") mcp.splice(index, 1);
      else mcp[index]!.enabled = sub === "on";
    }
    return { ok: true, servers: config() };
  }
  if (group === "chats") {
    if (sub === "list") return { ok: true, chats: chats.map((c) => ({ ...c })) };
    if (sub === "search") {
      const q = positional(args, 2).toLowerCase();
      const hits = chats.filter((c) => String(c.title).toLowerCase().includes(q) || q.split(/\s+/).some((w) => w.length > 2 && String(c.title).toLowerCase().includes(w)))
        .map((c) => ({ chat: c.id, when: c.started, role: "user", tool: "", snippet: String(c.title).replace(new RegExp(`(${q.split(/\s+/)[0]})`, "i"), "[$1]"), line: 1 }));
      return { ok: true, hits };
    }
    const id = positional(args, 2);
    const chat = chats.find((c) => c.id === id);
    if (!chat) return fail(`unknown chat ${id}`);
    if (sub === "rm") {
      chats.splice(chats.indexOf(chat), 1);
      return { ok: true, removed: id, messages: chat.messages };
    }
    const lines: string[] = Array.from({ length: 5 }, () => chatLines(String(chat.title))).flat();
    const [a, b] = flag(args, "--lines").split("-").map(Number);
    return { ok: true, chat: id, total_lines: lines.length, from: a || 1, lines: lines.slice((a || 1) - 1, b || 120) };
  }
  if (group === "compact-model") {
    if (sub === "set") compactModel = has(args, "--clear") ? null : { provider: flag(args, "--provider"), model: flag(args, "--model") };
    return { ok: true, compact_model: compactModel };
  }
  return fail(`unknown command: ${group}`);
}
let compactModel: { provider: string; model: string } | null = null;
