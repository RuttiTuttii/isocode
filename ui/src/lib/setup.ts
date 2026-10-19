// first-run setup: what the steps are, what gets remembered, which providers are offered.
// no ui here, Onboarding.svelte (and whatever it grows into) only renders this state.

export type StepId = "welcome" | "environment" | "project" | "provider" | "sandbox" | "done";

export const steps: { id: StepId; title: string; hint: string }[] = [
  { id: "welcome", title: "Добро пожаловать", hint: "что здесь произойдёт" },
  { id: "project", title: "Проект", hint: "папка и локальное хранилище" },
  { id: "provider", title: "Модель", hint: "провайдер, модель и ключ" },
  { id: "environment", title: "Среда", hint: "проверка связи и контейнерного исполнителя" },
  { id: "sandbox", title: "Песочница", hint: "образ для изолированных команд" },
  { id: "done", title: "Готово", hint: "можно работать" },
];

export interface ProviderPreset {
  id: string;
  label: string;
  baseUrl: string;
  protocol: "openai" | "anthropic" | "ollama";
  models: string[];
  // local providers need no key
  keyless?: boolean;
  // the address must be typed by the user (no sensible default)
  customUrl?: boolean;
  // parallel requests the provider usually tolerates
  concurrency: number;
  note: string;
}

export const providerPresets: ProviderPreset[] = [
  { id: "openai", label: "OpenAI", baseUrl: "https://api.openai.com", protocol: "openai", models: [], concurrency: 3, note: "официальный API" },
  { id: "anthropic", label: "Anthropic", baseUrl: "https://api.anthropic.com", protocol: "anthropic", models: [], concurrency: 3, note: "Claude через Messages API" },
  { id: "ollama", label: "Ollama", baseUrl: "http://localhost:11434", protocol: "ollama", models: [], keyless: true, concurrency: 1, note: "локальные модели, без сети и ключа" },
  {
    id: "custom",
    label: "Другой, OpenAI-совместимый",
    baseUrl: "",
    protocol: "openai",
    models: [],
    customUrl: true,
    concurrency: 3,
    note: "любой прокси или шлюз с /v1/chat/completions: укажите адрес без /v1",
  },
];

// the name the core stores the provider (and its key variable) under: stable for known ones, host-based for custom
export function providerIdFor(preset: ProviderPreset, baseUrl: string): string {
  if (!preset.customUrl) return preset.id;
  try {
    const host = new URL(baseUrl).hostname.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "").toLowerCase();
    return host || preset.id;
  } catch {
    return preset.id;
  }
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
