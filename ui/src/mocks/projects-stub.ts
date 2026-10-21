// stand-in for `harness project ...` in a browser tab (no sidecar). same wire shapes as the real core, so the parsing
// in lib/projectsApi.ts is exercised too. the registry lives in memory: reload resets it.
//
// #/?projects=<list>[,<flag>...]
//   list:  list (default, four projects) | empty | long (a very long name first) | unavailable (the open one lost its folder) | listerror
//   flags: noperm | notempty | repo | nogit   what the folder check reports for any path
//          createerror                        create fails like git without a name for commits does
//          slow                               every creation step takes about 1.6 s instead of 0.4 s
//          dialog | switcher                  open the new project dialog / the switcher right after load

import type { CreateStep } from "../lib/projects";

type Wire = { ok: boolean; [k: string]: unknown };
type Entry = { id: string; name: string; path: string; created_at: string; last_opened_at: string; available: boolean; branch: string };

const HOME = "/Users/anna";
const DIR = `${HOME}/IsoCode`;
const LONG_NAME = "Внутренний сервис платежей и выставления счетов для партнёров (вторая версия)";
const LONG_PATH = "D:\\work\\clients\\northwind\\finance\\internal-billing-and-invoicing-service-v2";

export function mockTokens(): string[] {
  const raw = new URLSearchParams(location.hash.split("?")[1] ?? "").get("projects") ?? "";
  return raw.split(",").map((t) => t.trim()).filter(Boolean);
}

const tokens = mockTokens();
const has = (t: string) => tokens.includes(t);
const mode = tokens.find((t) => ["list", "empty", "long", "unavailable", "listerror"].includes(t)) ?? "list";

let gitReady = !has("nogit");
// called when the portable git download of the dialog (mocked in lib/api.ts) is done
export function mockGitInstalled(): void {
  gitReady = true;
}

const ago = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const entry = (name: string, path: string, minutes: number, available = true, branch = "main"): Entry => ({
  id: `${name}-${path}`.replace(/[^a-z0-9]+/gi, "").slice(0, 12).toLowerCase() || "p",
  name, path, created_at: ago(minutes + 600), last_opened_at: ago(minutes), available, branch,
});

function seed(): Entry[] {
  if (mode === "empty") return [];
  const isocode = entry("isocode", `${HOME}/code/isocode`, 5);
  const long = entry(LONG_NAME, LONG_PATH, mode === "long" ? 1 : 40, true, "release/2.0-billing-partners");
  const gost = entry("gost-standardizer-mcp", `${DIR}/gost-standardizer-mcp`, 90);
  // its folder is gone in every list (the design shows it dimmed in the switcher); in "unavailable" it is also the one that was open
  const landing = entry("landing-page", `${DIR}/landing-page`, mode === "unavailable" ? 0 : 200, false, "main");
  return [isocode, long, gost, landing];
}

const registry: Entry[] = seed();
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
const idFor = (path: string) => `n${Array.from(path).reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7).toString(36)}`;

const folderName = (name: string) => name.trim().toLowerCase().replace(/\s+/g, "-").replace(/[<>:"/\\|?*]/g, "").slice(0, 64) || "project";

function probeOf(path: string): Wire {
  const base = { ok: true, path, exists: false, is_dir: false, empty: true, file_count: 0, writable: true, is_repo: false, branch: "", commit_count: 0, clean: true, git_found: gitReady, registered: "" };
  if (has("noperm")) {
    return { ...base, state: "no_permission", writable: false, code: "no_permission", error: "Нет прав на запись в C:\\Program Files. Выберите папку в своём профиле, например ~/IsoCode.", detail: "create_dir: Access is denied. (os error 5)" };
  }
  if (has("notempty")) return { ...base, state: "not_empty", exists: true, is_dir: true, empty: false, file_count: 37 };
  if (has("repo")) return { ...base, state: "repo", exists: true, is_dir: true, empty: false, is_repo: true, branch: "main", commit_count: 214, file_count: 120 };
  const known = registry.find((e) => e.path === path);
  if (known) return { ...base, state: known.available ? "repo" : "unavailable", exists: known.available, is_dir: known.available, empty: false, is_repo: known.available, branch: known.branch, commit_count: 12, registered: known.id, ...(known.available ? {} : { code: "unavailable", error: `Папка недоступна: ${path} (нет такого диска или пути).` }) };
  return { ...base, state: "new" };
}

function view(e: Entry): Record<string, unknown> {
  return { ...e };
}

async function steps(withGit: boolean, onStep?: (s: CreateStep) => void): Promise<void> {
  const wait = has("slow") ? 1600 : 400;
  const order: CreateStep["step"][] = withGit ? ["mkdir", "git_init", "first_commit", "open"] : ["mkdir", "open"];
  for (const step of order) {
    await sleep(wait);
    if (step === "first_commit" && has("createerror")) throw new Error("fail");
    onStep?.({ step, ok: true });
  }
}

const identityError =
  "git commit: exit status 128: Author identity unknown *** Please tell me who you are. fatal: unable to auto-detect email address (got 'anna@DESKTOP-7K2Q.(none)')";

function upsert(path: string, name: string): Entry {
  const found = registry.find((e) => e.path === path);
  const now = new Date().toISOString();
  if (found) {
    found.last_opened_at = now;
    found.name = name || found.name;
    found.available = true;
    return found;
  }
  const created: Entry = { id: idFor(path), name: name || path, path, created_at: now, last_opened_at: now, available: true, branch: "main" };
  registry.push(created);
  return created;
}

const flag = (args: string[], name: string): string => {
  const hit = args.find((a) => a.startsWith(`--${name}=`));
  return hit ? hit.slice(name.length + 3) : "";
};

export async function mockProjects(args: string[], onStep?: (s: CreateStep) => void): Promise<Wire> {
  await sleep(60);
  const cmd = args[1];
  if (cmd === "list") {
    if (mode === "listerror") return { ok: false, error: "Список проектов не читается: [Errno 13] Permission denied: '/Users/anna/.harness/projects.json'", code: "registry_unreadable" };
    const sorted = [...registry].sort((a, b) => b.last_opened_at.localeCompare(a.last_opened_at));
    return { ok: true, projects: sorted.map(view), last_id: sorted[0]?.id ?? "", projects_dir: DIR, home: HOME, user_root: `${HOME}/.harness`, git_found: gitReady };
  }
  if (cmd === "probe") {
    await sleep(200);
    return probeOf(flag(args, "path"));
  }
  if (cmd === "create") {
    const name = flag(args, "name");
    const path = flag(args, "path") || `${DIR}/${folderName(name)}`;
    const withGit = !args.includes("--no-git");
    const state = probeOf(path);
    if (state.state === "no_permission") return { ok: false, error: state.error, code: "no_permission", probe: state };
    if (state.state === "not_empty") return { ok: false, error: "Эта папка уже существует и не пуста: файлов 37. Откройте её как проект или выберите другую.", code: "not_empty", can_open: true, probe: state };
    if (state.state === "repo") return { ok: false, error: "В папке уже есть git-репозиторий. Откройте её как проект.", code: "is_repo", can_open: true, probe: state };
    if (withGit && !gitReady) return { ok: false, error: "Git не найден. Без него проект не создать.", code: "need_git", need_git: true };
    try {
      await steps(withGit, onStep);
    } catch {
      return { ok: false, error: identityError, code: "no_identity", detail: identityError };
    }
    return { ok: true, project: view(upsert(path, name)) };
  }
  if (cmd === "open") {
    const id = flag(args, "id");
    const found = id ? registry.find((e) => e.id === id) : undefined;
    if (id && !found) return { ok: false, error: "Такого проекта нет в списке.", code: "unknown_project" };
    if (found && !found.available) return { ok: false, error: `Папка проекта не найдена: ${found.path}`, code: "missing", project: view(found) };
    const path = found?.path ?? flag(args, "path");
    if (!found) {
      const state = probeOf(path);
      if (state.state === "no_permission") return { ok: false, error: state.error, code: "no_permission", probe: state };
      if (state.state === "new") return { ok: false, error: `Папка не найдена: ${path}`, code: "missing" };
      if (state.state === "not_empty" && !gitReady) return { ok: false, error: "Git не найден. Без него проект не открыть.", code: "need_git", need_git: true };
      await steps(state.state === "not_empty", onStep);
    }
    const name = flag(args, "name") || found?.name || path.split(/[\\/]/).filter(Boolean).pop() || path;
    const opened = upsert(path, name);
    return { ok: true, project: { ...view(opened), was_repo: !found && probeOf(path).state === "repo" } };
  }
  if (cmd === "forget") {
    const index = registry.findIndex((e) => e.id === flag(args, "id"));
    if (index < 0) return { ok: false, error: "Такого проекта нет в списке.", code: "unknown_project" };
    const [gone] = registry.splice(index, 1);
    return { ok: true, project: view(gone!) };
  }
  if (cmd === "relocate") {
    const found = registry.find((e) => e.id === flag(args, "id"));
    if (!found) return { ok: false, error: "Такого проекта нет в списке.", code: "unknown_project" };
    found.path = flag(args, "path");
    found.available = true;
    found.last_opened_at = new Date().toISOString();
    return { ok: true, project: view(found) };
  }
  return { ok: false, error: `неизвестная команда ${args.join(" ")}` };
}
