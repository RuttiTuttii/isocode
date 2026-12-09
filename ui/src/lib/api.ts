// sidecar client for the python core, see docs/API_CONTRACT.md (contract v1)
// every call spawns `harness <cmd> --json`, reads one json object from stdout
// mock mode serves fixtures from src/mocks/ until the backend lands --json

import type { DoctorResult, InitResult, EventsResult, TaskResult, FailureEnvelope } from "./types";
import { isFailure } from "./types";
import { inTauri } from "./env";
import { sidecarCommand } from "./sidecar";
import type { PreflightReport } from "./setup";
import { parseGuestEnvelope, type GuestQuota, type GuestResult } from "./guest";
import { LineSplitter, parseGitLine, type GitProgress } from "./gitfix";
import { LIMIT_DEFAULTS, limitsArgs, type SandboxLimits } from "./sandboxLimits";
import doctorFixture from "../mocks/doctor.json";
import initFixture from "../mocks/init.json";

const MOCK_KEY = "harness.mock";
const CONTRACT_VERSION = 1;

// live is the default now that the sidecar speaks contract v1;
// fixtures only serve as a fallback when the binary is missing or crashes
function defaultMock(): boolean {
  // build-time flag wins when set, otherwise fall back to stored choice
  const flag = import.meta.env.VITE_MOCK as string | undefined;
  if (flag === "0" || flag === "false") return false;
  if (flag === "1" || flag === "true") return true;
  try {
    const stored = localStorage.getItem(MOCK_KEY);
    if (stored !== null) return stored !== "0";
  } catch {
    // storage can be unavailable in some webviews, live is the safe default
  }
  return false;
}

let mockMode = defaultMock();

export function getMockMode(): boolean {
  return mockMode;
}

export function setMockMode(value: boolean): void {
  // persist the choice so a reload keeps the same data source
  mockMode = value;
  try {
    localStorage.setItem(MOCK_KEY, value ? "1" : "0");
  } catch {
    // ignore storage errors, in-memory flag still applies
  }
}

export function contractVersion(): number {
  return CONTRACT_VERSION;
}

function failure(message: string): FailureEnvelope {
  // single constructor keeps the envelope shape consistent everywhere
  return { ok: false, error: message };
}

function parseStdout(raw: string): { ok: boolean; [k: string]: unknown } {
  // contract: stdout holds exactly one json object, human text goes to stderr
  const trimmed = raw.trim();
  if (!trimmed) throw new Error("sidecar returned empty stdout");
  const parsed: unknown = JSON.parse(trimmed);
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("sidecar stdout was not a json object");
  }
  return parsed as { ok: boolean; [k: string]: unknown };
}

function guardDoctor(payload: { ok: boolean; [k: string]: unknown }): DoctorResult {
  // light shape check against the contract, extra fields stay allowed
  if (isFailure(payload)) return payload;
  const p = payload as Record<string, unknown>;
  const providers = p["providers"];
  const ok =
    typeof p["config"] === "string" &&
    typeof p["db"] === "string" &&
    Array.isArray(providers) &&
    providers.every(
      (entry) =>
        typeof entry === "object" &&
        entry !== null &&
        typeof (entry as Record<string, unknown>)["name"] === "string" &&
        typeof (entry as Record<string, unknown>)["alive"] === "boolean"
    ) &&
    (typeof p["runtime"] === "string" || p["runtime"] === null);
  if (!ok) return failure("doctor payload failed contract v1 validation");
  return payload as unknown as DoctorResult;
}

function guardInit(payload: { ok: boolean; [k: string]: unknown }): InitResult {
  // same idea: required fields present with the right json types
  if (isFailure(payload)) return payload;
  const p = payload as Record<string, unknown>;
  const ok =
    typeof p["config"] === "string" &&
    typeof p["db"] === "string" &&
    typeof p["tables"] === "number";
  if (!ok) return failure("init payload failed contract v1 validation");
  return payload as unknown as InitResult;
}

function tryEnvelope(stdout: string): { ok: boolean; [k: string]: unknown } | null {
  try {
    const parsed = parseStdout(stdout);
    return parsed.ok === false ? parsed : null;
  } catch {
    return null;
  }
}

export async function execSidecar(args: string[]): Promise<{ ok: boolean; [k: string]: unknown }> {
  // dynamic import keeps browser `npm run dev` working with zero tauri globals;
  // the bundled binary (tauri externalBin), not whatever `harness` happens to be on PATH
  const output = await (await sidecarCommand(args)).execute();
  // exit 1 still carries a json envelope per the contract, only 2+ is usage noise
  if (output.code !== 0 && output.code !== 1) {
    // usage errors (exit 2) still print a failure envelope, prefer its message over the bare code
    const envelope = tryEnvelope(output.stdout);
    if (envelope) return envelope;
    throw new Error(`harness exited with code ${output.code}: ${(output.stderr || "").trim()}`);
  }
  return parseStdout(output.stdout);
}

async function withFallback<T>(live: () => Promise<T>, mock: () => T): Promise<T> {
  // fixtures only exist for browser dev; inside the app a failing sidecar is a real failure the user must see
  if (mockMode && !inTauri()) return mock();
  try {
    return await live();
  } catch (err) {
    // in the app a failing sidecar becomes a normal failure envelope every screen already knows how to show
    if (inTauri()) return failure(err instanceof Error ? err.message : String(err)) as unknown as T;
    console.warn("sidecar call failed, falling back to mock fixture:", err);
    return mock();
  }
}

export async function runDoctor(root: string): Promise<DoctorResult> {
  const args = ["doctor", "--root", root, "--json"];
  return withFallback(
    async () => guardDoctor(await execSidecar(args)),
    () => guardDoctor(structuredClone(doctorFixture) as { ok: boolean; [k: string]: unknown })
  );
}

export async function runInit(root: string, force = false): Promise<InitResult> {
  const args = force
    ? ["init", "--root", root, "--json", "--force"]
    : ["init", "--root", root, "--json"];
  return withFallback(
    async () => guardInit(await execSidecar(args)),
    () => guardInit(structuredClone(initFixture) as { ok: boolean; [k: string]: unknown })
  );
}

export async function runEvents(root: string, taskId: string, limit = 50): Promise<EventsResult> {
  const args = ["events", "--root", root, "--task", taskId, "--limit", String(limit), "--json"];
  return withFallback(
    async () => {
      const payload = await execSidecar(args);
      if (isFailure(payload)) return payload;
      if (!Array.isArray(payload.events)) return failure("events payload failed contract v1 validation");
      return payload as unknown as EventsResult;
    },
    () => ({ ok: true, events: [] })
  );
}

export async function runTask(root: string, taskId: string): Promise<TaskResult> {
  const args = ["task", "show", "--root", root, "--task", taskId, "--json"];
  return withFallback(
    async () => {
      const payload = await execSidecar(args);
      if (isFailure(payload)) return payload;
      const task = payload.task;
      if (typeof task !== "object" || task === null) return failure("task payload failed contract v1 validation");
      const required = ["id", "title", "status", "branch_name"];
      if (!required.every((key) => typeof (task as Record<string, unknown>)[key] === "string")) {
        return failure("task payload failed contract v1 validation");
      }
      return payload as unknown as TaskResult;
    },
    () => ({
      ok: true,
      task: {
        id: taskId,
        title: "демонстрационная задача",
        status: "REVIEW_PENDING",
        branch_name: `task/${taskId}`,
        worktree_path: null,
        created_at: null,
        completed_at: null,
        reviewer_verdict: "APPROVED",
        merged_at: null,
      },
    })
  );
}

export interface MergeOk {
  ok: true;
  sha: string;
  target: string;
}

// merging changes the user's branch, so there is deliberately no mock fallback: a missing binary is a failure
export async function runPrMerge(root: string, taskId: string): Promise<MergeOk | FailureEnvelope> {
  try {
    const payload = await execSidecar(["pr", "merge", "--root", root, "--task", taskId, "--json"]);
    if (isFailure(payload)) return payload;
    return { ok: true, sha: String(payload.sha ?? ""), target: String(payload.target ?? "main") };
  } catch (err) {
    return failure(err instanceof Error ? err.message : String(err));
  }
}

// run the sidecar to completion, optionally feeding one line to stdin (secrets never go through argv)
export async function runWithStdin(args: string[], stdin: string): Promise<{ ok: boolean; [k: string]: unknown }> {
  const cmd = await sidecarCommand(args);
  let out = "";
  let err = "";
  cmd.stdout.on("data", (chunk) => (out += chunk));
  cmd.stderr.on("data", (chunk) => (err += chunk));
  const closed = new Promise<number | null>((resolve) => {
    cmd.on("close", (data) => resolve(data.code));
    cmd.on("error", () => resolve(null));
  });
  const child = await cmd.spawn();
  await child.write(stdin + "\n");
  const code = await closed;
  if (code !== 0 && code !== 1) {
    const envelope = tryEnvelope(out);
    if (envelope) return envelope;
    throw new Error(`harness exited with code ${code}: ${err.trim()}`);
  }
  return parseStdout(out);
}

export interface ProviderInput {
  name: string;
  baseUrl: string;
  protocol: "openai" | "anthropic" | "ollama" | "openai-responses" | "chatgpt";
  model: string;
  key: string;
  maxConcurrency: number;
  // true keeps the other providers switched on (the settings add one more; the first-run wizard configures exactly one)
  keepOthers?: boolean;
}

export async function runProviderAdd(root: string, input: ProviderInput): Promise<{ ok: true } | FailureEnvelope> {
  const args = ["provider", "add", "--root", root, "--name", input.name, "--base-url", input.baseUrl, "--protocol", input.protocol, "--model", input.model, "--max-concurrency", String(input.maxConcurrency), "--json"];
  if (input.keepOthers) args.push("--keep-others");
  if (input.key) args.push("--key-stdin");
  try {
    const payload = input.key ? await runWithStdin(args, input.key) : await execSidecar(args);
    return isFailure(payload) ? payload : { ok: true };
  } catch (err) {
    if (inTauri()) return failure(err instanceof Error ? err.message : String(err));
    // a browser tab has no core: the preview stub remembers the provider, so the lists show it
    const [{ mockProviderAdd }, { modelsPreview }] = await Promise.all([import("../mocks/models-stub"), import("./preview")]);
    mockProviderAdd(input, modelsPreview());
    return { ok: true };
  }
}

export interface ImageStatus {
  ok: true;
  image: string;
  present: boolean | null;
  runtime: string | null;
  arch: string;
  image_url: string;
}

// browser preview of the first-run findings: &machine=docker (image missing), docker-ready, disk, slow (the check takes 6 s)
const mockMachine = () => (new URLSearchParams(location.hash.split("?")[1] ?? "").get("machine") ?? "").split(",");
let mockImagePulled = false;

export async function runImageStatus(root: string): Promise<ImageStatus | FailureEnvelope> {
  return withFallback(
    async () => {
      const payload = await execSidecar(["sandbox", "image", "status", "--root", root, "--json"]);
      return isFailure(payload) ? payload : (payload as unknown as ImageStatus);
    },
    () => ({ ok: true, image: "isocode/sandbox:0.1", present: mockImagePulled || mockMachine().includes("docker-ready"), runtime: "docker", arch: "arm64", image_url: "https://cloud.isocode.example/sandbox/manifest.json" }) as ImageStatus
  );
}

let mockLimits: SandboxLimits = { ...LIMIT_DEFAULTS };

// read the caps, or change some of them; the core validates and writes config.yaml
export async function runSandboxLimits(root: string, change: Partial<SandboxLimits> = {}): Promise<(SandboxLimits & { ok: true }) | FailureEnvelope> {
  return withFallback(
    async () => {
      const payload = await execSidecar(["sandbox", "limits", "--root", root, "--json", ...limitsArgs(change)]);
      if (isFailure(payload)) return payload;
      return { ok: true as const, cpus: Number(payload.cpus), memory_mb: Number(payload.memory_mb), pids: Number(payload.pids), wasi_pip: payload.wasi_pip === true };
    },
    () => ({ ok: true as const, ...(mockLimits = { ...mockLimits, ...change }) })
  );
}

export async function runImagePull(root: string): Promise<{ ok: true; bytes: number } | FailureEnvelope> {
  return withFallback(
    async () => {
      const payload = await execSidecar(["sandbox", "image", "pull", "--root", root, "--json"]);
      return isFailure(payload) ? payload : { ok: true as const, bytes: Number(payload.bytes ?? 0) };
    },
    () => {
      mockImagePulled = true;
      return { ok: true as const, bytes: 1_200_000_000 };
    }
  );
}

// the report carries ok:false when something blocks, so it is told apart from a failure envelope by its checks list
function asReport(payload: { ok: boolean; [k: string]: unknown }): PreflightReport | FailureEnvelope {
  if (Array.isArray(payload.checks)) return payload as unknown as PreflightReport;
  return isFailure(payload) ? payload : failure("preflight payload failed contract validation");
}

// browser preview of the screens that need a broken machine: #/?preflight=fail | integrity | offline | warn | cloud | recover
// cloud: the IsoCode service answers (guest card unlocked); recover: git fails on the first call of a page load, then is fine
let mockCalls = 0;
// what the browser preview remembers about git between preflight calls: installed, and the saved name
let mockGitInstalled = false;
let mockIdentity = { name: "", email: "" };
function mockPreflight(scope: string): PreflightReport {
  mockCalls += 1;
  const mode = new URLSearchParams(location.hash.split("?")[1] ?? "").get("preflight") ?? "";
  const ok = (id: string, title: string, detail: string) => ({ id, title, status: "ok" as const, detail, hint: "", blocking: false, ms: 5 });
  const checks: PreflightReport["checks"] = [
    ok("platform", "Система", "Windows 10 x64, ядро в составе приложения"),
    ok("git", "Git", "git version 2.45.1"),
    ok("disk", "Место на диске", "свободно 48 ГБ"),
    { ...ok("integrity", "Файлы встроенной песочницы", "проверено файлов: 969, суммы совпали"), data: { checked: 969 } },
    { ...ok("sandbox", "Изоляция команд", "встроенная песочница (WebAssembly, Python)"), data: { active: "wasi" } },
    ok("internet", "Интернет", "есть связь (84 мс)"),
    ok("clock", "Дата и время", "расхождение 1 с"),
    { id: "cloud", title: "Сервис IsoCode", status: "info", detail: "адрес сервиса не задан", hint: "Гостевой режим появится, когда сервис будет настроен (cloud.url).", blocking: false, ms: 0 },
  ];
  if (scope !== "system") checks.splice(2, 0, ok("project", "Папка проекта", "C:\\Users\\student\\project"), ok("writable", "Запись в проект", "C:\\Users\\student\\project"));
  const set = (id: string, patch: Partial<PreflightReport["checks"][number]>) => {
    const row = checks.find((c) => c.id === id);
    if (row) Object.assign(row, patch);
  };
  if (mode === "fail") set("git", { status: "fail", detail: "git не найден в PATH", hint: "Установите Git (git-scm.com) и перезапустите приложение.", blocking: true });
  if (mode === "git" && !mockGitInstalled) {
    set("git", { status: "fail", detail: "git не найден в PATH", hint: "Нажмите «Скачать Git»: портативная копия ставится в вашу папку без прав администратора. Или установите Git с git-scm.com.", blocking: true, data: { installable: true } });
  }
  if (mode === "git" && mockGitInstalled) set("git", { detail: "git version 2.45.1.windows.1", data: { version: "git version 2.45.1.windows.1", source: "portable" } });
  if ((mode === "identity" || mode === "git") && !(mockIdentity.name && mockIdentity.email) && !(mode === "git" && !mockGitInstalled)) {
    checks.splice(1 + 1, 0, { id: "git_identity", title: "Имя в Git", status: "warn", detail: "не заданы user.name или user.email", hint: 'Впишите имя и почту в приложении или выполните: git config --global user.name "Имя" и git config --global user.email "почта".', blocking: false, ms: 4, data: { name: "", email: "" } });
  }
  if (mode === "integrity") set("integrity", { status: "fail", detail: "python.wasm: контрольная сумма не совпала с ожидаемой", hint: "Файлы повреждены или изменены. Переустановите приложение.", blocking: true });
  if (mode === "offline") {
    set("internet", { status: "warn", detail: "нет связи: ConnectError", hint: "Проверьте подключение, а в сети колледжа возможно нужен прокси (HTTPS_PROXY). Локальные модели работают и без сети." });
    set("clock", { status: "info", detail: "не проверялось без сети" });
  }
  if (mode === "recover" && mockCalls === 1) set("git", { status: "fail", detail: "git не найден в PATH", hint: "Установите Git (git-scm.com) и нажмите «Проверить ещё раз».", blocking: true });
  if (mode === "cloud") set("cloud", { status: "ok", detail: "доступен (120 мс)", hint: "", data: { url: "https://cloud.isocode.example/v1" } });
  if (mode === "warn") set("clock", { status: "warn", detail: "часы расходятся с сетевыми на 47 мин", hint: "Включите автоматическую установку времени: иначе возможны ошибки TLS и ключей." });
  // &machine=docker,disk adds findings to the first-run preview: docker (Docker answers, the image is missing), disk (6 GB free)
  const machine = (new URLSearchParams(location.hash.split("?")[1] ?? "").get("machine") ?? "").split(",");
  if (machine.includes("docker") || machine.includes("docker-ready")) set("sandbox", { detail: "контейнеры: docker", data: { active: "docker" } });
  if (machine.includes("disk")) set("disk", { status: "warn", detail: "свободно 6 ГБ", hint: "Мало места: рабочие копии задач занимают объём проекта." });
  const blocking = checks.filter((c) => c.status === "fail" && c.blocking).map((c) => c.id);
  return { ok: blocking.length === 0, blocking, failures: checks.filter((c) => c.status === "fail").length, warnings: checks.filter((c) => c.status === "warn").length, checks };
}

export async function runPreflight(root: string, scope: "all" | "system" | "project" = "all", offline = false): Promise<PreflightReport | FailureEnvelope> {
  const args = ["preflight", "--root", root, "--scope", scope, "--json"];
  if (offline) args.push("--offline");
  if (!inTauri() && mockMachine().includes("slow")) await sleep(6000);
  return withFallback(
    async () => asReport(await execSidecar(args)),
    () => mockPreflight(scope)
  );
}

// ---- guest sign-in: `harness guest login|status --json`, the token stays in the core ------------------------

export interface GuestLoginOptions {
  // service address, the core reads cloud.url from the config when this is empty
  url?: string;
  model?: string;
  // provider to fall back to once the guest quota runs out
  fallback?: string;
  keepOthers?: boolean;
}

// browser preview of every state of the sign-in screen: #/login?guest=ok | connected | daily | total | offline | nosvc | ip
// ok: no guest yet, the login works (then status says "connected"); daily/total: the guest exists and is out of quota;
// offline, nosvc, ip: no guest yet, the login fails with the matching reason
let mockGuestIssued = false;
function mockGuest(call: "login" | "status"): GuestResult {
  const mode = new URLSearchParams(location.hash.split("?")[1] ?? "").get("guest") ?? "ok";
  const resets = Math.floor(Date.now() / 1000) + 5 * 3600 + 12 * 60;
  const quota = (remaining: number, day: number): GuestQuota => ({
    state: remaining === 0 ? "exhausted" : day === 0 ? "day_exhausted" : "ok",
    remaining,
    total: 250000,
    used: 250000 - remaining,
    day_remaining: day,
    resets_at: resets,
    kind: "guest",
  });
  const fail = (error: string, reason: string): GuestResult => ({ ok: false, error, reason });
  const login = (q: GuestQuota): GuestResult => ({ ok: true, provider: "isocode", model: "isocode-auto", quota: q });
  switch (mode) {
    case "connected":
      return call === "status" ? { ok: true, quota: quota(184300, 41800) } : login(quota(184300, 41800));
    case "daily":
      return call === "status" ? { ok: true, quota: quota(131500, 0) } : login(quota(131500, 0));
    case "total":
      return call === "status" ? { ok: true, quota: quota(0, 0) } : login(quota(0, 0));
    case "offline":
      return fail("сервис IsoCode недоступен", "unreachable");
    case "nosvc":
      return fail("адрес сервиса IsoCode не задан", "no_service");
    case "ip":
      return call === "status" ? fail("гость ещё не подключён", "no_guest") : fail("лимит гостевых квот для этого IP на сегодня исчерпан", "signup_limit");
    default:
      if (call === "status") return mockGuestIssued ? { ok: true, quota: quota(250000, 50000) } : fail("гость ещё не подключён", "no_guest");
      mockGuestIssued = true;
      return login(quota(250000, 50000));
  }
}

async function guestCall(args: string[], call: "login" | "status"): Promise<GuestResult> {
  const result = await withFallback<unknown>(
    async () => parseGuestEnvelope(await execSidecar(args)),
    () => mockGuest(call)
  );
  // a sidecar that crashed inside the app arrives as a bare failure envelope, the parser gives it a reason
  return parseGuestEnvelope(result);
}

export async function runGuestLogin(root: string, options: GuestLoginOptions = {}): Promise<GuestResult> {
  const args = ["guest", "login", "--root", root];
  if (options.url) args.push("--url", options.url);
  if (options.model) args.push("--model", options.model);
  if (options.fallback) args.push("--fallback", options.fallback);
  if (options.keepOthers) args.push("--keep-others");
  args.push("--json");
  // the mock is slower than a local call on purpose, so the busy state can be looked at
  if (!inTauri()) await new Promise((resolve) => setTimeout(resolve, 900));
  return guestCall(args, "login");
}

export async function guestStatus(root: string): Promise<GuestResult> {
  return guestCall(["guest", "status", "--root", root, "--json"], "status");
}

// ---- git on this machine: portable install and the name for commits --------------------------------------
// browser preview: #/?preflight=git (missing, can be downloaded), #/?preflight=git&gitfix=fail (first attempt fails
// on the checksum, the retry succeeds) or gitfix=hold (stalls at 45%), #/?preflight=identity (no name or e-mail)

export interface GitInstalled {
  ok: true;
  path: string;
  version: string;
}

export interface GitIdentity {
  ok: true;
  name: string;
  email: string;
  set: boolean;
}

let mockGitAttempts = 0;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function mockGitInstall(onProgress: (p: GitProgress) => void): Promise<GitInstalled | FailureEnvelope> {
  const flavor = new URLSearchParams(location.hash.split("?")[1] ?? "").get("gitfix") ?? "";
  mockGitAttempts += 1;
  const total = 38 * 1024 * 1024;
  const steps = flavor === "hold" ? 18 : 40;
  for (let i = 1; i <= steps; i++) {
    await sleep(55);
    onProgress({ stage: "download", done: Math.round((total * i) / 40), total });
  }
  if (flavor === "hold") await sleep(600_000);
  onProgress({ stage: "verify", done: total, total });
  await sleep(700);
  if (flavor === "fail" && mockGitAttempts === 1) return failure("Контрольная сумма скачанного Git не совпала с заявленной. Файл отброшен.");
  for (let i = 1; i <= 10; i++) {
    await sleep(70);
    onProgress({ stage: "unpack", done: i * 30_000_000, total: 300_000_000 });
  }
  mockGitInstalled = true;
  return { ok: true, path: "C:\\Users\\student\\.harness\\git\\cmd\\git.exe", version: "git version 2.45.1.windows.1" };
}

// downloads portable git through the core; progress arrives as ndjson lines before the closing envelope
export async function runGitInstall(onProgress: (p: GitProgress) => void): Promise<GitInstalled | FailureEnvelope> {
  if (mockMode && !inTauri()) return mockGitInstall(onProgress);
  try {
    const cmd = await sidecarCommand(["git", "install", "--json"]);
    const splitter = new LineSplitter();
    let result: { ok: boolean; [k: string]: unknown } | null = null;
    let err = "";
    const take = (line: string) => {
      const parsed = parseGitLine(line);
      if (parsed?.kind === "progress") onProgress(parsed.progress);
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
    const final = result as { ok: boolean; [k: string]: unknown } | null;
    if (!final) return failure(`ядро завершилось (код ${code}) без ответа${err.trim() ? `: ${err.trim()}` : ""}`);
    if (isFailure(final)) return final;
    return { ok: true, path: String(final.path ?? ""), version: String(final.version ?? "") };
  } catch (err) {
    if (inTauri()) return failure(err instanceof Error ? err.message : String(err));
    console.warn("git install failed, falling back to the mock:", err);
    return mockGitInstall(onProgress);
  }
}

function asIdentity(payload: { ok: boolean; [k: string]: unknown }): GitIdentity | FailureEnvelope {
  if (isFailure(payload)) return payload;
  return { ok: true, name: String(payload.name ?? ""), email: String(payload.email ?? ""), set: Boolean(payload.set) };
}

export async function runGitIdentityShow(): Promise<GitIdentity | FailureEnvelope> {
  return withFallback(
    async () => asIdentity(await execSidecar(["git", "identity", "show", "--json"])),
    () => ({ ok: true as const, ...mockIdentity, set: Boolean(mockIdentity.name && mockIdentity.email) })
  );
}

export async function runGitIdentitySet(name: string, email: string): Promise<GitIdentity | FailureEnvelope> {
  // "--name=value" keeps a value that starts with a dash from being read as an option; no shell is involved
  return withFallback(
    async () => asIdentity(await execSidecar(["git", "identity", "set", `--name=${name}`, `--email=${email}`, "--scope", "global", "--json"])),
    () => {
      mockIdentity = { name: name.trim(), email: email.trim() };
      return { ok: true as const, ...mockIdentity, set: true };
    }
  );
}
