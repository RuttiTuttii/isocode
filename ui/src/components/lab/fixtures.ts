// fixtures for the lab gallery: realistic data plus the edge cases the brief asks for (a 40 character login,
// a 120 character path, a 2000 line ansi snippet, 100 skills, a 600 character server error, a 500 line chat,
// a 500 character memory entry, empty lists). generated lists are deterministic, no Math.random
import type {
  AdminUser,
  AskData,
  ChatHit,
  ChatSummary,
  CheckpointChipData,
  CompactionNoticeData,
  ContextReportData,
  ContextSettings,
  JobData,
  McpCatalogRow,
  McpServerRow,
  MemoryChipData,
  MemoryEntry,
  MentionItem,
  SkillChipData,
  SkillRow,
  SlashItem,
  SnippetData,
  TicketCounts,
  TicketDetail,
  TicketRow,
  TodoData,
  ToolCallData
} from "../../lib/uiTypes";

export type DemoState = "normal" | "loading" | "empty" | "error" | "long" | "other";

export const STATES: { value: DemoState; label: string }[] = [
  { value: "normal", label: "Обычное" },
  { value: "loading", label: "Загрузка" },
  { value: "empty", label: "Пусто" },
  { value: "error", label: "Ошибка" },
  { value: "long", label: "Длинные данные" },
  { value: "other", label: "Прочее" }
];

// a fixed "now" so relative times in the fixtures read the same on every run
export const NOW = Date.UTC(2026, 9, 31, 12, 0, 0) / 1000;

export const LONG_LOGIN = "ekaterina.vasilyeva-konstantinopolskaya4"; // 40
export const LONG_PATH =
  "src/harness/integrations/providers/openai_compatible/streaming/adapters/legacy/compat/response_chunk_normalizer_v2_0.py"; // 120

// ---------------------------------------------------------------- chat blocks

const E = "\u001b[";
const range = (from: number, n: number) => Array.from({ length: n }, (_, i) => from + i);

export const SNIP_TERMINAL: SnippetData = {
  id: "s1",
  kind: "terminal",
  title: "Упавший тест",
  source: "out#12",
  numbers: range(1, 16),
  truncated: false,
  lines: [
    `${E}35m$${E}0m pytest tests/test_auth.py -q`,
    `${E}1m============================= test session starts ==============================${E}0m`,
    "collected 14 items",
    "",
    `tests/test_auth.py ${E}32m..........${E}0m${E}31mF${E}0m${E}32m...${E}0m`,
    "",
    `${E}1m${E}31m___________________________ test_refresh_expired ____________________________${E}0m`,
    "",
    "    def test_refresh_expired(client):",
    "        token = make_token(expires_in=-1)",
    `>       assert client.refresh(token).status == ${E}1m401${E}22m`,
    `${E}31mE       AssertionError: assert 500 == 401${E}0m`,
    "",
    `${E}2mtests/test_auth.py:48: AssertionError${E}0m`,
    `${E}33m1 failed${E}0m, ${E}32m13 passed${E}0m in 0.42s`,
    `${E}38;5;208mextended colors are ignored${E}0m and ${E}4munderline${E}24m stays`
  ]
};

export const SNIP_EXCERPT: SnippetData = {
  id: "s2",
  kind: "file:excerpt",
  title: "Где обновляется токен",
  source: "src/auth/session.py",
  numbers: range(40, 21),
  truncated: false,
  lines: [
    "def refresh(self, token: str) -> Session:",
    '    """swap an expired access token for a new one"""',
    "    claims = decode(token, verify_exp=False)",
    "    if claims.kind != \"refresh\":",
    "        raise AuthError(\"not a refresh token\")",
    "    if claims.expired:",
    "        raise ExpiredRefresh(claims.sub)",
    "",
    "    user = self.users.get(claims.sub)",
    "    if user is None or user.disabled:",
    "        raise AuthError(\"user is gone\")",
    "",
    "    access = issue(user, kind=\"access\", ttl=ACCESS_TTL)",
    "    refresh = issue(user, kind=\"refresh\", ttl=REFRESH_TTL)",
    "    self.store.rotate(claims.jti, refresh.jti)",
    "    return Session(access=access, refresh=refresh)",
    "",
    "",
    "def revoke(self, jti: str) -> None:",
    "    self.store.drop(jti)",
    "    log.info(\"revoked %s\", jti)"
  ]
};

export const SNIP_GREP: SnippetData = {
  id: "s3",
  kind: "file:excerpt",
  title: "Вызовы refresh",
  source: "src/auth/session.py",
  numbers: [12, 13, 48, 49, 50, 112, 210],
  truncated: false,
  lines: [
    "from .tokens import decode, issue",
    "from .errors import AuthError, ExpiredRefresh",
    "    claims = decode(token, verify_exp=False)",
    "    if claims.kind != \"refresh\":",
    "        raise AuthError(\"not a refresh token\")",
    "        session = self.refresh(old)",
    "    return self.refresh(token)"
  ]
};

export const SNIP_NEW: SnippetData = {
  id: "s4",
  kind: "file:new",
  title: "Тест на истёкший refresh",
  source: "tests/test_refresh.py",
  numbers: range(1, 9),
  truncated: false,
  lines: [
    "import pytest",
    "from auth.session import ExpiredRefresh",
    "",
    "",
    "def test_refresh_expired(client, make_token):",
    "    token = make_token(kind=\"refresh\", expires_in=-1)",
    "    with pytest.raises(ExpiredRefresh):",
    "        client.session.refresh(token)"
  ]
};

export const SNIP_DIFF: SnippetData = {
  id: "s5",
  kind: "diff",
  title: "Правка обработчика",
  source: "src/auth/middleware.py",
  numbers: range(30, 12),
  truncated: false,
  stale: true,
  lines: [
    "@@ -30,9 +30,12 @@ class AuthMiddleware:",
    "     def __call__(self, request):",
    "         try:",
    "             return self.app(request)",
    "-        except Expired:",
    "-            return error(500)",
    "+        except ExpiredAccess:",
    "+            session = self.sessions.refresh(request.refresh_token)",
    "+            return self.app(request.with_session(session))",
    "+        except ExpiredRefresh:",
    "+            return error(401, \"session expired\")",
    "         finally:"
  ]
};

// 2000 lines of a build log with colors, for the chunked render
export const SNIP_HUGE: SnippetData = {
  id: "s6",
  kind: "output",
  title: "Сборка целиком",
  source: "out#31",
  numbers: range(1, 2000),
  truncated: true,
  lines: range(1, 2000).map((i) =>
    i % 97 === 0
      ? `${E}31merror${E}0m[E0${i % 900}]: mismatched types in ${E}1mmodule_${i}.rs${E}0m`
      : i % 13 === 0
        ? `${E}33mwarning${E}0m: unused variable \`tmp_${i}\``
        : `${E}32m   Compiling${E}0m crate_${String(i).padStart(4, "0")} v0.${i % 10}.${i % 7} ${E}2m(/work/target/${i})${E}0m`
  )
};

export const SNIP_EMPTY: SnippetData = { id: "s7", kind: "output", title: "Пустой вывод", source: "out#40", numbers: [], lines: [], truncated: false };

export const SNIP_LONG_PATH: SnippetData = { ...SNIP_NEW, id: "s8", title: "Нормализатор потоковых ответов старого протокола совместимости", source: LONG_PATH };

export const TOOLS: ToolCallData[] = [
  { id: "t1", tool: "read_file", args: 'path="src/auth/session.py" lines=1-120', status: "ok", seconds: 0.08, result: ["120 lines, 4.1 KB", "def refresh(self, token: str) -> Session:", "def revoke(self, jti: str) -> None:"] },
  { id: "t2", tool: "grep", args: 'pattern="refresh\\(" path="src/"', status: "ok", seconds: 0.21, result: ["src/auth/session.py:48", "src/auth/session.py:112", "src/api/routes.py:210"] },
  { id: "t3", tool: "edit_file", args: 'path="src/auth/middleware.py" old="except Expired:" new="except ExpiredAccess:"', status: "ok", seconds: 0.05, result: ["1 replacement"] },
  { id: "t4", tool: "bash", args: "pytest tests/test_auth.py -q", status: "running", seconds: 3.4, result: [] }
];

export const TOOL_ERROR: ToolCallData = {
  id: "t5",
  tool: "git_diff",
  args: 'ref="main..task/014"',
  status: "error",
  seconds: 1.2,
  result: ["fatal: ambiguous argument 'main..task/014'"],
  error: "Команда завершилась с кодом 128. Проверь, что ветка task/014 существует"
};

export const TOOL_LONG: ToolCallData = {
  id: "t6",
  tool: "mcp_call",
  args: `server="rea" tool="analyze_web_bundle" args={"url":"http://127.0.0.1:1431/assets/index-4f2a9c.js","depth":3,"include":["imports","exports","strings"],"path":"${LONG_PATH}"}`.slice(0, 200),
  status: "ok",
  seconds: 74,
  result: ["bundle: 1.8 MB, 412 modules", "imports: 1 204", "exports: 388", "strings: 9 812", "longest chain: main -> router -> lab -> fixtures", "eval: none", "network: none", "done"]
};

export const TODO: TodoData = {
  id: "td1",
  items: [
    { content: "Найти, где обновляется access-токен", status: "completed" },
    { content: "Добавить обработку истёкшего refresh", status: "completed" },
    { content: "Покрыть тестами оба случая", status: "in_progress" },
    { content: "Прогнать весь набор тестов", status: "pending" },
    { content: "Описать изменения в задаче", status: "pending" }
  ]
};
export const TODO_DONE: TodoData = { id: "td2", items: TODO.items.map((t) => ({ ...t, status: "completed" as const })) };
export const TODO_LONG: TodoData = {
  id: "td3",
  items: [
    { content: "Переписать нормализатор потоковых ответов так, чтобы он не терял последний чанк при обрыве соединения и корректно склеивал многобайтовые символы на границе", status: "in_progress" },
    ...range(1, 9).map((i) => ({ content: `Шаг ${i}: проверить адаптер ${i}`, status: "pending" as const }))
  ]
};

export const ASK_ONE: AskData = {
  id: "a1",
  questions: [
    {
      id: "q1",
      prompt: "Что делать, если refresh-токен тоже истёк?",
      allow_other: true,
      options: [
        { value: "logout", label: "Завершить сессию", description: "очистить токены и вернуть пользователя на экран входа" },
        { value: "retry", label: "Повторить запрос один раз", description: "после повторной аутентификации, без потери данных формы" },
        { value: "dialog", label: "Показать диалог входа", description: "не прерывая текущий экран" }
      ]
    }
  ]
};
export const ASK_STEPS: AskData = {
  id: "a2",
  questions: [
    ASK_ONE.questions[0]!,
    { id: "q2", prompt: "Где хранить refresh-токен?", options: [{ value: "cookie", label: "httpOnly cookie", description: "недоступен из скриптов страницы" }, { value: "memory", label: "В памяти", description: "пропадает при перезагрузке" }] },
    { id: "q3", prompt: "Как назвать ветку?", options: [] }
  ]
};
export const ASK_ANSWERED: AskData = { ...ASK_STEPS, id: "a3", answered: { answers: { q1: "retry", q2: "cookie", q3: "task/014-refresh" } } };
export const ASK_SKIPPED: AskData = { ...ASK_ONE, id: "a4", answered: { skipped: true } };

export const MEM_USED: MemoryChipData = {
  id: "m1",
  kind: "used",
  entries: [
    { id: "g1", scope: "global", source: "user_said", text: "Отвечать по-русски, коротко, без вступлений", quote: "пиши по-русски и без воды" },
    { id: "p3", scope: "project", source: "inferred", text: "Тесты запускаются через pytest -q из корня репозитория", quote: "" },
    { id: "p4", scope: "project", source: "user_said", text: "Ветки задач называются task/<номер>-<слово>", quote: "ветки называй task/номер-слово" }
  ]
};
export const MEM_SAVED: MemoryChipData = {
  id: "m2",
  kind: "saved",
  entries: [{ id: "p5", scope: "project", source: "inferred", text: "Refresh-токен хранится в httpOnly cookie", quote: "" }]
};
export const SKILL: SkillChipData = { id: "sk1", name: "pdf-tools" };
export const CP_SAVED: CheckpointChipData = { id: "c1", checkpoint: "cp3", files: 12, state: "saved" };
export const CP_RESTORED: CheckpointChipData = { ...CP_SAVED, id: "c2", state: "restored" };
export const COMPACT_DONE: CompactionNoticeData = { id: "n1", auto: true, state: "done", before: 43_600, after: 12_100, model: "deepseek/deepseek-v4.1-flash" };
export const COMPACT_FAIL: CompactionNoticeData = { id: "n2", auto: false, state: "failed", before: 43_600, after: 0, model: "deepseek/deepseek-v4.1-flash", error: "провайдер ответил 429, лимит запросов. Повтори через минуту" };

export const JOB_LINES = range(1, 60).map((i) =>
  i % 9 === 0 ? `${E}33mwarn${E}0m slow request /api/tasks ${i * 7} ms` : `${E}2m12:0${i % 10}:${String(i).padStart(2, "0")}${E}0m GET /api/tasks ${E}32m200${E}0m ${i % 40} ms`
);
export const JOB_RUN: JobData = { id: "j1", job: "job1", cmd: "npm run dev -- --port 1431", state: "running", seconds: 128, lines: JOB_LINES.slice(0, 30) };
export const JOB_EXIT: JobData = { id: "j2", job: "job2", cmd: "pytest -q", state: "exit", code: 0, seconds: 4.2, lines: [`${E}32m14 passed${E}0m in 0.61s`] };
export const JOB_FAIL: JobData = { id: "j3", job: "job3", cmd: "cargo build --release", state: "exit", code: 101, seconds: 41, lines: SNIP_HUGE.lines.slice(90, 100) };
export const JOB_KILLED: JobData = { id: "j4", job: "job4", cmd: `python -m http.server --directory ${LONG_PATH}`, state: "killed", seconds: 900, lines: [] };

// ---------------------------------------------------------------- composer

export const SLASH: SlashItem[] = [
  { kind: "skill", name: "pdf-tools", description: "Extract text and tables from PDF files", tokens: 240 },
  { kind: "skill", name: "release-notes", description: "Собрать заметки к релизу из коммитов", tokens: 410 },
  { kind: "skill", name: "sql-review", description: "Проверить миграции и запросы на блокировки", tokens: 1_180 },
  { kind: "skill", name: "broken-skill", description: "Нет описания во frontmatter", tokens: 0, disabled: true },
  { kind: "command", name: "review", description: "Ревью текущей ветки по чек-листу проекта" },
  { kind: "command", name: "deploy-staging", description: "Выкатить ветку на staging и прислать ссылку" },
  { kind: "builtin", name: "context", description: "Что сейчас лежит в контексте" },
  { kind: "builtin", name: "compact", description: "Сжать историю сейчас" },
  { kind: "builtin", name: "compact-model", description: "Выбрать модель для резюме" },
  { kind: "builtin", name: "skills", description: "Список скиллов" }
];

export const MENTIONS: MentionItem[] = [
  { path: "src/", kind: "dir" },
  { path: "src/auth/", kind: "dir" },
  { path: "tests/", kind: "dir" },
  { path: "src/auth/session.py", kind: "file", bytes: 4_210 },
  { path: "src/auth/middleware.py", kind: "file", bytes: 2_890 },
  { path: "src/auth/tokens.py", kind: "file", bytes: 1_304 },
  { path: "tests/test_auth.py", kind: "file", bytes: 6_120 },
  { path: "README.md", kind: "file", bytes: 812 },
  { path: LONG_PATH, kind: "file", bytes: 182_400 },
  { path: "docs/CONTEXT.md", kind: "file", bytes: 9_830 }
];

// ---------------------------------------------------------------- context

export const CONTEXT: ContextReportData = {
  window: 128_000,
  used_estimate: 43_600,
  measured_last_request: 37_200,
  free: 68_016,
  reserve: 16_384,
  compact_at: 111_616,
  deferred_mcp_tokens: 469_200,
  segments: [
    { name: "system prompt", tokens: 2_900, detail: "правила isocode" },
    { name: "tools", tokens: 6_400, detail: "24 инструмента" },
    { name: "mcp tools", tokens: 1_100, detail: "tool_search, mcp_call, mcp_servers" },
    { name: "skills", tokens: 310, detail: "4 скилла" },
    { name: "memory", tokens: 420, detail: "6 записей" },
    { name: "messages", tokens: 32_470, detail: "48 сообщений, резюме ~629" }
  ],
  usage: { chat: { input: 243_000, output: 12_480, calls: 8 }, compaction: { input: 41_200, output: 830, calls: 1 } }
};
export const CONTEXT_FRESH: ContextReportData = {
  ...CONTEXT,
  used_estimate: 9_200,
  measured_last_request: 0,
  free: 102_416,
  deferred_mcp_tokens: 0,
  segments: CONTEXT.segments.map((s) => (s.name === "messages" ? { ...s, tokens: 0, detail: "" } : s)),
  usage: {}
};
export const CONTEXT_FULL: ContextReportData = {
  ...CONTEXT,
  window: 1_000_000,
  used_estimate: 941_300,
  free: 42_316,
  segments: CONTEXT.segments.map((s) => (s.name === "messages" ? { ...s, tokens: 930_170, detail: "1 204 сообщения, два резюме, вывод сборки на 2 000 строк" } : s))
};

export const MODELS = [
  "deepseek/deepseek-v4.1",
  "deepseek/deepseek-v4.1-flash",
  "google/gemini-3.8-flash",
  "google/gemini-3.8-flash-lite",
  "anthropic/claude-haiku-5",
  "openai/gpt-oss-120b",
  "qwen/qwen3.5-coder-32b-instruct-with-a-very-long-model-id",
  "mistral/devstral-small",
  "meta/llama-5-70b"
];

// ---------------------------------------------------------------- settings

const DAY = 86_400;
const LONG_MEMORY =
  "Архитектура проекта: ядро на Python не зависит от интерфейса, приложение на Tauri и Svelte общается с ним только через события и json-ответы, внешние инструменты запускаются отдельными процессами. Тесты лежат в tests/ и гоняются через pytest -q, интерфейс проверяется svelte-check без ошибок и предупреждений. Ветки задач называются task/номер-слово, коммиты в стиле conventional commits строчными. Секреты не попадают ни в git, ни в память, ни в логи.";

export const MEMORY: MemoryEntry[] = [
  { id: "g1", scope: "global", text: "Отвечать по-русски, коротко, без вступлений", source: "user_said", quote: "пиши по-русски и без воды", chat: "chat:1a2b3c4d", message_id: 3, created_at: NOW - 12 * DAY, enabled: true },
  { id: "g2", scope: "global", text: "Работает инженером, пишет на C, Python и TypeScript", source: "inferred", quote: "", chat: "", message_id: -1, created_at: NOW - 9 * DAY, enabled: true },
  { id: "g3", scope: "global", text: "Предпочитает таблицы для сравнений и короткие списки", source: "user_said", quote: "сравнения давай таблицей", chat: "", message_id: -1, created_at: NOW - 5 * DAY, enabled: false },
  { id: "g4", scope: "global", text: "Не предлагать задачи, о которых не спрашивали", source: "user_said", quote: "не предлагай то, о чём я не спрашивал", chat: "chat:9f8e7d6c", message_id: 41, created_at: NOW - 2 * DAY, enabled: true },
  { id: "p1", scope: "project", text: "Тесты запускаются через pytest -q из корня репозитория", source: "inferred", quote: "", chat: "", message_id: -1, created_at: NOW - 20 * DAY, enabled: true },
  { id: "p2", scope: "project", text: "Ветки задач называются task/<номер>-<слово>", source: "user_said", quote: "ветки называй task/номер-слово", chat: "chat:1a2b3c4d", message_id: 12, created_at: NOW - 18 * DAY, enabled: true },
  { id: "p3", scope: "project", text: "Refresh-токен хранится в httpOnly cookie", source: "inferred", quote: "", chat: "", message_id: -1, created_at: NOW - 3 * DAY, enabled: true },
  { id: "p4", scope: "project", text: "Интерфейс проверяется svelte-check без предупреждений", source: "user_said", quote: "0 ошибок и 0 предупреждений", chat: "chat:5e6f7a8b", message_id: 7, created_at: NOW - 3 * DAY, enabled: true },
  { id: "p5", scope: "project", text: "Песочница по умолчанию встроенная (WebAssembly и Python)", source: "inferred", quote: "", chat: "", message_id: -1, created_at: NOW - DAY, enabled: false },
  { id: "p6", scope: "project", text: "Коммиты в стиле conventional commits, тема строчными", source: "user_said", quote: "коммиты conventional, строчными", chat: "chat:5e6f7a8b", message_id: 9, created_at: NOW - DAY, enabled: true },
  { id: "p7", scope: "project", text: `${LONG_MEMORY} ${LONG_MEMORY}`.slice(0, 500), source: "user_said", quote: LONG_MEMORY.slice(0, 220), chat: "chat:5e6f7a8b", message_id: 2, created_at: NOW - 3600, enabled: true }
];

const SKILL_BASE: SkillRow[] = [
  { name: "pdf-tools", status: "on", source: "user", auto: true, description: "Extract text and tables from PDF files. Use when reading or converting PDFs.", path: "~/.harness/skills/pdf-tools/SKILL.md", error: "", listing_tokens: 31, body_tokens: 240 },
  { name: "release-notes", status: "on", source: "project", auto: false, description: "Собрать заметки к релизу из коммитов с прошлого тега, сгруппировать по scope и убрать служебные.", path: ".harness/skills/release-notes/SKILL.md", error: "", listing_tokens: 42, body_tokens: 410 },
  { name: "sql-review", status: "off", source: "user", auto: true, description: "Проверить миграции и запросы на блокировки, длинные транзакции и отсутствующие индексы.", path: "~/.harness/skills/sql-review/SKILL.md", error: "", listing_tokens: 38, body_tokens: 1_180 },
  { name: "broken-skill", status: "invalid", source: "project", auto: true, description: "", path: ".harness/skills/broken-skill/SKILL.md", error: "нет frontmatter: файл должен начинаться с ---", listing_tokens: 0, body_tokens: 0 },
  { name: "pdf-tools", status: "shadowed", source: "user", auto: true, description: "Старая версия pdf-tools из ~/.claude/skills", path: "~/.harness/skills/pdf-tools-old/SKILL.md", error: "", listing_tokens: 28, body_tokens: 200 }
];
export const SKILLS: SkillRow[] = SKILL_BASE;
export const SKILLS_100: SkillRow[] = [
  ...SKILL_BASE,
  ...range(1, 95).map((i): SkillRow => ({
    name: `skill-${String(i).padStart(3, "0")}-${["lint", "deploy", "docs", "bench", "triage"][i % 5]}`,
    status: i % 11 === 0 ? "off" : "on",
    source: i % 3 === 0 ? "project" : "user",
    auto: i % 7 !== 0,
    description: `Описание скилла номер ${i}: что он делает и когда применяется. ${i % 4 === 0 ? "Длинное описание, которое не помещается в две строки и должно обрезаться многоточием, потому что в ряду мало места и ряд не должен расти в высоту из-за одного скилла." : ""}`,
    path: `~/.harness/skills/skill-${i}/SKILL.md`,
    error: "",
    listing_tokens: 20 + ((i * 7) % 40),
    body_tokens: 150 + ((i * 131) % 2400)
  }))
];
export const SKILL_TEXT = `---
name: pdf-tools
description: Extract text and tables from PDF files. Use when reading or converting PDFs.
---
# pdf tools

Read references/formats.md before converting a document.

1. Detect whether the PDF has a text layer.
2. If not, say so and stop: OCR is out of scope.
3. Tables go out as CSV, one file per table.
`;

const MCP_ERROR = (
  "exit code 1\nnpm ERR! code E404\nnpm ERR! 404 Not Found - GET https://registry.npmjs.org/rea-agentz - Not found\nnpm ERR! 404 'rea-agentz@6.5.0' is not in this registry.\n" +
  "npm ERR! 404 You should bug the author to publish it (or use the name yourself!)\nnpm ERR! 404 Note that you can also install from a tarball, folder, http url, or git url.\n" +
  "npm ERR! A complete log of this run can be found in: /home/user/.npm/_logs/2026-10-31T11_33_02_118Z-debug-0.log\nstderr tail: spawn npx ENOENT while resolving the package, retry after checking the command and the network"
).slice(0, 600);

export const MCP: McpServerRow[] = [
  { name: "rea", enabled: true, state: "ok", tools: 207, schema_tokens: 469_200, error: "", command: "npx -y rea-agents@6.5.0 mcp", transport: "stdio", url: "", source: "user" },
  { name: "rea-typo", enabled: true, state: "down", tools: null, schema_tokens: null, error: MCP_ERROR, command: "npx -y rea-agentz@6.5.0 mcp", transport: "stdio", url: "", source: "user" },
  { name: "files", enabled: true, state: "idle", tools: 12, schema_tokens: 3_400, error: "", command: `python -m mcp_files --root ${LONG_PATH}`, transport: "stdio", url: "", source: "user" },
  { name: "old", enabled: false, state: "off", tools: 4, schema_tokens: 900, error: "", command: "x", transport: "stdio", url: "", source: "user" },
  { name: "deepwiki", enabled: true, state: "ok", tools: 3, schema_tokens: 1_180, error: "", command: "https://mcp.deepwiki.com/mcp", transport: "http", url: "https://mcp.deepwiki.com/mcp", source: "user" },
  { name: "graphify", enabled: true, state: "ok", tools: 8, schema_tokens: 2_400, error: "", command: "graphify mcp", transport: "stdio", url: "", source: "plugin:graph-tools" }
];

export const MCP_CATALOG: McpCatalogRow[] = [
  { id: "playwright", title: "Playwright (браузер)", description: "Управление браузером: открыть страницу, прочитать, нажать, заполнить форму.", transport: "stdio", requires: ["npx"], available: false, missing: ["npx"], secrets: [], homepage: "", note: "Нужен установленный Chrome.", added: false, added_as: "" },
  { id: "deepwiki", title: "DeepWiki", description: "Вопросы по документации и коду открытых репозиториев GitHub.", transport: "http", requires: [], available: true, missing: [], secrets: [], homepage: "", note: "", added: true, added_as: "deepwiki" },
  { id: "github", title: "GitHub", description: "Репозитории, issues и pull requests через официальный сервер GitHub.", transport: "http", requires: [], available: true, missing: [], secrets: [{ var: "GITHUB_TOKEN", hint: "персональный токен: github.com/settings/tokens", set: false }], homepage: "", note: "", added: false, added_as: "" }
];

export const CTX_SETTINGS: ContextSettings = { window: 128_000, autoCompact: true, compactModel: "", saveChats: true, maxAgents: 3, codeMode: false };

// ---------------------------------------------------------------- chats

export const CHATS: ChatSummary[] = [
  { id: "chat:1a2b3c4d", started: "2026-10-31 08:12:40", last: "2026-10-31 09:02:11", messages: 9, title: "Добавь обновление access-токена в auth и покрой тестами" },
  { id: "chat:9f8e7d6c", started: "2026-10-30 16:40:02", last: "2026-10-30 17:55:31", messages: 42, title: "Почему падает test_gitbus_merge на windows, только в ci и только по пятницам после обеда" },
  { id: "chat:5e6f7a8b", started: "2026-10-29 10:01:00", last: "2026-10-29 10:20:45", messages: 3, title: "какой хост деплоя у staging" },
  { id: "chat:0c0ffee0", started: "2026-10-20 12:00:00", last: "2026-10-20 12:30:00", messages: 500, title: "" }
];

export const HITS: ChatHit[] = [
  { chat: "chat:5e6f7a8b", when: "2026-10-29 10:02:13", role: "assistant", tool: "", snippet: "staging живёт на [хосте] deploy-2, [деплой] идёт через make release", line: 5 },
  { chat: "chat:9f8e7d6c", when: "2026-10-30 17:01:00", role: "tool", tool: "bash", snippet: "ssh [deploy]-2 'systemctl status isocode' → active (running)", line: 88 },
  { chat: "chat:0c0ffee0", when: "2026-10-20 12:20:00", role: "user", tool: "", snippet: "напомни, на каком [хосте] крутится [деплой] прод-окружения", line: 412 }
];

// a readable transcript: a message starts with its role, long messages continue on plain lines
export function transcript(n: number): string[] {
  const out: string[] = [];
  const said = [
    "user: какой хост деплоя у staging",
    "assistant: Сейчас посмотрю в конфигурации и в прошлых чатах.",
    "tool chat_search: call {\"query\": \"хост деплоя staging\"}",
    "tool chat_search: chat:9f8e7d6c 2026-10-30 assistant: staging живёт на [хосте] deploy-2",
    "assistant: staging живёт на хосте deploy-2, деплой идёт через make release.",
    "Проверить можно так:",
    "  ssh deploy-2 'systemctl status isocode'"
  ];
  for (let i = 0; i < n; i++) out.push(said[i % said.length] ?? "");
  return out;
}

// ---------------------------------------------------------------- admin

export const ME = "u1";
const NAMES = ["anna", "boris", "vera", "gleb", "dina", "egor", "zoya", "ilya", "kira", "lev", "mila", "nikita", "olga", "pavel", "rita", "semyon"];
export const USERS: AdminUser[] = [
  { id: "u1", login: "admin", role: "admin", disabled: false, must_change: false, created_at: NOW - 200 * DAY },
  { id: "u2", login: "anna.k", role: "admin", disabled: false, must_change: false, created_at: NOW - 120 * DAY },
  { id: "u3", login: "boris", role: "user", disabled: true, must_change: false, created_at: NOW - 90 * DAY },
  { id: "u4", login: "vera_dev", role: "user", disabled: false, must_change: true, created_at: NOW - 3 * DAY },
  { id: "u5", login: LONG_LOGIN, role: "user", disabled: false, must_change: true, created_at: NOW - DAY },
  { id: "u6", login: "gleb", role: "user", disabled: false, must_change: false, created_at: NOW - 40 * DAY }
];
export const USERS_1000: AdminUser[] = [
  ...USERS,
  ...range(7, 1000).map((i): AdminUser => ({
    id: `u${i}`,
    login: `${NAMES[i % NAMES.length]}.${String(i).padStart(4, "0")}`,
    role: i % 50 === 0 ? "admin" : "user",
    disabled: i % 37 === 0,
    must_change: i % 23 === 0,
    created_at: NOW - (i % 400) * DAY - i
  }))
];

export const TICKETS: TicketRow[] = [
  { id: 14, kind: "password_reset", status: "open", login: "", title: "Не могу войти, забыла пароль", contact: "vera@example.org", created_at: NOW - 1800, updated_at: NOW - 1800 },
  { id: 13, kind: "bug", status: "open", login: "gleb", title: "После обновления 0.4.2 не открывается терминал задачи на Windows, окно остаётся пустым и через минуту падает", contact: "", created_at: NOW - 5 * 3600, updated_at: NOW - 3 * 3600 },
  { id: 12, kind: "question", status: "open", login: "anna.k", title: "Как подключить свой mcp-сервер?", contact: "", created_at: NOW - DAY, updated_at: NOW - DAY },
  { id: 11, kind: "bug", status: "in_progress", login: LONG_LOGIN, title: "Квота гостя сбрасывается раньше полуночи", contact: "", created_at: NOW - 3 * DAY, updated_at: NOW - 2 * DAY },
  { id: 9, kind: "question", status: "closed", login: "boris", title: "Можно ли запускать без Docker?", contact: "", created_at: NOW - 9 * DAY, updated_at: NOW - 8 * DAY }
];
export const TICKET_COUNTS: TicketCounts = { open: 3, in_progress: 1, closed: 12 };

export function ticketDetail(id: number): TicketDetail | null {
  const t = TICKETS.find((x) => x.id === id);
  if (!t) return null;
  const base = { ...t, closed_by: t.status === "closed" ? "admin" : "", meta: { version: "0.4.2", platform: "Windows 11 x64" } as Record<string, unknown> };
  if (t.kind === "password_reset")
    return { ...base, body: "Здравствуйте. Не могу войти в аккаунт vera_dev, пароль не подходит. Почта та же, что в профиле.", meta: { ...base.meta, login: "vera_dev" }, comments: [] };
  return {
    ...base,
    body: "Открываю задачу, нажимаю «Терминал», окно пустое. Через минуту приложение закрывается без сообщения.\n\nЛог приложил бы, но не нашёл, где он лежит.",
    comments: [
      { id: 1, author: t.login || "anonymous", is_admin: false, body: "Повторяется каждый раз, на двух машинах.", created_at: t.created_at + 600 },
      { id: 2, author: "u1", is_admin: true, body: "Спасибо. Лог лежит в %APPDATA%\\isocode\\logs, приложи последний файл.", created_at: t.created_at + 3600 },
      { id: 3, author: t.login || "anonymous", is_admin: false, body: "Приложил: isocode-2026-10-31.log", created_at: t.created_at + 7200 }
    ]
  };
}
