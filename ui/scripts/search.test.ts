// search and filters: prefixes, exact phrases, highlight, ranking, filters, layout fix (npm run test:events runs this too)
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  STATUSES, activeCount, destination, emptyCorpus, emptyFilters, explainEmpty, filterChips, filterTasks, sortTasks, fixLayout, formatWhen, highlight, matchTerms, moreLabel,
  parseFilters, parseQuery, plainItem, plural, pushRecent, rebuildQuery, removeChip, searchCommands, searchFiles, searchGroup, searchMessages, searchTasks, searchedLine,
  splitPath, toggleIn, windowAround, type Corpus, type TaskEntry,
} from "../src/lib/search.ts";
import { corpusFromTurns, findBlock } from "../src/lib/searchCorpus.ts";
import type { Turn } from "../src/lib/chat.ts";

const NOW = new Date(2026, 9, 21, 15, 0, 0).getTime();
const H = 3_600_000;
const D = 24 * H;

const task = (id: string, title: string, status: TaskEntry["status"], role: TaskEntry["role"], age: number, extra: Partial<TaskEntry> = {}): TaskEntry => ({
  id, title, branch: `task/${id}-x`, status, role, createdAt: NOW - age, ...extra,
});

const corpus: Corpus = {
  tasks: [
    task("a1", "Refresh токена", "review", "reviewer", H),
    task("b2", "Миграция sessions на sqlite WAL", "running", "worker", 2 * H),
    task("c3", "Флаки test_gitbus_merge", "failed", "worker", 10 * H),
    task("d4", "Логи песочницы", "merged", "worker", 3 * D),
    task("e5", "Лимит запросов", "review", "reviewer", 20 * D, { notes: "ретраи после refresh не считаются за новые запросы" }),
  ],
  messages: [
    { id: "m1", taskId: "a1", author: "user", text: "сделай атомарный refresh токена", at: NOW - 5 * H, anchor: "t1" },
    { id: "m2", taskId: "a1", author: "worker", text: "refresh теперь под мьютексом\nвторой запрос ждёт первый", at: NOW - 4 * H, anchor: "t2" },
    { id: "m3", taskId: "a1", author: "reviewer", text: "прогони refreshing и тесты", at: NOW - 3 * H, anchor: "t3", view: "review" },
    { id: "m4", taskId: "a1", author: "worker", text: "токен живёт 30 минут, refresh token ротируется", at: NOW - 2 * H, anchor: "t4" },
  ],
  files: [
    { id: "f1", taskId: "a1", path: "src/auth/refresh.rs", add: 42, del: 7, at: NOW - H, anchor: "d1" },
    { id: "f2", taskId: "a1", path: "tests/auth/test_refresh_race.py", add: 6, del: 0, at: NOW - H, anchor: "d1" },
    { id: "f3", taskId: "c3", path: "src/gitbus/merge.rs", add: 1, del: 1, at: NOW - 9 * H, anchor: "d2" },
  ],
  commands: [
    { id: "c1", taskId: "a1", command: "cargo test auth::refresh", author: "worker", exitCode: 0, durationMs: 2400, at: NOW - 2 * H, anchor: "k1" },
    { id: "c2", taskId: "c3", command: "cargo test gitbus::merge", author: "worker", exitCode: 1, durationMs: 31_000, at: NOW - 9 * H, anchor: "k2" },
  ],
};

test("prefixes pick the group, the quotes make an exact phrase", () => {
  assert.deepEqual([parseQuery("refresh").scope, parseQuery("refresh").terms], ["all", ["refresh"]]);
  assert.equal(parseQuery("#refresh").scope, "tasks");
  assert.equal(parseQuery("@ refresh.rs").scope, "files");
  assert.deepEqual(parseQuery("@ refresh.rs").terms, ["refresh.rs"]);
  assert.equal(parseQuery("$cargo test").scope, "commands");
  assert.deepEqual(parseQuery("$cargo test").terms, ["cargo", "test"]);
  const exact = parseQuery('"refresh token"');
  assert.deepEqual([exact.exact, exact.scope, exact.terms], [true, "messages", ["refresh token"]]);
  assert.equal(parseQuery('#"refresh токена"').scope, "tasks");
  // typing is not finished: the quote is still open
  assert.deepEqual(parseQuery('"refresh to').terms, ["refresh to"]);
  assert.equal(parseQuery('"refresh to').exact, true);
});

test("an empty query is empty, with or without a prefix", () => {
  for (const raw of ["", "   ", "#", "@ ", '""', '"  "']) assert.equal(parseQuery(raw).empty, true, raw);
  assert.equal(searchGroup("tasks", corpus, parseQuery(""), 3).total, 0);
});

test("matching is case blind, folds ё, needs every word, and gives ranges", () => {
  assert.deepEqual(matchTerms("Refresh токена", ["REFRESH"])?.ranges, [[0, 7]]);
  assert.deepEqual(matchTerms("всё готово", ["все"])?.ranges, [[0, 3]]);
  assert.equal(matchTerms("Refresh токена", ["refresh", "token"]), null);
  assert.deepEqual(matchTerms("refresh refresh", ["refresh"])?.ranges, [[0, 7], [8, 15]]);
  // overlapping hits of two words become one range
  assert.deepEqual(matchTerms("refresh", ["ref", "fresh"])?.ranges, [[0, 7]]);
});

test("highlight cuts the text at the ranges and never invents markup", () => {
  assert.deepEqual(highlight("Refresh токена", [[0, 7]]), [{ text: "Refresh", hit: true }, { text: " токена", hit: false }]);
  assert.deepEqual(highlight("a<b>c", [[1, 4]]), [{ text: "a", hit: false }, { text: "<b>", hit: true }, { text: "c", hit: false }]);
  assert.deepEqual(highlight("abc", []), [{ text: "abc", hit: false }]);
  // a slice of the text, as the path label does for the directory and the file name
  assert.deepEqual(highlight("src/refresh.rs", [[4, 11]], 4, 14), [{ text: "refresh", hit: true }, { text: ".rs", hit: false }]);
  assert.deepEqual(highlight("src/refresh.rs", [[4, 11]], 0, 4), [{ text: "src/", hit: false }]);
});

test("a long text is cut around the match and the ranges follow", () => {
  const text = `${"слово ".repeat(30)}refresh ${"конец ".repeat(30)}`;
  const hit = matchTerms(text, ["refresh"])!;
  const cut = windowAround(text, hit.ranges, 80, 20);
  assert.ok(cut.text.startsWith("…") && cut.text.endsWith("…"));
  assert.ok(cut.text.length <= 82);
  const [s, e] = cut.ranges[0]!;
  assert.equal(cut.text.slice(s, e), "refresh");
  assert.equal(windowAround("short", [[0, 1]]).text, "short");
});

test("tasks: found by title, branch and notes; a whole word ranks above a part of one", () => {
  const found = searchTasks(corpus, parseQuery("refresh"), 10);
  assert.equal(found.total, 2);
  assert.deepEqual(found.items.map((i) => i.id), ["a1", "e5"]);
  assert.equal(found.items[0]?.match_in, "title");
  assert.equal(found.items[1]?.match_in, "snippet");
  assert.match(found.items[1]?.snippet ?? "", /refresh/);
  assert.equal(searchTasks(corpus, parseQuery("миграц"), 10).items[0]?.id, "b2");

  const words: Corpus = { ...emptyCorpus(), tasks: [task("p", "prefix of it", "running", "worker", 0), task("q", "a pre fix", "running", "worker", H)] };
  // the older task has the whole word, the newer one only a part of a word
  assert.deepEqual(searchTasks(words, parseQuery("pre"), 10).items.map((i) => i.id), ["q", "p"]);
});

test("equal rank: the fresher one first", () => {
  const items = searchMessages(corpus, parseQuery("refresh"), 10).items;
  // m2 and m1 hold the whole word, m3 only a part of one; among equals the later reply goes first
  assert.deepEqual(items.map((i) => i.id), ["m4", "m2", "m1", "m3"]);
});

test("messages: the text is flat, cut and carries the author and the anchor", () => {
  const item = searchMessages(corpus, parseQuery("мьютексом"), 10).items[0]!;
  assert.equal(item.title, "refresh теперь под мьютексом второй запрос ждёт первый");
  assert.equal(item.author, "worker");
  assert.deepEqual(item.target, { task_id: "a1", view: "dialog", anchor: "t2" });
  assert.equal(item.task.title, "Refresh токена");
  assert.equal(searchMessages(corpus, parseQuery("refreshing"), 10).items[0]?.target.view, "review");
});

test("an exact phrase is one piece, not separate words", () => {
  assert.equal(searchMessages(corpus, parseQuery('"refresh token"'), 10).total, 1);
  assert.equal(searchMessages(corpus, parseQuery("token refresh"), 10).total, 1);
  assert.equal(searchMessages(corpus, parseQuery('"token refresh"'), 10).total, 0);
});

test("files and commands: paths split, names outrank directories, exit codes come along", () => {
  const files = searchFiles(corpus, parseQuery("@refresh"), 10);
  assert.deepEqual(files.items.map((i) => i.title), ["src/auth/refresh.rs", "tests/auth/test_refresh_race.py"]);
  assert.deepEqual(files.items[0]?.diff, { add: 42, del: 7 });
  assert.deepEqual(splitPath("src/auth/refresh.rs"), { dir: "src/auth/", name: "refresh.rs" });
  assert.deepEqual(splitPath("README.md"), { dir: "", name: "README.md" });
  const commands = searchCommands(corpus, parseQuery("$cargo test"), 10);
  assert.equal(commands.total, 2);
  assert.equal(commands.items[0]?.id, "c1");
  assert.equal(commands.items.find((i) => i.id === "c2")?.exit_code, 1);
});

test("limit shows part of the group, total says how many there are", () => {
  const group = searchMessages(corpus, parseQuery("refresh"), 2);
  assert.equal(group.items.length, 2);
  assert.equal(group.total, 4);
  assert.equal(moreLabel("messages", 2), "Показать ещё 2 реплики");
  assert.equal(moreLabel("commands", 37), "Показать ещё 37 команд");
  assert.equal(moreLabel("files", 21), "Показать ещё 21 файл");
});

test("filters: any of the statuses and roles, all of the three groups, period by the clock", () => {
  const all = corpus.tasks;
  assert.equal(filterTasks(all, emptyFilters(), NOW).length, 5);
  assert.deepEqual(filterTasks(all, { ...emptyFilters(), status: ["review"] }, NOW).map((t) => t.id), ["a1", "e5"]);
  assert.deepEqual(filterTasks(all, { ...emptyFilters(), status: ["review", "failed"] }, NOW).map((t) => t.id), ["a1", "c3", "e5"]);
  assert.deepEqual(filterTasks(all, { status: ["review"], role: ["reviewer"], period: "week" }, NOW).map((t) => t.id), ["a1"]);
  assert.deepEqual(filterTasks(all, { ...emptyFilters(), period: "today" }, NOW).map((t) => t.id), ["a1", "b2", "c3"]);
  // 15:00 now: ten hours ago was yesterday evening, so "today" skips it
  assert.deepEqual(filterTasks(all, { ...emptyFilters(), period: "today" }, NOW).some((t) => t.id === "d4"), false);
  assert.equal(filterTasks(all, { status: ["failed"], role: ["reviewer"], period: "today" }, NOW).length, 0);
});

test("filter bookkeeping: count, chips, removing one, stored values", () => {
  const f = { status: ["review" as const], role: ["reviewer" as const], period: "week" as const };
  assert.equal(activeCount(f), 3);
  assert.equal(activeCount(emptyFilters()), 0);
  const chips = filterChips(f);
  assert.deepEqual(chips.map((c) => `${c.group}: ${c.label}`), ["статус: на ревью", "роль: ревьюер", "период: неделя"]);
  assert.equal(removeChip(f, chips[2]!).period, "all");
  assert.deepEqual(removeChip(f, chips[0]!).status, []);
  assert.deepEqual(toggleIn(["a"], "b"), ["a", "b"]);
  assert.deepEqual(toggleIn(["a", "b"], "a"), ["b"]);
  assert.deepEqual(parseFilters({ status: ["review", "bogus"], role: "x", period: "year" }), { status: ["review"], role: [], period: "all" });
  assert.deepEqual(parseFilters(null), emptyFilters());
});

test("the empty filter result says which filters did it", () => {
  assert.equal(explainEmpty({ status: ["failed"], role: ["reviewer"], period: "today" }), "Упавших задач ревьюера сегодня не было. Можно расширить период или убрать фильтр.");
  assert.match(explainEmpty({ status: ["review", "merged"], role: [], period: "all" }), /^Таких задач не было\. Можно убрать часть фильтров\.$/);
});

test("wrong keyboard layout is fixed both ways, and left alone when it is not one", () => {
  assert.equal(fixLayout("куакуыр ещлут"), "refresh token");
  assert.equal(fixLayout("Куакуыр"), "Refresh");
  assert.equal(fixLayout("hello"), "руддщ");
  assert.equal(fixLayout("руддщ"), "hello");
  assert.equal(fixLayout("ghbdtn"), "привет");
  assert.equal(fixLayout("12345"), null);
  assert.equal(fixLayout("ref рефреш"), null);
  const q = parseQuery('#"куакуыр"');
  assert.equal(rebuildQuery(q, "refresh"), '#"refresh"');
  assert.equal(rebuildQuery(parseQuery("куакуыр ещлут"), "refresh token"), "refresh token");
  assert.equal(searchMessages(corpus, parseQuery(fixLayout("куакуыр ещлут")!), 5).total, 1);
});

test("the words around the results: plurals, the searched line, time, destination", () => {
  assert.deepEqual([1, 2, 5, 11, 21, 24].map((n) => plural(n, "задача", "задачи", "задач")), ["задача", "задачи", "задач", "задач", "задача", "задачи"]);
  assert.equal(searchedLine(corpus, ["tasks", "commands"]), "Искали в 5 задачах и 2 командах.");
  assert.equal(formatWhen(new Date(NOW - H).toISOString(), NOW), "14:00");
  assert.equal(formatWhen(new Date(NOW - 20 * H).toISOString(), NOW), "вчера");
  assert.equal(formatWhen(new Date(NOW - 40 * D).toISOString(), NOW).split(" ").length, 2);
  const msg = searchMessages(corpus, parseQuery("мьютексом"), 1).items[0]!;
  assert.equal(destination(msg, NOW), "Refresh токена › диалог › исполнитель, 11:00");
  const file = searchFiles(corpus, parseQuery("@refresh.rs"), 1).items[0]!;
  assert.equal(destination(file, NOW), "Refresh токена › изменения › src/auth/refresh.rs");
  assert.equal(destination(searchCommands(corpus, parseQuery("$cargo"), 1).items[0]!, NOW), "Refresh токена › терминал › cargo test auth::refresh");
});

test("recent items keep three, newest first, without repeats, and come back as plain rows", () => {
  let recent = pushRecent([], { kind: "task", id: "a1" });
  recent = pushRecent(recent, { kind: "file", id: "f1" });
  recent = pushRecent(recent, { kind: "task", id: "a1" });
  recent = pushRecent(recent, { kind: "command", id: "c1" });
  recent = pushRecent(recent, { kind: "message", id: "m1" });
  assert.deepEqual(recent.map((r) => r.id), ["m1", "c1", "a1"]);
  assert.equal(plainItem(corpus, { kind: "task", id: "gone" }), null);
  assert.deepEqual(plainItem(corpus, { kind: "file", id: "f1" })?.match, []);
});

test("the corpus of the open task comes from its turns: replies, commands, diff files", () => {
  const turns = [
    { id: "u1", role: "user", text: "сделай refresh" },
    {
      id: "a1", role: "agent", live: false, blocks: [
        { id: "b1", kind: "text", text: "принял", streaming: false },
        { id: "b2", kind: "delegation", agent: "worker", title: "w", brief: "", state: "idle", status: "done", startedAt: 0, seconds: 1, notes: [], blocks: [
          { id: "b3", kind: "terminal", command: "npm test", lines: [], status: "ok", seconds: 1.5, exitCode: 0, cwd: "." },
          { id: "b4", kind: "diff", branch: "task/x", files: [{ path: "src/a.ts", add: 2, del: 1, lines: [] }] },
        ] },
      ],
    },
  ] as unknown as Turn[];
  const seen = new Map<string, number>();
  const got = corpusFromTurns(turns, "t1", 1000, seen);
  assert.deepEqual(got.messages.map((m) => [m.author, m.anchor]), [["user", "u1"], ["orchestrator", "a1"]]);
  assert.deepEqual(got.commands.map((c) => [c.command, c.author, c.exitCode, c.durationMs]), [["npm test", "worker", 0, 1500]]);
  assert.deepEqual(got.files.map((f) => [f.path, f.anchor]), [["src/a.ts", "b4"]]);
  // a later call keeps the time a block was first seen
  assert.equal(corpusFromTurns(turns, "t1", 9000, seen).messages[0]?.at, 1000);
  assert.equal(findBlock(turns, "b4")?.kind, "diff");
  assert.equal(findBlock(turns, "b3")?.kind, "terminal");
  assert.equal(findBlock(turns, "nope"), null);
});

test("sort: by status in the order of the list, by time both ways, ties keep their order", () => {
  const all = corpus.tasks;
  const ids = (list: typeof all) => list.map((t) => t.id);
  const newest = sortTasks(all, { key: "period", dir: "desc" });
  assert.ok(newest.every((t, i) => i === 0 || newest[i - 1]!.createdAt >= t.createdAt));
  const byStatus = sortTasks(all, { key: "status", dir: "asc" });
  assert.ok(byStatus.every((t, i) => i === 0 || STATUSES.indexOf(byStatus[i - 1]!.status) <= STATUSES.indexOf(t.status)));
  assert.equal(all.length, byStatus.length);
});
