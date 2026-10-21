// first-run setup: what the steps are, what gets remembered, which providers are offered.
// no ui here, Onboarding.svelte (and whatever it grows into) only renders this state.

// two steps only: the computer is checked (and fixed on the spot), then the model is connected. the project is made
// later, inside the workspace (lib/projects.ts), see docs/design/settings-projects/SPEC.md, screen A
export type StepId = "computer" | "model";

export const steps: { id: StepId; title: string; hint: string }[] = [
  { id: "computer", title: "Компьютер", hint: "проверка этого компьютера" },
  { id: "model", title: "Модель", hint: "откуда брать ответы" },
];

// #/setup?step=...: the sign-in screen links to the model step as "provider" (its name before the two steps), both work
export function stepFromQuery(value: string | null): StepId {
  return value === "model" || value === "provider" ? "model" : "computer";
}

// ---- preflight: what `harness preflight --json` returns -------------------------------------------------

export type CheckStatus = "ok" | "info" | "warn" | "fail";

export interface PreflightCheck {
  id: string;
  title: string;
  status: CheckStatus;
  detail: string;
  hint: string;
  // a failed blocking check means the app cannot do its job: the critical-error screen takes over
  blocking: boolean;
  ms: number;
  data?: Record<string, unknown>;
}

export interface PreflightReport {
  ok: boolean;
  blocking: string[];
  failures: number;
  warnings: number;
  checks: PreflightCheck[];
}

export type RowState = "ok" | "warn" | "bad";

// info rows are neutral facts, shown as fine
export function rowState(check: PreflightCheck): RowState {
  return check.status === "fail" ? "bad" : check.status === "warn" ? "warn" : "ok";
}

export function blockingChecks(report: PreflightReport): PreflightCheck[] {
  return report.checks.filter((c) => c.status === "fail" && c.blocking);
}

// what stops the whole app at start: a blocking failure other than the missing tool for commits. a machine without it
// is not a dead end, it is fixed in place (the wizard card, the "new project" dialog) and nothing needs it before a project is made
export function stopsApp(report: PreflightReport): PreflightCheck[] {
  return blockingChecks(report).filter((c) => c.id !== "git");
}

// ---- the "Компьютер" step: what the findings are and where they go -------------------------------------------

export type FindingAction = "git_download" | "git_identity" | "sandbox_image" | null;

export interface Finding {
  id: string;
  // "blocks": the card with a stripe and the word "мешает"; "improve": quieter, optional
  group: "blocks" | "improve";
  title: string;
  text: string;
  action: FindingAction;
  check?: PreflightCheck;
}

export interface ImageFacts {
  runtime: string | null;
  present: boolean | null;
  image: string;
  imageUrl: string;
}

export interface Findings {
  blocks: Finding[];
  improve: Finding[];
  passed: PreflightCheck[];
}

const FREE_DISK_TITLE = (detail: string) => `${detail.charAt(0).toUpperCase()}${detail.slice(1)} на диске`;

// sorts the rows of the system check into: what gets in the way, what could be better, and what is simply fine.
// only the first two are drawn as cards; the third is folded away
export function classifyChecks(report: PreflightReport, image?: ImageFacts | null): Findings {
  const blocks: Finding[] = [];
  const improve: Finding[] = [];
  const passed: PreflightCheck[] = [];
  for (const c of report.checks) {
    const bad = c.status === "fail" || c.status === "warn";
    if (c.id === "git" && c.status === "fail") {
      const installable = c.data?.installable === true;
      const missing = c.data?.version === undefined && c.data?.path === undefined;
      blocks.push({
        id: c.id,
        group: "blocks",
        title: missing ? "Git не найден" : c.title,
        text: installable ? "Без git не создать проект и не сохранить работу агента. Портативный Git ставится в папку приложения, права администратора не нужны." : [c.detail, c.hint].filter(Boolean).join(". "),
        action: installable ? "git_download" : null,
        check: c,
      });
    } else if (c.id === "git_identity" && c.status === "warn") {
      blocks.push({ id: c.id, group: "blocks", title: "Нет имени и e-mail для коммитов", text: "Этим именем подписываются коммиты агента.", action: "git_identity", check: c });
    } else if (c.id === "disk" && c.status === "warn") {
      improve.push({ id: c.id, group: "improve", title: FREE_DISK_TITLE(c.detail), text: "Хватит на работу. Каждая задача держит копию проекта, большим репозиториям может стать тесно.", action: null, check: c });
    } else if (c.id === "sandbox" && !bad && c.data?.active === "wasi") {
      improve.push({ id: c.id, group: "improve", title: "Docker или Podman не найдены", text: "Команды агента пойдут во встроенную песочницу (WebAssembly, Python). С Docker или Podman доступен полный Linux.", action: null, check: c });
    } else if (bad) {
      blocks.push({ id: c.id, group: "blocks", title: c.title, text: [c.detail, c.hint].filter(Boolean).join(". "), action: null, check: c });
    } else {
      passed.push(c);
    }
  }
  if (image && image.runtime && image.present === false) {
    improve.push({
      id: "image",
      group: "improve",
      title: "Образ песочницы не загружен",
      text: `${image.runtime === "podman" ? "Podman" : "Docker"} есть. Пока образа нет, команды агента идут во встроенную песочницу (WebAssembly, Python). С образом доступен полный Linux.`,
      action: image.imageUrl ? "sandbox_image" : null,
    });
  }
  return { blocks, improve, passed };
}

// "Windows 10 x64 · git 2.45.1 · встроенная песочница · свободно 48 ГБ": the one line of the all-clear card
export function summaryLine(report: PreflightReport): string {
  const parts: string[] = [];
  const platform = checkById(report, "platform");
  if (platform) parts.push(platform.detail.split(",")[0] ?? platform.detail);
  const git = checkById(report, "git");
  const version = /\d+\.\d+(?:\.\d+)?/.exec(git?.detail ?? "")?.[0];
  if (git?.status === "ok" && version) parts.push(`git ${version}`);
  const active = activeSandbox(report);
  if (active) parts.push(active === "wasi" ? "встроенная песочница" : active === "docker" ? "Docker" : active === "podman" ? "Podman" : active);
  const disk = checkById(report, "disk");
  if (disk && disk.status === "ok") parts.push(disk.detail);
  return parts.join(" · ");
}

// rows that need the user's attention, blocking ones first
export function attentionChecks(report: PreflightReport): PreflightCheck[] {
  return report.checks
    .filter((c) => c.status === "fail" || c.status === "warn")
    .sort((a, b) => Number(b.blocking) - Number(a.blocking) || Number(b.status === "fail") - Number(a.status === "fail"));
}

// plain text for "copy the report": what a person pastes into a message when asking for help
export function reportText(report: PreflightReport): string {
  const mark: Record<CheckStatus, string> = { ok: "ok  ", info: "info", warn: "warn", fail: "FAIL" };
  const lines = report.checks.map((c) => `${mark[c.status]} ${c.title}: ${c.detail}${c.hint && (c.status === "fail" || c.status === "warn") ? `  -> ${c.hint}` : ""}`);
  return [`IsoCode preflight: ${report.ok ? "ok" : "BLOCKED"} (${report.failures} failures, ${report.warnings} warnings)`, ...lines].join("\n");
}

export function checkById(report: PreflightReport | null, id: string): PreflightCheck | undefined {
  return report?.checks.find((c) => c.id === id);
}

// which isolation the core will use: "wasi" (built into the app), "docker"/"podman", "local" or undefined
export function activeSandbox(report: PreflightReport | null): string | undefined {
  const value = checkById(report, "sandbox")?.data?.active;
  return typeof value === "string" ? value : undefined;
}

// guest mode needs the IsoCode service; the preflight "cloud" row says whether it answers
export function guestAvailable(report: PreflightReport | null): boolean {
  return checkById(report, "cloud")?.status === "ok";
}

export function guestReason(report: PreflightReport | null): string {
  const row = checkById(report, "cloud");
  if (!row) return "Проверка сервиса ещё не выполнена.";
  return row.status === "ok" ? "" : row.detail + (row.hint ? `. ${row.hint}` : "");
}

// whether the provider step should connect the guest by itself on the very first pass of the wizard.
// every "no" is a person's or an earlier run's decision that must stand: a provider already saved, a finished setup,
// a deep link (#/setup?step=provider), a card the user picked, an attempt already made in this wizard session
export interface AutoGuestContext {
  available: boolean;
  savedProvider?: string;
  done?: boolean;
  direct: boolean;
  userPicked: boolean;
  attempted: boolean;
}

export function shouldAutoGuest(c: AutoGuestContext): boolean {
  return c.available && !c.savedProvider && !c.done && !c.direct && !c.userPicked && !c.attempted;
}

// ---- providers ------------------------------------------------------------------------------------------

export interface ProviderPreset {
  id: string;
  // "guest" is not a provider of your own: the IsoCode service gives a free quota, more after signing in
  kind: "provider" | "guest";
  label: string;
  baseUrl: string;
  protocol: "openai" | "anthropic" | "ollama";
  // self-hosted servers speak either dialect, the card lets you pick
  protocols?: ("openai" | "ollama")[];
  models: string[];
  // local providers need no key
  keyless?: boolean;
  // parallel requests the provider usually tolerates
  concurrency: number;
  note: string;
}

// four cards, stacked: two protocols, your own server, and the guest door
export const providerPresets: ProviderPreset[] = [
  { id: "anthropic", kind: "provider", label: "Anthropic", baseUrl: "https://api.anthropic.com", protocol: "anthropic", models: [], concurrency: 3, note: "Endpoint Anthropic, Messages API: Claude и всё, что говорит на этом протоколе" },
  { id: "openai", kind: "provider", label: "OpenAI-протокол", baseUrl: "https://api.openai.com", protocol: "openai", models: [], concurrency: 3, note: "OpenAI и любые совместимые шлюзы: адрес можно заменить на свой" },
  { id: "selfhosted", kind: "provider", label: "Свой сервер", baseUrl: "http://localhost:11434", protocol: "ollama", protocols: ["ollama", "openai"], models: [], keyless: true, concurrency: 1, note: "Ollama, vLLM и другие модели у вас или в вашей сети, без регистрации и ключа" },
  { id: "guest", kind: "guest", label: "Продолжить как гость", baseUrl: "", protocol: "openai", models: [], keyless: true, concurrency: 1, note: "Бесплатная квота на части моделей, привязка по IP. После входа квота больше" },
];

// the name the core stores a provider (and its key variable) under: stable for known ones, host-based for others
export function providerIdFor(preset: ProviderPreset, baseUrl: string): string {
  if (preset.kind === "guest") return "isocode";
  try {
    const host = new URL(baseUrl).hostname;
    if (preset.id === "openai" && host === "api.openai.com") return "openai";
    if (preset.id === "openai") return host.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "").toLowerCase() || "openai";
  } catch {
    // an invalid address is rejected before this is used
  }
  return preset.id;
}

const KEY = "isocode.setup";

export interface SavedSetup {
  done: boolean;
  root: string;
  provider?: string;
  model?: string;
  concurrency?: number;
}

// the api key is deliberately not part of this: it goes to the core once and never lives in webview storage
export function loadSetup(): SavedSetup {
  try {
    const raw = localStorage.getItem(KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<SavedSetup>;
      if (typeof parsed.root === "string") return { done: parsed.done === true, root: parsed.root, provider: parsed.provider, model: parsed.model, concurrency: parsed.concurrency };
    }
  } catch {
    // blocked storage or broken json: behave like a first run
  }
  return { done: false, root: "." };
}

export function saveSetup(next: SavedSetup): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    // the wizard will simply reappear next launch
  }
}

export function resetSetup(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    // nothing to do
  }
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} КБ`;
  return `${(bytes / 1024 / 1024).toFixed(1)} МБ`;
}
