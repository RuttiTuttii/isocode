// pure helpers of the "git is missing / git has no name" fix: reading the install stream, progress text, form checks.
// `harness git install --json` prints ndjson progress lines, then one envelope; scripts/gitfix.test.ts covers this file

import type { PreflightReport } from "./setup";

export type GitStage = "download" | "verify" | "unpack";

export const gitStages: { id: GitStage; label: string }[] = [
  { id: "download", label: "скачиваем" },
  { id: "verify", label: "проверяем" },
  { id: "unpack", label: "распаковываем" },
];

export interface GitProgress {
  stage: GitStage;
  done: number;
  total: number;
}

export type GitLine = { kind: "progress"; progress: GitProgress } | { kind: "result"; payload: { ok: boolean; [k: string]: unknown } };

const stageIds = new Set<string>(gitStages.map((s) => s.id));

// one stdout line from the install command: a progress event, the final envelope, or noise to skip (null)
export function parseGitLine(line: string): GitLine | null {
  const text = line.trim();
  if (!text.startsWith("{")) return null;
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return null;
  }
  if (typeof value !== "object" || value === null) return null;
  const obj = value as Record<string, unknown>;
  if (obj.event === "progress") {
    const done = Number(obj.done);
    const total = Number(obj.total);
    if (!Number.isFinite(done) || !Number.isFinite(total)) return null;
    const stage = typeof obj.stage === "string" && stageIds.has(obj.stage) ? (obj.stage as GitStage) : "download";
    return { kind: "progress", progress: { stage, done: Math.max(0, done), total: Math.max(0, total) } };
  }
  if (typeof obj.ok === "boolean") return { kind: "result", payload: obj as { ok: boolean } };
  return null;
}

// stdout arrives in arbitrary chunks: keeps the unfinished tail until its newline comes
export class LineSplitter {
  private tail = "";
  push(chunk: string): string[] {
    const parts = (this.tail + chunk).split(/\r?\n/);
    this.tail = parts.pop() ?? "";
    return parts.filter((p) => p.length > 0);
  }
  flush(): string[] {
    const rest = this.tail;
    this.tail = "";
    return rest.trim() ? [rest] : [];
  }
}

export function percent(done: number, total: number): number {
  if (!(total > 0)) return 0;
  return Math.min(100, Math.max(0, Math.round((done / total) * 100)));
}

function mb(bytes: number): string {
  return (bytes / 1024 / 1024).toFixed(1).replace(".", ",");
}

// "12,3 из 38,0 МБ · 32%"; unpack counts unpacked bytes, which is the same kind of number
export function progressText(p: GitProgress | null): string {
  if (!p) return "Подключаюсь к хранилищу…";
  if (p.stage === "verify") return "Проверяю контрольную сумму…";
  return `${mb(p.done)} из ${mb(p.total)} МБ · ${percent(p.done, p.total)}%`;
}

export type StageState = "pending" | "current" | "done";

export function stageStates(current: GitStage | null, finished: boolean): { id: GitStage; label: string; state: StageState }[] {
  const at = current ? gitStages.findIndex((s) => s.id === current) : -1;
  return gitStages.map((s, i) => ({ ...s, state: finished || i < at ? "done" : i === at ? "current" : "pending" }));
}

// what a screen reader hears: a stage change and every quarter of the download, not every chunk
export function announcement(p: GitProgress | null): string {
  if (!p) return "Начинаю скачивание Git.";
  if (p.stage === "verify") return "Проверяю контрольную сумму.";
  if (p.stage === "unpack") return "Распаковываю Git.";
  return `Скачано ${Math.floor(percent(p.done, p.total) / 25) * 25} процентов.`;
}

// ---- name and e-mail for commits (same rules as the core: gitident.py) -------------------------------------

export interface IdentityErrors {
  name?: string;
  email?: string;
}

const EMAIL = /^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]{2,}$/;

export function validateIdentity(name: string, email: string): IdentityErrors {
  const errors: IdentityErrors = {};
  const n = name.trim();
  const e = email.trim();
  if (!n) errors.name = "Введите имя: оно подписывает ваши коммиты.";
  else if (n.length > 200 || /[\x00-\x1f<>]/.test(n)) errors.name = "В имени недопустимые символы или оно слишком длинное.";
  if (!e) errors.email = "Введите e-mail.";
  else if (!EMAIL.test(e) || e.length > 254) errors.email = "E-mail выглядит неверно: нужен вид name@example.com.";
  return errors;
}

export function hasErrors(errors: IdentityErrors): boolean {
  return Boolean(errors.name || errors.email);
}

// ---- what the preflight says about git -------------------------------------------------------------------

export interface GitFixState {
  missing: boolean;
  installable: boolean;
  found: boolean;
  identityMissing: boolean;
  name: string;
  email: string;
}

export function gitFixState(report: PreflightReport | null): GitFixState {
  const git = report?.checks.find((c) => c.id === "git");
  const ident = report?.checks.find((c) => c.id === "git_identity");
  const found = git?.status === "ok";
  const data = (ident?.data ?? {}) as Record<string, unknown>;
  return {
    missing: git?.status === "fail" && git.data?.version === undefined && git.data?.path === undefined,
    installable: git?.status === "fail" && git.data?.installable === true,
    found,
    identityMissing: ident?.status === "warn",
    name: typeof data.name === "string" ? data.name : "",
    email: typeof data.email === "string" ? data.email : "",
  };
}
