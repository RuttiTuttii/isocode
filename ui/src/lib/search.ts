// search and filters of the workspace, pure logic: no svelte, no dom, no storage (npm run test:events runs the tests).
// design: docs/design/guest-search/SPEC.md. the core has no `search` or `task_list` call yet, so everything here
// works on a Corpus the workspace assembles from what it already holds (lib/searchCorpus.ts). the result shapes
// follow SearchItem from the spec, so a core-backed source can replace the local one without touching the views.

export type TaskStatus = "running" | "review" | "merged" | "failed";
export type TaskRole = "worker" | "reviewer";
export type Period = "today" | "week" | "all";
export type Author = "user" | "orchestrator" | "refiner" | "worker" | "reviewer";
export type GroupKind = "tasks" | "messages" | "files" | "commands";
export type ItemKind = "task" | "message" | "file" | "command";
export type Scope = "all" | GroupKind;
// [start, end) offsets into the text they belong to
export type Range = [number, number];

export const STATUSES: TaskStatus[] = ["running", "review", "merged", "failed"];
export const ROLES: TaskRole[] = ["worker", "reviewer"];
export const PERIODS: Period[] = ["today", "week", "all"];
export const GROUPS: GroupKind[] = ["tasks", "messages", "files", "commands"];

export const STATUS_LABEL: Record<TaskStatus, string> = { running: "в работе", review: "на ревью", merged: "влито", failed: "упало" };
export const ROLE_LABEL: Record<TaskRole, string> = { worker: "исполнитель", reviewer: "ревьюер" };
export const PERIOD_LABEL: Record<Period, string> = { today: "сегодня", week: "неделя", all: "всё время" };
export const AUTHOR_LABEL: Record<Author, string> = { user: "Ты", orchestrator: "Оркестратор", refiner: "Уточнитель", worker: "Исполнитель", reviewer: "Ревьюер" };
export const GROUP_LABEL: Record<GroupKind, string> = { tasks: "задачи", messages: "диалоги", files: "файлы из diff", commands: "команды" };
// how many items a group shows before its "show more" row
export const GROUP_LIMIT: Record<GroupKind, number> = { tasks: 3, messages: 3, files: 3, commands: 5 };

const DAY = 86_400_000;

// ---------------------------------------------------------------- data

export interface TaskEntry {
  id: string;
  title: string;
  branch: string;
  status: TaskStatus;
  // who works on it now
  role: TaskRole;
  createdAt: number;
  // the brief or spec text, searched too
  notes?: string;
}

export interface MessageEntry {
  id: string;
  taskId: string;
  author: Author;
  text: string;
  at: number;
  // what the workspace scrolls to (a turn id)
  anchor: string;
  view?: "dialog" | "review";
}

export interface FileEntry {
  id: string;
  taskId: string;
  path: string;
  add: number;
  del: number;
  at: number;
  anchor: string;
}

export interface CommandEntry {
  id: string;
  taskId: string;
  command: string;
  author: Author;
  exitCode: number | null;
  durationMs: number;
  at: number;
  anchor: string;
}

export interface Corpus {
  tasks: TaskEntry[];
  messages: MessageEntry[];
  files: FileEntry[];
  commands: CommandEntry[];
}

export interface SearchItem {
  id: string;
  kind: ItemKind;
  // task title, message text around the match, path or command
  title: string;
  // second line for a task: its branch, or the notes around the match
  snippet?: string;
  match: Range[];
  snippet_match: Range[];
  match_in: "title" | "snippet";
  task: { id: string; title: string; branch: string; status: TaskStatus };
  author?: Author;
  // ISO time
  at: string;
  diff?: { add: number; del: number };
  exit_code?: number | null;
  duration_ms?: number;
  target: { task_id: string; view: "dialog" | "changes" | "terminal" | "review"; anchor?: string };
}

export interface GroupResult {
  kind: GroupKind;
  total: number;
  items: SearchItem[];
}

export function emptyCorpus(): Corpus {
  return { tasks: [], messages: [], files: [], commands: [] };
}

// ---------------------------------------------------------------- filters

export interface Filters {
  status: TaskStatus[];
  role: TaskRole[];
  period: Period;
}

export function emptyFilters(): Filters {
  return { status: [], role: [], period: "all" };
}

export function activeCount(filters: Filters): number {
  return filters.status.length + filters.role.length + (filters.period !== "all" ? 1 : 0);
}

export function periodStart(period: Period, now: number): number {
  if (period === "all") return -Infinity;
  if (period === "week") return now - 7 * DAY;
  const day = new Date(now);
  day.setHours(0, 0, 0, 0);
  return day.getTime();
}

// statuses and roles are "any of", the three groups are "all of"
export function filterTasks(tasks: TaskEntry[], filters: Filters, now: number): TaskEntry[] {
  const from = periodStart(filters.period, now);
  return tasks.filter(
    (task) =>
      (!filters.status.length || filters.status.includes(task.status)) &&
      (!filters.role.length || filters.role.includes(task.role)) &&
      task.createdAt >= from,
  );
}

// the order of the list: by status (the order of STATUSES) or by creation time; ties keep the order they came in
export function sortTasks(tasks: TaskEntry[], sort: { key: "status" | "period"; dir: "asc" | "desc" }): TaskEntry[] {
  const sign = sort.dir === "asc" ? 1 : -1;
  const rank = (t: TaskEntry) => (sort.key === "status" ? STATUSES.indexOf(t.status) : t.createdAt);
  return tasks.map((t, i) => ({ t, i })).sort((a, b) => sign * (rank(a.t) - rank(b.t)) || a.i - b.i).map((x) => x.t);
}

export function toggleIn<T>(list: T[], value: T): T[] {
  return list.includes(value) ? list.filter((item) => item !== value) : [...list, value];
}

export interface FilterChip {
  key: "status" | "role" | "period";
  value: string;
  group: string;
  label: string;
}

export function filterChips(filters: Filters): FilterChip[] {
  return [
    ...filters.status.map((value): FilterChip => ({ key: "status", value, group: "статус", label: STATUS_LABEL[value] })),
    ...filters.role.map((value): FilterChip => ({ key: "role", value, group: "роль", label: ROLE_LABEL[value] })),
    ...(filters.period !== "all" ? [{ key: "period", value: filters.period, group: "период", label: PERIOD_LABEL[filters.period] } as FilterChip] : []),
  ];
}

export function removeChip(filters: Filters, chip: FilterChip): Filters {
  if (chip.key === "period") return { ...filters, period: "all" };
  if (chip.key === "status") return { ...filters, status: filters.status.filter((v) => v !== chip.value) };
  return { ...filters, role: filters.role.filter((v) => v !== chip.value) };
}

// stored filters come from localStorage: keep only what is valid
export function parseFilters(raw: unknown): Filters {
  const out = emptyFilters();
  if (typeof raw !== "object" || raw === null) return out;
  const data = raw as Record<string, unknown>;
  if (Array.isArray(data["status"])) out.status = STATUSES.filter((s) => (data["status"] as unknown[]).includes(s));
  if (Array.isArray(data["role"])) out.role = ROLES.filter((r) => (data["role"] as unknown[]).includes(r));
  if (PERIODS.includes(data["period"] as Period)) out.period = data["period"] as Period;
  return out;
}

const STATUS_NOUN: Record<TaskStatus, string> = { running: "Задач в работе", review: "Задач на ревью", merged: "Влитых задач", failed: "Упавших задач" };
const ROLE_GENITIVE: Record<TaskRole, string> = { worker: "исполнителя", reviewer: "ревьюера" };

// the sentence under "nothing matched" that says which filters did it
export function explainEmpty(filters: Filters): string {
  const head = filters.status.length === 1 && filters.status[0] ? STATUS_NOUN[filters.status[0]] : "Таких задач";
  const who = filters.role.length === 1 && filters.role[0] ? ` ${ROLE_GENITIVE[filters.role[0]]}` : "";
  // "Задач на ревью ревьюера" reads badly: the role goes after a noun phrase only
  const when = filters.period === "today" ? " сегодня" : filters.period === "week" ? " за неделю" : "";
  const hint = filters.period !== "all" ? "Можно расширить период или убрать фильтр." : "Можно убрать часть фильтров.";
  return `${head}${who}${when} не было. ${hint}`;
}

// ---------------------------------------------------------------- query

export interface ParsedQuery {
  raw: string;
  scope: Scope;
  exact: boolean;
  // the text without the prefix and the quotes
  text: string;
  terms: string[];
  empty: boolean;
}

const PREFIX_SCOPE: Record<string, Scope> = { "#": "tasks", "@": "files", $: "commands" };

// "#" tasks, "@" files from the diff, "$" terminal commands, "..." an exact phrase (in dialogs unless a prefix says otherwise)
export function parseQuery(raw: string): ParsedQuery {
  let rest = raw.trim();
  let scope: Scope = "all";
  const prefix = rest.charAt(0);
  if (PREFIX_SCOPE[prefix]) {
    scope = PREFIX_SCOPE[prefix] as Scope;
    rest = rest.slice(1).trim();
  }
  let exact = false;
  if (rest.startsWith('"') || rest.startsWith("«")) {
    exact = true;
    const close = rest.charAt(0) === '"' ? '"' : "»";
    const end = rest.indexOf(close, 1);
    rest = (end === -1 ? rest.slice(1) : rest.slice(1, end)).trim();
  }
  const terms = exact ? (rest ? [rest.replace(/\s+/g, " ")] : []) : rest.split(/\s+/).filter(Boolean);
  if (exact && scope === "all") scope = "messages";
  return { raw, scope, exact, text: rest, terms, empty: terms.length === 0 };
}

export function groupsFor(scope: Scope): GroupKind[] {
  return scope === "all" ? GROUPS : [scope];
}

// the same query with other words: the prefix and the quotes stay
export function rebuildQuery(query: ParsedQuery, text: string): string {
  const lead = query.raw.trimStart().charAt(0);
  const prefix = PREFIX_SCOPE[lead] ? lead : "";
  return `${prefix}${query.exact ? `"${text}"` : text}`;
}

// ---------------------------------------------------------------- matching

// lower case that never changes the length of the text, so ranges stay valid; "ё" is "е" for search
export function fold(text: string): string {
  return text.replace(/[\s\S]/g, (ch) => {
    const lower = ch.toLowerCase();
    if (lower.length !== 1) return ch;
    return lower === "ё" ? "е" : lower;
  });
}

const WORD = /[\p{L}\p{N}]/u;

function isWordAt(text: string, index: number): boolean {
  return index >= 0 && index < text.length && WORD.test(text.charAt(index));
}

export function mergeRanges(ranges: Range[]): Range[] {
  const sorted = [...ranges].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const out: Range[] = [];
  for (const [start, end] of sorted) {
    const last = out[out.length - 1];
    if (last && start <= last[1]) last[1] = Math.max(last[1], end);
    else out.push([start, end]);
  }
  return out;
}

export interface MatchResult {
  ranges: Range[];
  // terms found as a whole word, for ranking
  words: number;
}

// every term must be present (AND); returns null when one is missing
export function matchTerms(text: string, terms: string[]): MatchResult | null {
  if (!terms.length) return null;
  const hay = fold(text);
  const ranges: Range[] = [];
  let words = 0;
  for (const term of terms) {
    const needle = fold(term);
    if (!needle) continue;
    let from = 0;
    let found = false;
    let whole = false;
    for (;;) {
      const at = hay.indexOf(needle, from);
      if (at === -1) break;
      found = true;
      const end = at + needle.length;
      ranges.push([at, end]);
      if (!isWordAt(hay, at - 1) && !isWordAt(hay, end)) whole = true;
      from = end;
    }
    if (!found) return null;
    if (whole) words += 1;
  }
  return { ranges: mergeRanges(ranges), words };
}

export interface Segment {
  text: string;
  hit: boolean;
}

// splits text[from, to) at the match ranges, the view renders the hits as <mark>; html from outside is never involved
export function highlight(text: string, ranges: Range[], from = 0, to = text.length): Segment[] {
  const out: Segment[] = [];
  let at = from;
  for (const [start, end] of ranges) {
    const s = Math.max(start, from);
    const e = Math.min(end, to);
    if (e <= s || e <= at) continue;
    const begin = Math.max(s, at);
    if (begin > at) out.push({ text: text.slice(at, begin), hit: false });
    out.push({ text: text.slice(begin, e), hit: true });
    at = e;
  }
  if (at < to) out.push({ text: text.slice(at, to), hit: false });
  return out;
}

// a long text cut around the first match, with "…" where it was cut; ranges move with it
export function windowAround(text: string, ranges: Range[], max = 120, lead = 36): { text: string; ranges: Range[] } {
  if (text.length <= max) return { text, ranges };
  const first = ranges[0]?.[0] ?? 0;
  let start = Math.max(0, first - lead);
  // begin on a word, not in the middle of one
  if (start > 0) {
    const space = text.indexOf(" ", start);
    if (space !== -1 && space < first) start = space + 1;
  }
  const end = Math.min(text.length, start + max);
  const head = start > 0 ? "…" : "";
  const tail = end < text.length ? "…" : "";
  const shifted = ranges
    .filter(([s, e]) => e > start && s < end)
    .map(([s, e]): Range => [Math.max(s, start) - start + head.length, Math.min(e, end) - start + head.length]);
  return { text: head + text.slice(start, end) + tail, ranges: shifted };
}

export function splitPath(path: string): { dir: string; name: string } {
  const cut = path.lastIndexOf("/");
  return cut === -1 ? { dir: "", name: path } : { dir: path.slice(0, cut + 1), name: path.slice(cut + 1) };
}

// ---------------------------------------------------------------- layout fix

const LAYOUT_RU = "йцукенгшщзхъфывапролджэячсмитьбюё";
const LAYOUT_EN = "qwertyuiop[]asdfghjkl;'zxcvbnm,.`";

const toLatin = new Map<string, string>();
const toCyrillic = new Map<string, string>();
for (let i = 0; i < LAYOUT_RU.length; i += 1) {
  toLatin.set(LAYOUT_RU.charAt(i), LAYOUT_EN.charAt(i));
  toCyrillic.set(LAYOUT_EN.charAt(i), LAYOUT_RU.charAt(i));
}

// "куакуыр ещлут" -> "refresh token" and back. null when the text is not typed in the wrong layout at all
export function fixLayout(text: string): string | null {
  const cyr = /[а-яё]/i.test(text);
  const lat = /[a-z]/i.test(text);
  if (cyr === lat) return null;
  const map = cyr ? toLatin : toCyrillic;
  const fixed = text.replace(/[\s\S]/g, (ch) => {
    const lower = ch.toLowerCase();
    const mapped = map.get(lower);
    if (mapped === undefined) return ch;
    return ch === lower ? mapped : mapped.toUpperCase();
  });
  return fixed === text ? null : fixed;
}

// ---------------------------------------------------------------- search

interface Scored {
  item: SearchItem;
  score: number;
  at: number;
}

function taskRef(entry: TaskEntry | undefined, id: string): SearchItem["task"] {
  return entry
    ? { id: entry.id, title: entry.title, branch: entry.branch, status: entry.status }
    : { id, title: "Диалог", branch: "", status: "running" };
}

const iso = (ms: number) => new Date(ms).toISOString();

function finish(scored: Scored[], limit: number): { total: number; items: SearchItem[] } {
  // an exact word beats a part of a word, then the fresher one wins; sort is stable, so ties keep the corpus order
  scored.sort((a, b) => b.score - a.score || b.at - a.at);
  return { total: scored.length, items: scored.slice(0, limit).map((s) => s.item) };
}

export function searchTasks(corpus: Corpus, query: ParsedQuery, limit: number): GroupResult {
  const scored: Scored[] = [];
  for (const task of corpus.tasks) {
    const inTitle = matchTerms(task.title, query.terms);
    const inBranch = matchTerms(task.branch, query.terms);
    // the terms may be spread over the title, the branch and the notes
    const all = matchTerms(`${task.title}\n${task.branch}\n${task.notes ?? ""}`, query.terms);
    if (!all) continue;
    const inNotes = task.notes ? matchTerms(task.notes, query.terms) : null;
    let snippet: string | undefined;
    let snippetMatch: Range[] = [];
    if (!inTitle && inBranch) {
      snippet = task.branch;
      snippetMatch = inBranch.ranges;
    } else if (!inTitle && inNotes) {
      const cut = windowAround(task.notes ?? "", inNotes.ranges, 90, 24);
      snippet = cut.text;
      snippetMatch = cut.ranges;
    } else {
      snippet = task.branch;
      snippetMatch = inBranch?.ranges ?? [];
    }
    scored.push({
      item: {
        id: task.id,
        kind: "task",
        title: task.title,
        snippet,
        match: inTitle?.ranges ?? [],
        snippet_match: snippetMatch,
        match_in: inTitle ? "title" : "snippet",
        task: taskRef(task, task.id),
        at: iso(task.createdAt),
        target: { task_id: task.id, view: "dialog" },
      },
      score: (inTitle ? 4 + inTitle.words * 2 : inBranch ? 2 + inBranch.words : 0) + all.words,
      at: task.createdAt,
    });
  }
  return { kind: "tasks", ...finish(scored, limit) };
}

export function searchMessages(corpus: Corpus, query: ParsedQuery, limit: number): GroupResult {
  const byTask = new Map(corpus.tasks.map((t) => [t.id, t]));
  const scored: Scored[] = [];
  for (const message of corpus.messages) {
    const flat = message.text.replace(/\s+/g, " ").trim();
    const hit = matchTerms(flat, query.terms);
    if (!hit) continue;
    const cut = windowAround(flat, hit.ranges, 120, 36);
    scored.push({
      item: {
        id: message.id,
        kind: "message",
        title: cut.text,
        match: cut.ranges,
        snippet_match: [],
        match_in: "title",
        task: taskRef(byTask.get(message.taskId), message.taskId),
        author: message.author,
        at: iso(message.at),
        target: { task_id: message.taskId, view: message.view ?? "dialog", anchor: message.anchor },
      },
      score: hit.words,
      at: message.at,
    });
  }
  return { kind: "messages", ...finish(scored, limit) };
}

export function searchFiles(corpus: Corpus, query: ParsedQuery, limit: number): GroupResult {
  const byTask = new Map(corpus.tasks.map((t) => [t.id, t]));
  const scored: Scored[] = [];
  for (const file of corpus.files) {
    const hit = matchTerms(file.path, query.terms);
    if (!hit) continue;
    // a hit in the file name outranks a hit in a directory
    const name = splitPath(file.path).name;
    const inName = matchTerms(name, query.terms);
    scored.push({
      item: {
        id: file.id,
        kind: "file",
        title: file.path,
        match: hit.ranges,
        snippet_match: [],
        match_in: "title",
        task: taskRef(byTask.get(file.taskId), file.taskId),
        at: iso(file.at),
        diff: { add: file.add, del: file.del },
        target: { task_id: file.taskId, view: "changes", anchor: file.anchor },
      },
      score: hit.words + (inName ? 1 : 0),
      at: file.at,
    });
  }
  return { kind: "files", ...finish(scored, limit) };
}

export function searchCommands(corpus: Corpus, query: ParsedQuery, limit: number): GroupResult {
  const byTask = new Map(corpus.tasks.map((t) => [t.id, t]));
  const scored: Scored[] = [];
  for (const command of corpus.commands) {
    const hit = matchTerms(command.command, query.terms);
    if (!hit) continue;
    const cut = windowAround(command.command, hit.ranges, 140, 40);
    scored.push({
      item: {
        id: command.id,
        kind: "command",
        title: cut.text,
        match: cut.ranges,
        snippet_match: [],
        match_in: "title",
        task: taskRef(byTask.get(command.taskId), command.taskId),
        author: command.author,
        at: iso(command.at),
        exit_code: command.exitCode,
        duration_ms: command.durationMs,
        target: { task_id: command.taskId, view: "terminal", anchor: command.anchor },
      },
      score: hit.words,
      at: command.at,
    });
  }
  return { kind: "commands", ...finish(scored, limit) };
}

export function searchGroup(kind: GroupKind, corpus: Corpus, query: ParsedQuery, limit: number): GroupResult {
  if (query.empty) return { kind, total: 0, items: [] };
  switch (kind) {
    case "tasks":
      return searchTasks(corpus, query, limit);
    case "messages":
      return searchMessages(corpus, query, limit);
    case "files":
      return searchFiles(corpus, query, limit);
    case "commands":
      return searchCommands(corpus, query, limit);
  }
}

// ---------------------------------------------------------------- recent items

export interface ItemRef {
  kind: ItemKind;
  id: string;
}

const KIND_GROUP: Record<ItemKind, GroupKind> = { task: "tasks", message: "messages", file: "files", command: "commands" };
export const groupOf = (kind: ItemKind): GroupKind => KIND_GROUP[kind];

// an item with no match, for the "recent" list of an empty query
export function plainItem(corpus: Corpus, ref: ItemRef): SearchItem | null {
  const byTask = new Map(corpus.tasks.map((t) => [t.id, t]));
  switch (ref.kind) {
    case "task": {
      const task = byTask.get(ref.id);
      if (!task) return null;
      return {
        id: task.id, kind: "task", title: task.title, snippet: task.branch, match: [], snippet_match: [], match_in: "title",
        task: taskRef(task, task.id), at: iso(task.createdAt), target: { task_id: task.id, view: "dialog" },
      };
    }
    case "message": {
      const message = corpus.messages.find((m) => m.id === ref.id);
      if (!message) return null;
      return plainMessage(corpus, message);
    }
    case "file": {
      const file = corpus.files.find((f) => f.id === ref.id);
      if (!file) return null;
      return {
        id: file.id, kind: "file", title: file.path, match: [], snippet_match: [], match_in: "title", task: taskRef(byTask.get(file.taskId), file.taskId),
        at: iso(file.at), diff: { add: file.add, del: file.del }, target: { task_id: file.taskId, view: "changes", anchor: file.anchor },
      };
    }
    case "command": {
      const command = corpus.commands.find((c) => c.id === ref.id);
      if (!command) return null;
      return {
        id: command.id, kind: "command", title: command.command, match: [], snippet_match: [], match_in: "title", task: taskRef(byTask.get(command.taskId), command.taskId),
        author: command.author, at: iso(command.at), exit_code: command.exitCode, duration_ms: command.durationMs,
        target: { task_id: command.taskId, view: "terminal", anchor: command.anchor },
      };
    }
  }
}

function plainMessage(corpus: Corpus, message: MessageEntry): SearchItem {
  const byTask = new Map(corpus.tasks.map((t) => [t.id, t]));
  const flat = message.text.replace(/\s+/g, " ").trim();
  const cut = windowAround(flat, [], 120, 0);
  return {
    id: message.id, kind: "message", title: cut.text, match: [], snippet_match: [], match_in: "title", task: taskRef(byTask.get(message.taskId), message.taskId),
    author: message.author, at: iso(message.at), target: { task_id: message.taskId, view: message.view ?? "dialog", anchor: message.anchor },
  };
}

// no history yet: the newest task, file and command stand in for it
export function latestRefs(corpus: Corpus): ItemRef[] {
  const newest = <T extends { at: number }>(list: T[]) => list.reduce<T | undefined>((a, b) => (!a || b.at > a.at ? b : a), undefined);
  const task = [...corpus.tasks].sort((a, b) => b.createdAt - a.createdAt)[0];
  const file = newest(corpus.files);
  const command = newest(corpus.commands);
  return [
    ...(task ? [{ kind: "task", id: task.id } as ItemRef] : []),
    ...(file ? [{ kind: "file", id: file.id } as ItemRef] : []),
    ...(command ? [{ kind: "command", id: command.id } as ItemRef] : []),
  ];
}

export function pushRecent(refs: ItemRef[], ref: ItemRef, max = 3): ItemRef[] {
  return [ref, ...refs.filter((r) => !(r.kind === ref.kind && r.id === ref.id))].slice(0, max);
}

export function parseRecent(raw: unknown): ItemRef[] {
  if (!Array.isArray(raw)) return [];
  const kinds: ItemKind[] = ["task", "message", "file", "command"];
  return raw.flatMap((entry): ItemRef[] => {
    if (typeof entry !== "object" || entry === null) return [];
    const { kind, id } = entry as Record<string, unknown>;
    return kinds.includes(kind as ItemKind) && typeof id === "string" ? [{ kind: kind as ItemKind, id }] : [];
  });
}

// ---------------------------------------------------------------- words for the view

export function plural(n: number, one: string, few: string, many: string): string {
  const mod100 = n % 100;
  const mod10 = n % 10;
  if (mod100 >= 11 && mod100 <= 14) return many;
  if (mod10 === 1) return one;
  if (mod10 >= 2 && mod10 <= 4) return few;
  return many;
}

// "Показать ещё 37 команд"
const MORE_WORD: Record<GroupKind, [string, string, string]> = {
  tasks: ["задачу", "задачи", "задач"],
  messages: ["реплику", "реплики", "реплик"],
  files: ["файл", "файла", "файлов"],
  commands: ["команду", "команды", "команд"],
};
export function moreLabel(kind: GroupKind, rest: number): string {
  const [one, few, many] = MORE_WORD[kind];
  return `Показать ещё ${rest} ${plural(rest, one, few, many)}`;
}

const SEARCHED_WORD: Record<GroupKind, [string, string, string]> = {
  tasks: ["задаче", "задачах", "задачах"],
  messages: ["реплике", "репликах", "репликах"],
  files: ["файле из diff", "файлах из diff", "файлах из diff"],
  commands: ["команде", "командах", "командах"],
};
// "Искали в 24 задачах, 1 318 репликах, ..."
export function searchedLine(corpus: Corpus, kinds: GroupKind[]): string {
  const counts: Record<GroupKind, number> = { tasks: corpus.tasks.length, messages: corpus.messages.length, files: corpus.files.length, commands: corpus.commands.length };
  const parts = kinds.map((kind) => {
    const [one, few, many] = SEARCHED_WORD[kind];
    const n = counts[kind];
    return `${n.toLocaleString("ru-RU")} ${plural(n, one, few, many)}`;
  });
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} и ${parts[parts.length - 1]}` : (parts[0] ?? "");
  return `Искали в ${list}.`;
}

const WEEKDAY = ["вс", "пн", "вт", "ср", "чт", "пт", "сб"];
const MONTH = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
const two = (n: number) => String(n).padStart(2, "0");

// today: the clock, yesterday: the word, this week: the weekday, older: the date
export function formatWhen(iso: string, now: number): string {
  const date = new Date(iso);
  const t = date.getTime();
  if (Number.isNaN(t)) return "";
  const startToday = periodStart("today", now);
  if (t >= startToday) return `${two(date.getHours())}:${two(date.getMinutes())}`;
  if (t >= startToday - DAY) return "вчера";
  if (t >= startToday - 6 * DAY) return WEEKDAY[date.getDay()] ?? "";
  return `${date.getDate()} ${MONTH[date.getMonth()] ?? ""}`;
}

export function formatDuration(ms: number): string {
  if (ms < 100) return "< 0.1 с";
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} с`;
  const min = Math.floor(ms / 60_000);
  const sec = Math.round((ms % 60_000) / 1000);
  return sec ? `${min} мин ${sec} с` : `${min} мин`;
}

const SHORT = 56;
const short = (text: string) => (text.length > SHORT ? `${text.slice(0, SHORT - 1)}…` : text);

// the footer of the palette: where Enter takes you
export function destination(item: SearchItem, now: number): string {
  const task = short(item.task.title);
  const when = formatWhen(item.at, now);
  switch (item.kind) {
    case "task":
      return `${task} › диалог`;
    case "message":
      return item.target.view === "review" ? `${task} › вердикт ревью` : `${task} › диалог › ${item.author === "user" ? "твоя реплика" : (AUTHOR_LABEL[item.author ?? "orchestrator"] ?? "").toLowerCase()}, ${when}`;
    case "file":
      return `${task} › изменения › ${item.title}`;
    case "command":
      return `${task} › терминал › ${short(item.title.replace(/^…|…$/g, ""))}`;
  }
}
