// pure logic of the projects screens and the parsing of the core's answers (npm run test:events runs this too)
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  dialogModel, failureView, filesText, filterProjects, folderName, isNewProjectKey, isSwitcherKey, joinPath, moveSelection, nameFromFolder,
  parseFailure, parseProbe, parseProject, parseProjectList, parseStreamLine, pickInitial, plural, projectLine, stepRows, tildePath,
  type DialogInput, type Probe, type Project,
} from "../src/lib/projects.ts";

// the same vectors as FOLDER_VECTORS in tests/test_projects.py: the folder name is computed in the core and here
const vectors: [string, string, boolean][] = [
  ["landing-page", "landing-page", false],
  ["Landing Page", "landing-page", false],
  ["  Мой  Проект  ", "мой-проект", false],
  ['a<b>c:d"e/f\\g|h?i*j', "abcdefghij", false],
  ["v2.0.", "v2.0", false],
  ["...", "project", false],
  ["CON", "_con", false],
  ["nul.txt", "_nul.txt", false],
  ["a".repeat(70), "a".repeat(64), true],
  ["Внутренний сервис платежей и выставления счетов для партнёров (вторая версия)", "внутренний-сервис-платежей-и-выставления-счетов-для-партнёров-(в", true],
  ["a - b", "a-b", false],
];

test("the folder name follows the core's rule on every shared vector", () => {
  for (const [name, folder, truncated] of vectors) assert.deepEqual(folderName(name), { folder, truncated }, name);
});

test("paths join with the separator of their directory and shorten under the home folder", () => {
  assert.equal(joinPath("/home/a/IsoCode", "x"), "/home/a/IsoCode/x");
  assert.equal(joinPath("C:\\Users\\a\\IsoCode\\", "x"), "C:\\Users\\a\\IsoCode\\x");
  assert.equal(tildePath("/home/a/IsoCode/x", "/home/a"), "~/IsoCode/x");
  assert.equal(tildePath("C:\\Users\\a\\IsoCode\\x", "C:\\Users\\a"), "~/IsoCode/x");
  assert.equal(tildePath("/home/ab/x", "/home/a"), "/home/ab/x");
  assert.equal(tildePath("/home/a", "/home/a"), "~");
  assert.equal(tildePath("/etc/x", ""), "/etc/x");
  assert.equal(nameFromFolder("~/code/northwind-portal/"), "northwind-portal");
});

test("russian plurals for files and commits", () => {
  assert.deepEqual([1, 2, 5, 11, 12, 21, 37, 214].map((n) => filesText(n)), ["1 файл", "2 файла", "5 файлов", "11 файлов", "12 файлов", "21 файл", "37 файлов", "214 файлов"]);
  assert.equal(plural(3, "коммит", "коммита", "коммитов"), "коммита");
});

const probe = (patch: Partial<Probe> = {}): Probe => ({
  path: "/p", state: "new", exists: false, empty: true, fileCount: 0, writable: true, isRepo: false, branch: "", commitCount: 0, clean: true,
  gitFound: true, registered: "", error: "", ...patch,
});
const input = (patch: Partial<DialogInput> = {}): DialogInput => ({
  name: "landing-page", folderPicked: false, probe: probe(), probing: false, initGit: true, gitFound: true, busy: false, ...patch,
});

test("a new folder: create, git on, everything allowed", () => {
  const m = dialogModel(input());
  assert.equal(m.mode, "create");
  assert.equal(m.title, "Новый проект");
  assert.equal(m.primary, "Создать проект");
  assert.equal(m.tag, "новая папка, будет создана");
  assert.equal(m.gitOption, "on");
  assert.equal(m.canSubmit, true);
  assert.equal(m.nameHint, "Буквы, цифры, пробел, «-» и «_». Из названия получится имя папки.");
});

test("a folder with files and no git is offered as an opening, with the count and the promise", () => {
  const m = dialogModel(input({ probe: probe({ state: "not_empty", exists: true, empty: false, fileCount: 37 }) }));
  assert.equal(m.mode, "open");
  assert.equal(m.title, "Открыть проект");
  assert.equal(m.primary, "Открыть проект");
  assert.equal(m.subtitle, "Эта папка уже существует.");
  assert.equal(m.tag, "37 файлов, git нет");
  assert.equal(m.notEmpty, "В ней 37 файлов и нет git. Можно открыть её как проект: создадим репозиторий и первым коммитом сохраним то, что есть. Файлы не трогаются.");
  assert.equal(m.gitOption, "hidden");
  assert.equal(m.canSubmit, true);
});

test("a repository is opened as it is and described in numbers", () => {
  const m = dialogModel(input({ probe: probe({ state: "repo", exists: true, empty: false, isRepo: true, branch: "main", commitCount: 214 }) }));
  assert.equal(m.mode, "open");
  assert.equal(m.repoNote, "В папке уже есть git-репозиторий: ветка main, 214 коммитов, рабочая копия чистая.");
  assert.equal(m.nameHint, "Взято из имени папки, можно поменять: папка не переименуется.");
  assert.match(dialogModel(input({ probe: probe({ state: "repo", isRepo: true, branch: "x", commitCount: 1, clean: false }) })).repoNote, /1 коммит, есть несохранённые изменения/);
});

test("no write rights and unavailable folders block the button and say why", () => {
  const error = "Нет прав на запись в C:\\Program Files. Выберите папку в своём профиле, например ~/IsoCode.";
  const m = dialogModel(input({ probe: probe({ state: "no_permission", writable: false, error }) }));
  assert.equal(m.folderBad, true);
  assert.equal(m.folderError, error);
  assert.equal(m.canSubmit, false);
  assert.equal(dialogModel(input({ probe: probe({ state: "unavailable", error: "Папка недоступна" }) })).canSubmit, false);
});

test("without git the dialog blocks creation and offers the download; a repository does not need git from us", () => {
  const m = dialogModel(input({ gitFound: false, probe: probe({ gitFound: false }) }));
  assert.equal(m.needGit, true);
  assert.equal(m.gitOption, "disabled");
  assert.equal(m.canSubmit, false);
  // once git arrives the button turns on by itself
  assert.equal(dialogModel(input({ gitFound: true, probe: probe({ gitFound: true }) })).canSubmit, true);
  assert.equal(dialogModel(input({ gitFound: false, probe: probe({ state: "repo", isRepo: true, gitFound: false, commitCount: 3 }) })).needGit, false);
  assert.equal(dialogModel(input({ gitFound: false, initGit: false, probe: probe({ gitFound: false }) })).needGit, false);
  assert.equal(dialogModel(input({ gitFound: false, probe: probe({ state: "not_empty", gitFound: false, fileCount: 2 }) })).needGit, true);
});

test("name rules: empty and over-long names cannot be submitted, the counter shows up after 60", () => {
  assert.equal(dialogModel(input({ name: "   " })).canSubmit, false);
  assert.equal(dialogModel(input({ name: "x".repeat(121) })).canSubmit, false);
  assert.equal(dialogModel(input({ name: "x".repeat(120) })).canSubmit, true);
  assert.equal(dialogModel(input({ name: "x".repeat(59) })).counter, "");
  assert.equal(dialogModel(input({ name: "x".repeat(78) })).counter, "78 / 120");
  assert.equal(dialogModel(input({ name: "x".repeat(78) })).nameHint, "Имя папки укорочено до 64 символов.");
  assert.equal(dialogModel(input({ name: "x".repeat(78), folderPicked: true })).nameHint, "Буквы, цифры, пробел, «-» и «_». Из названия получится имя папки.");
});

test("while the folder is being checked or the call runs the button stays off", () => {
  assert.equal(dialogModel(input({ probing: true })).canSubmit, false);
  assert.equal(dialogModel(input({ probing: true })).tag, "проверяем…");
  assert.equal(dialogModel(input({ busy: true })).canSubmit, false);
  assert.equal(dialogModel(input({ probe: null })).canSubmit, false);
});

test("creation steps: finished ones in the past tense, the next one current, the rest waiting", () => {
  assert.deepEqual(stepRows(["mkdir", "git_init"], true).map((s) => [s.id, s.state, s.label]), [
    ["mkdir", "done", "Папка создана"], ["git_init", "done", "git init"], ["first_commit", "current", "Первый коммит"], ["open", "pending", "Открываем рабочее место"],
  ]);
  assert.equal(stepRows([], true)[0]?.label, "Создаём папку");
  assert.deepEqual(stepRows(["mkdir"], false).map((s) => s.id), ["mkdir", "open"]);
  assert.equal(stepRows(["mkdir", "git_init", "first_commit", "open"], true).every((s) => s.state === "done"), true);
  assert.equal(stepRows(["mkdir", "git_init"], true)[1]?.code, "main");
});

test("failures keep the core's text and only promise the folder when it is really left behind", () => {
  const identity = failureView({ ok: false, error: "git commit: Author identity unknown", code: "no_identity" }, "create");
  assert.deepEqual(identity, { title: "Проект не создан", text: "git commit: Author identity unknown", leftFolder: true, identity: true });
  assert.equal(failureView({ ok: false, error: "x", code: "no_permission" }, "open").title, "Проект не открыт");
  assert.equal(failureView({ ok: false, error: "x", code: "no_permission" }, "open").leftFolder, false);
  assert.equal(failureView({ ok: false, error: "x" }, "create").identity, false);
});

test("the core's answers are read defensively", () => {
  const list = parseProjectList({ ok: true, projects: [{ id: "a", name: "A", path: "/a", available: true, branch: "main", last_opened_at: "t" }, { nope: 1 }, { id: "b", path: "/b", available: false }], last_id: "a", projects_dir: "/h/IsoCode", home: "/h", user_root: "/h/.harness", git_found: false });
  assert.equal(list?.projects.length, 2);
  assert.equal(list?.projects[1]?.name, "/b");
  assert.equal(list?.projects[1]?.available, false);
  assert.equal(list?.gitFound, false);
  assert.equal(list?.userRoot, "/h/.harness");
  assert.equal(parseProjectList({ ok: true }), null);
  assert.equal(parseProject({ id: 1 }), null);
  assert.equal(parseProbe({ state: "weird" }), null);
  assert.equal(parseProbe({ state: "repo", file_count: 3, is_repo: true, branch: "main", commit_count: 214, clean: true, git_found: true })?.commitCount, 214);
  const failure = parseFailure({ ok: false, error: "В папке уже есть git-репозиторий.", code: "is_repo", can_open: true, probe: { state: "repo", is_repo: true } });
  assert.equal(failure.canOpen, true);
  assert.equal(failure.probe?.state, "repo");
  assert.equal(parseFailure({ ok: false, error: "", code: "need_git", need_git: true }).needGit, true);
});

test("stream lines: step events and the closing envelope, noise is skipped", () => {
  assert.deepEqual(parseStreamLine('{"event":"step","step":"git_init","ok":true}'), { kind: "step", step: { step: "git_init", ok: true } });
  assert.equal(parseStreamLine('{"event":"step","step":"dance","ok":true}'), null);
  assert.equal(parseStreamLine("warning: something"), null);
  assert.equal(parseStreamLine("{broken"), null);
  assert.deepEqual(parseStreamLine('{"ok":true,"project":{"id":"a"}}'), { kind: "result", payload: { ok: true, project: { id: "a" } } });
});

const project = (id: string, name: string, path: string, available = true): Project => ({ id, name, path, available, branch: "main", last_opened_at: "" });

test("the switcher filters by name and path, ignoring case, and arrows wrap", () => {
  const list = [project("1", "isocode", "~/code/isocode"), project("2", "Billing", "D:\\work\\Northwind"), project("3", "landing", "~/IsoCode/landing", false)];
  assert.deepEqual(filterProjects(list, "  BILL ").map((p) => p.id), ["2"]);
  assert.deepEqual(filterProjects(list, "isocode").map((p) => p.id), ["1", "3"]);
  assert.equal(filterProjects(list, "").length, 3);
  assert.equal(moveSelection(2, 1, 3), 0);
  assert.equal(moveSelection(0, -1, 3), 2);
  assert.equal(moveSelection(-1, 1, 3), 0);
  assert.equal(moveSelection(-1, -1, 3), 2);
  assert.equal(moveSelection(0, 1, 0), -1);
  assert.equal(projectLine(list[2]!), "папка не найдена");
  assert.equal(projectLine(list[0]!), "main");
});

test("the project to open at start: remembered, else last opened by the core, else the first", () => {
  const list = [project("1", "a", "/a"), project("2", "b", "/b")];
  assert.equal(pickInitial(list, "2", "1"), "2");
  assert.equal(pickInitial(list, "gone", "2"), "2");
  assert.equal(pickInitial(list, "", ""), "1");
  assert.equal(pickInitial([], "2", "1"), "");
});

test("shortcuts: new project is cmd/ctrl+shift+N, the switcher cmd/ctrl+O", () => {
  const base = { key: "", metaKey: false, ctrlKey: false, shiftKey: false, altKey: false };
  assert.equal(isNewProjectKey({ ...base, key: "N", metaKey: true, shiftKey: true }), true);
  assert.equal(isNewProjectKey({ ...base, key: "n", ctrlKey: true, shiftKey: true }), true);
  assert.equal(isNewProjectKey({ ...base, key: "n", ctrlKey: true }), false);
  assert.equal(isNewProjectKey({ ...base, key: "Т", code: "KeyN", ctrlKey: true, shiftKey: true }), true);
  assert.equal(isSwitcherKey({ ...base, key: "o", metaKey: true }), true);
  assert.equal(isSwitcherKey({ ...base, key: "щ", code: "KeyO", ctrlKey: true }), true);
  assert.equal(isSwitcherKey({ ...base, key: "o", metaKey: true, shiftKey: true }), false);
  assert.equal(isSwitcherKey({ ...base, key: "o" }), false);
});
