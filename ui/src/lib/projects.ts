// pure logic of the projects screens: shapes of the core's answers, the folder name of a project, what the
// "new project" dialog shows for what the core found in a folder, switcher filtering and keys.
// no ui and no calls here, scripts/projects.test.ts covers this file. texts follow docs/design/settings-projects/SPEC.md (screen B)

import type { FailureEnvelope } from "./types";

export const NAME_MAX = 120;
// the counter next to the name shows up late, it is not a constant reminder
export const COUNTER_FROM = 60;
export const FOLDER_MAX = 64;

// ---- what the core answers (docs/API_CONTRACT.md, "project") ---------------------------------------------

export interface Project {
  id: string;
  name: string;
  path: string;
  available: boolean;
  branch: string;
  last_opened_at: string;
}

export interface ProjectList {
  ok: true;
  projects: Project[];
  lastId: string;
  projectsDir: string;
  home: string;
  // where settings and the model of this user live: the core's own folder, not any project
  userRoot: string;
  gitFound: boolean;
  warning: string;
}

export type FolderState = "new" | "empty" | "not_empty" | "repo" | "no_permission" | "unavailable";

export interface Probe {
  ok: true;
  path: string;
  state: FolderState;
  exists: boolean;
  empty: boolean;
  fileCount: number;
  writable: boolean;
  isRepo: boolean;
  branch: string;
  commitCount: number;
  clean: boolean;
  gitFound: boolean;
  registered: string;
  error: string;
}

// a failed project command: the core's text is shown as it is, `code` picks the state of the dialog
export interface ProjectFailure extends FailureEnvelope {
  code?: string;
  canOpen?: boolean;
  needGit?: boolean;
  probe?: Probe;
}

export interface CreateStep {
  step: StepId;
  ok: boolean;
}

export type StepId = "mkdir" | "git_init" | "first_commit" | "open";

const str = (value: unknown, fallback = ""): string => (typeof value === "string" ? value : fallback);
const num = (value: unknown): number => (typeof value === "number" && Number.isFinite(value) ? value : 0);
const record = (value: unknown): Record<string, unknown> | null => (typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : null);

export function parseProject(value: unknown): Project | null {
  const row = record(value);
  if (!row || typeof row.id !== "string" || typeof row.path !== "string") return null;
  return {
    id: row.id,
    name: str(row.name) || row.path,
    path: row.path,
    available: row.available !== false,
    branch: str(row.branch),
    last_opened_at: str(row.last_opened_at),
  };
}

export function parseProjectList(payload: Record<string, unknown>): ProjectList | null {
  if (!Array.isArray(payload.projects)) return null;
  const projects = payload.projects.map(parseProject).filter((p): p is Project => p !== null);
  return {
    ok: true,
    projects,
    lastId: str(payload.last_id),
    projectsDir: str(payload.projects_dir),
    home: str(payload.home),
    userRoot: str(payload.user_root),
    gitFound: payload.git_found !== false,
    warning: str(payload.warning),
  };
}

const states = new Set<string>(["new", "empty", "not_empty", "repo", "no_permission", "unavailable"]);

export function parseProbe(value: unknown): Probe | null {
  const row = record(value);
  if (!row || typeof row.state !== "string" || !states.has(row.state)) return null;
  return {
    ok: true,
    path: str(row.path),
    state: row.state as FolderState,
    exists: row.exists === true,
    empty: row.empty !== false,
    fileCount: num(row.file_count),
    writable: row.writable !== false,
    isRepo: row.is_repo === true,
    branch: str(row.branch),
    commitCount: num(row.commit_count),
    clean: row.clean !== false,
    gitFound: row.git_found !== false,
    registered: str(row.registered),
    error: str(row.error),
  };
}

export function parseFailure(payload: { ok: boolean; [k: string]: unknown }): ProjectFailure {
  return {
    ok: false,
    error: str(payload.error, "ядро не объяснило причину"),
    code: str(payload.code) || undefined,
    canOpen: payload.can_open === true,
    needGit: payload.need_git === true,
    probe: parseProbe(payload.probe) ?? undefined,
  };
}

// one stdout line of create/open: a step event, the closing envelope, or noise (null)
export type StreamLine = { kind: "step"; step: CreateStep } | { kind: "result"; payload: { ok: boolean; [k: string]: unknown } };

const stepIds = new Set<string>(["mkdir", "git_init", "first_commit", "open"]);

export function parseStreamLine(line: string): StreamLine | null {
  const text = line.trim();
  if (!text.startsWith("{")) return null;
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return null;
  }
  const row = record(value);
  if (!row) return null;
  if (row.event === "step") return typeof row.step === "string" && stepIds.has(row.step) ? { kind: "step", step: { step: row.step as StepId, ok: row.ok !== false } } : null;
  if (typeof row.ok === "boolean") return { kind: "result", payload: row as { ok: boolean } };
  return null;
}

// ---- folder name and paths ---------------------------------------------------------------------------------

const FORBIDDEN = /[<>:"/\\|?*\u0000-\u001f]/g;
const RESERVED = new Set(["con", "prn", "aux", "nul", ...Array.from({ length: 9 }, (_, i) => `com${i + 1}`), ...Array.from({ length: 9 }, (_, i) => `lpt${i + 1}`)]);

// the same rule as the core (projects.folder_name): lower case, whitespace to "-", forbidden characters out, at most 64
export function folderName(name: string): { folder: string; truncated: boolean } {
  let text = name.normalize("NFC").trim().toLowerCase();
  text = text.replace(/\s+/g, "-").replace(FORBIDDEN, "").replace(/-{2,}/g, "-").replace(/^[ .-]+|[ .-]+$/g, "");
  const letters = Array.from(text);
  const truncated = letters.length > FOLDER_MAX;
  text = letters.slice(0, FOLDER_MAX).join("").replace(/[ .-]+$/, "");
  if (!text) text = "project";
  if (RESERVED.has(text.split(".")[0] ?? "")) text = `_${text}`;
  return { folder: text, truncated };
}

export function joinPath(dir: string, folder: string): string {
  const sep = dir.includes("\\") && !dir.includes("/") ? "\\" : "/";
  return `${dir.replace(/[\\/]+$/, "")}${sep}${folder}`;
}

// "~/IsoCode/x" for what lies under the home folder, the full path stays in title and for screen readers
export function tildePath(path: string, home: string): string {
  if (!home) return path;
  const clean = home.replace(/[\\/]+$/, "");
  if (path === clean) return "~";
  const next = path.charAt(clean.length);
  if (path.toLowerCase().startsWith(clean.toLowerCase()) && (next === "/" || next === "\\")) return `~/${path.slice(clean.length + 1).replace(/\\/g, "/")}`;
  return path;
}

export function baseName(path: string): string {
  const parts = path.replace(/[\\/]+$/, "").split(/[\\/]/);
  return parts[parts.length - 1] ?? path;
}

export function plural(n: number, one: string, few: string, many: string): string {
  const tail = n % 100;
  if (tail >= 11 && tail <= 14) return many;
  const last = n % 10;
  return last === 1 ? one : last >= 2 && last <= 4 ? few : many;
}

export const filesText = (n: number): string => `${n} ${plural(n, "файл", "файла", "файлов")}`;
export const commitsText = (n: number): string => `${n} ${plural(n, "коммит", "коммита", "коммитов")}`;

// ---- the "new project" dialog ------------------------------------------------------------------------------

export interface DialogInput {
  name: string;
  // true once the person typed a folder by hand: the default path then stops following the name
  folderPicked: boolean;
  probe: Probe | null;
  probing: boolean;
  initGit: boolean;
  // what the core knows about git on this machine; the probe carries it too, this one is the shared state
  gitFound: boolean;
  busy: boolean;
}

export interface DialogModel {
  mode: "create" | "open";
  title: string;
  subtitle: string;
  primary: string;
  tag: string;
  folderBad: boolean;
  folderError: string;
  repoNote: string;
  notEmpty: string;
  gitOption: "hidden" | "on" | "disabled";
  needGit: boolean;
  canSubmit: boolean;
  nameHint: string;
  counter: string;
  folderNote: string;
}

export function dialogModel(input: DialogInput): DialogModel {
  const { probe, probing, name } = input;
  const adopt = !!probe && (probe.state === "repo" || probe.state === "not_empty");
  const mode = adopt ? "open" : "create";
  const gitOk = input.gitFound && (probe?.gitFound ?? true);
  // a repository needs no git from us, everything else we make or open does
  const needGit = !gitOk && probe?.state !== "repo" && (probe?.state === "not_empty" || input.initGit);
  const broken = probe?.state === "no_permission" || probe?.state === "unavailable";
  const trimmed = name.trim();
  const folder = folderName(name);

  let tag = "проверяем…";
  if (probe && !probing) {
    if (probe.state === "new") tag = "новая папка, будет создана";
    else if (probe.state === "empty") tag = "пустая папка, подойдёт";
    else if (probe.state === "repo") tag = "существующая папка";
    else if (probe.state === "not_empty") tag = `${filesText(probe.fileCount)}, ${probe.isRepo ? "репозиторий без коммитов" : "git нет"}`;
    else tag = probe.exists ? "существующая папка" : "новая папка";
  }

  const repoNote = probe?.state === "repo"
    ? `В папке уже есть git-репозиторий: ветка ${probe.branch || "без имени"}, ${commitsText(probe.commitCount)}, ${probe.clean ? "рабочая копия чистая" : "есть несохранённые изменения"}.`
    : "";
  const notEmpty = probe?.state === "not_empty"
    ? probe.isRepo
      ? `В ней ${filesText(probe.fileCount)} и репозиторий без коммитов. Можно открыть её как проект: первым коммитом сохраним то, что есть. Файлы не трогаются.`
      : `В ней ${filesText(probe.fileCount)} и нет git. Можно открыть её как проект: создадим репозиторий и первым коммитом сохраним то, что есть. Файлы не трогаются.`
    : "";

  const counter = trimmed.length >= COUNTER_FROM || name.length >= COUNTER_FROM ? `${name.length} / ${NAME_MAX}` : "";
  const nameHint = mode === "open"
    ? "Взято из имени папки, можно поменять: папка не переименуется."
    : folder.truncated && !input.folderPicked
      ? "Имя папки укорочено до 64 символов."
      : "Буквы, цифры, пробел, «-» и «_». Из названия получится имя папки.";

  return {
    mode,
    title: mode === "open" ? "Открыть проект" : "Новый проект",
    subtitle: mode === "open" ? "Эта папка уже существует." : "Папка и git-репозиторий, где будут работать агенты.",
    primary: mode === "open" ? "Открыть проект" : "Создать проект",
    tag,
    folderBad: broken,
    folderError: broken ? probe!.error : "",
    repoNote,
    notEmpty,
    gitOption: mode === "open" ? "hidden" : !gitOk ? "disabled" : "on",
    needGit,
    canSubmit: !input.busy && !probing && !!probe && !broken && !needGit && trimmed.length > 0 && name.length <= NAME_MAX,
    nameHint,
    counter,
    folderNote: "",
  };
}

// the name of an opened folder comes from the folder until the person types their own
export const nameFromFolder = (path: string): string => baseName(path);

// ---- creation steps ------------------------------------------------------------------------------------------

export type StepState = "done" | "current" | "pending";

export interface StepRow {
  id: StepId;
  label: string;
  code: string;
  state: StepState;
}

// the rows of the "Создаём проект…" list: finished ones are named in the past tense, the next one spins
export function stepRows(done: StepId[], withGit: boolean): StepRow[] {
  const all: { id: StepId; doing: string; did: string; code: string }[] = [
    { id: "mkdir", doing: "Создаём папку", did: "Папка создана", code: "" },
    { id: "git_init", doing: "git init", did: "git init", code: "main" },
    { id: "first_commit", doing: "Первый коммит", did: "Первый коммит", code: "" },
    { id: "open", doing: "Открываем рабочее место", did: "Рабочее место открыто", code: "" },
  ];
  const wanted = all.filter((s) => withGit || (s.id !== "git_init" && s.id !== "first_commit"));
  const firstOpen = wanted.findIndex((s) => !done.includes(s.id));
  return wanted.map((s, i) => {
    const finished = done.includes(s.id);
    return { id: s.id, label: finished ? s.did : s.doing, code: s.code, state: finished ? "done" : i === firstOpen ? "current" : "pending" };
  });
}

// ---- failures --------------------------------------------------------------------------------------------------

// failures after which the folder is already there, so the text may promise that a retry picks it up
const LEAVES_FOLDER = new Set(["no_identity", "git_failed", "config_conflict"]);

export interface FailureView {
  title: string;
  text: string;
  leftFolder: boolean;
  identity: boolean;
}

export function failureView(failure: ProjectFailure, mode: "create" | "open"): FailureView {
  const code = failure.code ?? "";
  return {
    title: mode === "open" ? "Проект не открыт" : "Проект не создан",
    text: failure.error,
    leftFolder: LEAVES_FOLDER.has(code),
    identity: code === "no_identity",
  };
}

// ---- switcher and keys ---------------------------------------------------------------------------------------

export function filterProjects(list: Project[], query: string): Project[] {
  const q = query.trim().toLowerCase();
  if (!q) return list;
  return list.filter((p) => p.name.toLowerCase().includes(q) || p.path.toLowerCase().includes(q));
}

// arrows wrap around, an empty list has nothing to select (-1)
export function moveSelection(index: number, delta: number, length: number): number {
  if (length <= 0) return -1;
  if (index < 0) return delta > 0 ? 0 : length - 1;
  return (index + delta + length) % length;
}

// the project to open at start: the one remembered in this window, else the core's most recently opened, else the first
export function pickInitial(list: Project[], savedId: string, lastId: string): string {
  for (const id of [savedId, lastId]) if (id && list.some((p) => p.id === id)) return id;
  return list[0]?.id ?? "";
}

export interface KeyLike {
  key: string;
  code?: string;
  metaKey: boolean;
  ctrlKey: boolean;
  shiftKey: boolean;
  altKey: boolean;
}

const isKey = (e: KeyLike, letter: string) => e.key.toLowerCase() === letter || e.code === `Key${letter.toUpperCase()}`;

// cmd+shift+N / ctrl+shift+N
export const isNewProjectKey = (e: KeyLike): boolean => (e.metaKey || e.ctrlKey) && e.shiftKey && !e.altKey && isKey(e, "n");
// cmd+O / ctrl+O: the switcher with the search focused
export const isSwitcherKey = (e: KeyLike): boolean => (e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && isKey(e, "o");

// what a project's secondary line says: the branch, or why it cannot be opened
export function projectLine(p: Project): string {
  return p.available ? p.branch : "папка не найдена";
}
