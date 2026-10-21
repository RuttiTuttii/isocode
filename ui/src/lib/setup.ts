// first-run setup: what the steps are, what gets remembered, which providers are offered.
// no ui here, Onboarding.svelte (and whatever it grows into) only renders this state.

export type StepId = "welcome" | "system" | "project" | "provider" | "environment" | "sandbox" | "done";

export const steps: { id: StepId; title: string; hint: string }[] = [
  { id: "welcome", title: "Добро пожаловать", hint: "что здесь произойдёт" },
  { id: "system", title: "Система", hint: "проверка этого компьютера" },
  { id: "project", title: "Проект", hint: "папка и локальное хранилище" },
  { id: "provider", title: "Модель", hint: "провайдер, модель и ключ" },
  { id: "environment", title: "Среда", hint: "связь с провайдером и проект" },
  { id: "sandbox", title: "Песочница", hint: "изоляция команд агента" },
  { id: "done", title: "Готово", hint: "можно работать" },
];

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
