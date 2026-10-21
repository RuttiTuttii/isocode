// calls of `harness project ...` (docs/API_CONTRACT.md, "project"). create and open print step lines first and the
// envelope last, like the portable git install; every other command prints one envelope.
// a plain browser tab has no sidecar: mocks/projects-stub.ts answers in the same wire shapes, so the parsing below
// is the code that runs in both worlds. preview in the browser: #/?projects=empty|list|long|unavailable|listerror
// plus flags noperm, notempty, repo, nogit, createerror, slow, dialog, switcher (see the stub for what each does)

import { inTauri } from "./env";
import { LineSplitter } from "./gitfix";
import { parseFailure, parseProbe, parseProject, parseProjectList, parseStreamLine, type CreateStep, type Probe, type Project, type ProjectFailure, type ProjectList } from "./projects";
import { sidecarCommand } from "./sidecar";

type Wire = { ok: boolean; [k: string]: unknown };
type Line = (step: CreateStep) => void;

const failure = (error: string): ProjectFailure => ({ ok: false, error });

// stdout of the sidecar: step lines (create, open) are handed on, the last json object is the answer
async function viaSidecar(args: string[], onStep?: Line): Promise<Wire> {
  const cmd = await sidecarCommand(args);
  const splitter = new LineSplitter();
  let result: Wire | null = null;
  let err = "";
  const take = (line: string) => {
    const parsed = parseStreamLine(line);
    if (parsed?.kind === "step") onStep?.(parsed.step);
    else if (parsed?.kind === "result") result = parsed.payload;
  };
  cmd.stdout.on("data", (chunk) => splitter.push(String(chunk)).forEach(take));
  cmd.stderr.on("data", (chunk) => (err += chunk));
  const closed = new Promise<number | null>((resolve) => {
    cmd.on("close", (data) => resolve(data.code));
    cmd.on("error", () => resolve(null));
  });
  await cmd.spawn();
  const code = await closed;
  splitter.flush().forEach(take);
  return result ?? { ok: false, error: `ядро завершилось (код ${code}) без ответа${err.trim() ? `: ${err.trim()}` : ""}` };
}

async function exec(args: string[], onStep?: Line): Promise<Wire> {
  if (!inTauri()) {
    const { mockProjects } = await import("../mocks/projects-stub");
    return mockProjects(args, onStep);
  }
  try {
    return await viaSidecar(args, onStep);
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : String(err) };
  }
}

const bad = (wire: Wire): ProjectFailure => parseFailure(wire);

export async function runProjectList(): Promise<ProjectList | ProjectFailure> {
  const wire = await exec(["project", "list", "--json"]);
  if (!wire.ok) return bad(wire);
  return parseProjectList(wire) ?? failure("список проектов пришёл в неожиданном виде");
}

export async function runProjectProbe(path: string): Promise<Probe | ProjectFailure> {
  // "--path=value": a folder that starts with a dash is still a value
  const wire = await exec(["project", "probe", `--path=${path}`, "--json"]);
  if (!wire.ok) return bad(wire);
  return parseProbe(wire) ?? failure("проверка папки пришла в неожиданном виде");
}

function oneProject(wire: Wire): { ok: true; project: Project; wasRepo: boolean } | ProjectFailure {
  if (!wire.ok) return bad(wire);
  const project = parseProject(wire.project);
  if (!project) return failure("ядро не вернуло проект");
  const row = wire.project as Record<string, unknown>;
  return { ok: true, project, wasRepo: row.was_repo === true };
}

export async function runProjectCreate(name: string, path: string, initGit: boolean, onStep?: Line) {
  const args = ["project", "create", `--name=${name}`, `--path=${path}`, "--json"];
  if (!initGit) args.push("--no-git");
  return oneProject(await exec(args, onStep));
}

export async function runProjectOpen(target: { id?: string; path?: string; name?: string }, onStep?: Line) {
  const args = ["project", "open", "--json"];
  if (target.id) args.push(`--id=${target.id}`);
  if (target.path) args.push(`--path=${target.path}`);
  if (target.name) args.push(`--name=${target.name}`);
  return oneProject(await exec(args, onStep));
}

export async function runProjectForget(id: string) {
  return oneProject(await exec(["project", "forget", `--id=${id}`, "--json"]));
}

export async function runProjectRelocate(id: string, path: string) {
  return oneProject(await exec(["project", "relocate", `--id=${id}`, `--path=${path}`, "--json"]));
}

// the shared portable download finished: only the browser stand-in has to be told, the real core finds the tool itself
export async function noteToolInstalled(): Promise<void> {
  if (inTauri()) return;
  const { mockGitInstalled } = await import("../mocks/projects-stub");
  mockGitInstalled();
}
