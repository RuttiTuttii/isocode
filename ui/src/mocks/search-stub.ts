// stand-in workspace history for browser dev (npm run dev): there is no core, so there are no other tasks to search.
// 24 tasks, with replies, diff files and commands, built from fixed templates so it is the same on every load.
// times are relative to `now`, so "today" and "week" filters always have something to show. never used inside the app.

import type { Author, Corpus, MessageEntry, TaskEntry, TaskRole, TaskStatus } from "../lib/search";

const MIN = 60_000;
const HOUR = 60 * MIN;
const DAY = 24 * HOUR;

interface Seed {
  id: string;
  title: string;
  slug: string;
  status: TaskStatus;
  role: TaskRole;
  // age in ms
  age: number;
  notes?: string;
}

const seeds: Seed[] = [
  { id: "bf8c3483", title: "Refresh токена", slug: "refresh", status: "review", role: "reviewer", age: 2 * MIN },
  { id: "7a2d10ce", title: "Миграция sessions на sqlite WAL", slug: "sessions-wal", status: "running", role: "worker", age: 40 * MIN },
  { id: "e91f5530", title: "Флаки тест test_gitbus_merge", slug: "gitbus-flaky", status: "failed", role: "worker", age: 3 * HOUR },
  { id: "4c1e9a02", title: "Перенести обработку событий ревьюера из оркестратора в отдельный модуль с повторными попытками и бэкоффом", slug: "move-reviewer-events-into-separate-module-with-retries", status: "review", role: "reviewer", age: 1 * DAY + 2 * HOUR },
  { id: "0b77e2f1", title: "Логи песочницы в отдельный поток", slug: "sandbox-logs", status: "merged", role: "worker", age: 3 * DAY },
  { id: "58c0aa19", title: "Ограничить параллельные запросы к провайдеру", slug: "provider-limit", status: "review", role: "reviewer", age: 4 * DAY, notes: "Лимит на провайдера, ретраи после refresh не считаются за новые запросы." },
  { id: "c3e8d4b2", title: "wasm-бэкенд песочницы", slug: "wasm-backend", status: "failed", role: "worker", age: 12 * DAY },
  { id: "9f1a6b03", title: "README: раздел «ограничения»", slug: "readme-limits", status: "merged", role: "worker", age: 13 * DAY },
  { id: "21d4c7aa", title: "Экспорт журнала событий в ndjson", slug: "events-export", status: "merged", role: "worker", age: 14 * DAY },
  { id: "33b9e610", title: "Подсветка синтаксиса в карточке изменений", slug: "diff-syntax", status: "merged", role: "worker", age: 15 * DAY },
  { id: "45f02d7c", title: "Предохранитель MCP: счётчик сбоев", slug: "mcp-breaker", status: "merged", role: "worker", age: 16 * DAY },
  { id: "5ac81e94", title: "Тёмная тема: контраст терминала", slug: "dark-terminal", status: "merged", role: "worker", age: 17 * DAY },
  { id: "6be3f205", title: "Проверка секретов перед коммитом", slug: "secret-scan", status: "merged", role: "worker", age: 18 * DAY },
  { id: "7cd4a316", title: "Откат слияния одной командой", slug: "merge-rollback", status: "failed", role: "worker", age: 19 * DAY },
  { id: "8de5b427", title: "Кэш образа песочницы", slug: "image-cache", status: "merged", role: "worker", age: 20 * DAY },
  { id: "9ef6c538", title: "Уточняющие вопросы: ограничение в пять шагов", slug: "clarify-steps", status: "merged", role: "worker", age: 21 * DAY },
  { id: "a0f7d649", title: "Журнал аудита ревьюера", slug: "reviewer-audit", status: "merged", role: "worker", age: 22 * DAY },
  { id: "b108e75a", title: "Параллельные worktree на Windows", slug: "windows-worktree", status: "failed", role: "worker", age: 23 * DAY },
  { id: "c219f86b", title: "Токены в шапке: одометр", slug: "odometer", status: "merged", role: "worker", age: 24 * DAY },
  { id: "d32a097c", title: "Настройка: выбор провайдера по умолчанию", slug: "default-provider", status: "merged", role: "worker", age: 25 * DAY },
  { id: "e43b1a8d", title: "Сводка по задаче в одну строку", slug: "task-summary", status: "merged", role: "worker", age: 26 * DAY },
  { id: "f54c2b9e", title: "Диагностика сети в предполётной проверке", slug: "net-doctor", status: "merged", role: "worker", age: 27 * DAY },
  { id: "065d3caf", title: "Лимит размера diff в карточке", slug: "diff-limit", status: "merged", role: "worker", age: 28 * DAY },
  { id: "176e4db0", title: "Сброс кэша графа зависимостей", slug: "graph-reset", status: "merged", role: "worker", age: 29 * DAY },
];

const files = [
  "src/auth/refresh.rs", "tests/auth/test_refresh_race.py", "src/harness/store/sessions.rs", "src/gitbus/merge_tests.rs",
  "src/harness/sandbox/backends/wasm/runtime/lifecycle/test_wasm_runtime_teardown_after_panic.rs", "src/harness/sandbox/logs.py",
  "tests/sandbox/test_logs_stream.py", "README.md", "ui/src/lib/events.ts", "ui/scripts/events.test.ts", "src/harness/reviewer/engine.py",
  "tests/reviewer/test_engine.py", "src/harness/mcp/breaker.py", "tests/mcp/test_breaker.py", "docs/UI_EVENTS.md", "src/harness/gitbus/merge.py",
  "tests/gitbus/test_merge.py", "ui/src/styles/tokens.css", "src/harness/preflight.py", "tests/test_preflight.py",
];

const commandTemplates: [string, number, number][] = [
  ["cargo test auth::refresh", 2400, 0],
  ["cargo test gitbus::merge -- --test-threads=1", 31_000, 1],
  ["python -m pytest -q tests/auth", 900, 0],
  ["cargo test --workspace --all-features --no-fail-fast -- --include-ignored sandbox::wasm", 252_000, 101],
  ["npm run test:events", 3100, 0],
  ["python -m pytest -q tests/sandbox", 4200, 0],
  ["python -m pytest -q tests/reviewer -k verdict", 1800, 0],
  ["git diff --stat main...HEAD", 120, 0],
  ["npm run check", 8400, 0],
  ["cargo clippy --all-targets -- -D warnings", 19_000, 0],
  ["python -m harness events --task bf8c3483 --json", 600, 0],
  ["python -m pytest -q tests/gitbus --maxfail=1", 6100, 0],
];

const authors: Exclude<Author, "refiner">[] = ["worker", "reviewer", "orchestrator", "user"];
const phrases: Record<Exclude<Author, "refiner">, string[]> = {
  user: [
    "прогони test целиком, не только auth",
    "сделай это отдельным коммитом",
    "почему тест падает только на macOS",
    "добавь тест на повторный вызов",
  ],
  orchestrator: [
    "создаю задачу и передаю её исполнителю, ветка уже готова",
    "исполнитель закончил, отдаю ревьюеру на проверку тестов и секретов",
    "ревьюер просит поправить тест, запускаю исправление",
  ],
  worker: [
    "добавил test_concurrent_refresh_waits, он падал до правки и проходит после",
    "переписал обработку ошибок, старые тесты остались зелёными",
    "вынес общий код в модуль, test-файл для него отдельно",
    "запустил test-набор: 14 прошли, 0 упали",
  ],
  reviewer: [
    "test покрывает основной путь, граничный случай с пустым вводом не проверен",
    "секретов в diff нет, границы ветки соблюдены, тест на откат добавьте",
    "замечание: имя test_it_works не описывает проверяемое поведение",
  ],
};

export function stubCorpus(now: number): Corpus {
  const tasks: TaskEntry[] = seeds.map((s) => ({
    id: s.id, title: s.title, branch: `task/${s.id}-${s.slug}`, status: s.status, role: s.role, createdAt: now - s.age, notes: s.notes,
  }));

  const messages: MessageEntry[] = [];
  const out: Corpus = { tasks, messages, files: [], commands: [] };

  // the open-task story of the design: a few hand written replies
  const first = seeds[0];
  const hand: [Author, string, number][] = [
    ["user", "сделай атомарный refresh токена и покрой гонку тестом", 5 * MIN],
    ["worker", "refresh теперь под мьютексом, второй запрос ждёт первый и берёт его токен", 3 * MIN],
    ["reviewer", "гонка между refresh и logout не покрыта, остальное ок", 2 * MIN],
    ["reviewer", "refresh token живёт 30 минут, ротация при каждом обновлении", 90_000],
  ];
  if (first) {
    hand.forEach(([author, text, ago], i) =>
      messages.push({ id: `stub-h${i}`, taskId: first.id, author, text, at: now - ago, anchor: `stub-h${i}`, view: author === "reviewer" ? "review" : "dialog" }),
    );
  }

  const limit = seeds[5];
  if (limit) messages.push({ id: "stub-h9", taskId: limit.id, author: "reviewer", text: "ретраи после refresh token не считаются за новые запросы к провайдеру", at: now - limit.age + 5 * MIN, anchor: "stub-h9", view: "review" });

  // the rest: four to six replies per task from the templates, deterministic
  seeds.forEach((s, ti) => {
    const count = 4 + (ti % 3);
    for (let i = 0; i < count; i += 1) {
      const author = authors[(ti + i) % authors.length] as Exclude<Author, "refiner">;
      const list = phrases[author];
      const text = `${list[(ti * 3 + i) % list.length]}`;
      messages.push({ id: `stub-m${ti}-${i}`, taskId: s.id, author, text, at: now - s.age + (i + 1) * 4 * MIN, anchor: `stub-m${ti}-${i}`, view: author === "reviewer" ? "review" : "dialog" });
    }
    const fileCount = 1 + (ti % 3);
    for (let i = 0; i < fileCount; i += 1) {
      const path = files[(ti * 2 + i) % files.length] as string;
      out.files.push({ id: `stub-f${ti}-${i}`, taskId: s.id, path, add: 3 + ((ti * 7 + i * 13) % 90), del: (ti + i * 5) % 31, at: now - s.age + 6 * MIN, anchor: `stub-f${ti}-${i}` });
    }
    const cmdCount = 2 + (ti % 4);
    for (let i = 0; i < cmdCount; i += 1) {
      const [command, ms, code] = commandTemplates[(ti + i * 5) % commandTemplates.length] as [string, number, number];
      out.commands.push({ id: `stub-c${ti}-${i}`, taskId: s.id, command, author: i % 2 ? "reviewer" : "worker", exitCode: code, durationMs: ms, at: now - s.age + (i + 2) * 5 * MIN, anchor: `stub-c${ti}-${i}` });
    }
  });

  // the first task has the files and the command from the design
  if (first) {
    out.files.unshift(
      { id: "stub-fr1", taskId: first.id, path: "src/auth/refresh.rs", add: 42, del: 7, at: now - 2 * MIN, anchor: "stub-fr1" },
      { id: "stub-fr2", taskId: first.id, path: "tests/auth/test_refresh_race.py", add: 6, del: 0, at: now - 2 * MIN, anchor: "stub-fr2" },
    );
    out.commands.unshift({ id: "stub-cr1", taskId: first.id, command: "cargo test auth::refresh", author: "worker", exitCode: 0, durationMs: 2400, at: now - 4 * MIN, anchor: "stub-cr1" });
  }
  return out;
}
