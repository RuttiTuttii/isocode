// models and providers: types, reading the core's answers, the menu model, texts, the choice per project.
// pure (no dom, no tauri), scripts/models.test.ts covers it. contract: docs/MODELS.md, screens: docs/design/MODELS_SCREENS.md

import type { Store } from "./settings";

export const efforts = [
  { id: "low", label: "низкий", hint: "быстро, без долгих раздумий" },
  { id: "medium", label: "средний", hint: "баланс скорости и глубины" },
  { id: "high", label: "высокий", hint: "дольше думает, меньше ошибок" },
  { id: "max", label: "максимум", hint: "самое глубокое рассуждение" },
] as const;

// ---- shapes -------------------------------------------------------------------------------------------------

export type Protocol = "openai" | "anthropic" | "ollama" | "openai-responses" | "chatgpt";
// live: the server gave the list; hint: the server answered but the list is the app's built-in one; none: no answer
export type Source = "live" | "hint" | "none";

export interface ModelEntry {
  id: string;
  // context window in tokens, null when the server does not say
  window: number | null;
  local: boolean;
  isDefault: boolean;
  costMultiplier?: number;
  supportsReasoning?: boolean;
  reasoningEfforts?: string[];
}

export interface ProviderModels {
  name: string;
  protocol: Protocol;
  active: boolean;
  primary: boolean;
  reachable: boolean;
  source: Source;
  reason: string;
  error: string;
  models: ModelEntry[];
}

export interface ProviderRow {
  name: string;
  baseUrl: string;
  protocol: Protocol;
  active: boolean;
  defaultModel: string;
  maxConcurrency: number;
  hasKey: boolean;
  // name of the provider that takes over, "" for none
  fallback: string;
}

export interface CoreFailure {
  ok: false;
  reason: string;
  error: string;
}

export interface Selection {
  provider: string;
  model: string;
}

// the server's text is untrusted: no more than this many models in all, ids and texts are capped
export const MAX_MODELS = 500;
export const MAX_ID = 200;
export const MAX_TEXT = 300;

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);
// control characters and the invisible bidi marks that can disguise a text
const INVISIBLE = /[\u0000-\u001f\u007f-\u009f​-‏‪-‮⁦-⁩]/;
const INVISIBLE_ALL = new RegExp(INVISIBLE.source, "g");

// text from a server or from the core's error: one line, no control characters, capped
export function cleanText(value: unknown, max = MAX_TEXT): string {
  if (typeof value !== "string") return "";
  const text = value.replace(INVISIBLE_ALL, " ").replace(/\s+/g, " ").trim();
  return text.length > max ? `${text.slice(0, max - 1)}…` : text;
}

// an id is used as is or not at all: a cut or cleaned id would name another model
function cleanId(value: unknown): string | null {
  if (typeof value !== "string" || value.length === 0 || value.length > MAX_ID) return null;
  if (INVISIBLE.test(value) || value !== value.trim()) return null;
  return value;
}

const asProtocol = (v: unknown): Protocol => (v === "anthropic" || v === "ollama" || v === "openai-responses" || v === "chatgpt" ? v : "openai");

export function parseFailure(wire: unknown): CoreFailure {
  const p = isObj(wire) ? wire : {};
  const reason = typeof p.reason === "string" && p.reason ? cleanText(p.reason, 40) : "core_error";
  return { ok: false, reason, error: cleanText(p.error) || reasonText(reason) };
}

const BAD_SHAPE: CoreFailure = { ok: false, reason: "bad_shape", error: "Ответ ядра не удалось разобрать" };

// `harness models list --json`
export function parseModelsList(wire: unknown): { ok: true; providers: ProviderModels[] } | CoreFailure {
  if (!isObj(wire) || wire.ok === false) return parseFailure(wire);
  if (wire.ok !== true || !Array.isArray(wire.providers)) return BAD_SHAPE;
  let room = MAX_MODELS;
  const providers: ProviderModels[] = [];
  for (const raw of wire.providers) {
    if (!isObj(raw)) continue;
    const name = cleanText(raw.name, 80);
    if (!name) continue;
    const source: Source = raw.source === "live" || raw.source === "hint" ? raw.source : "none";
    const models: ModelEntry[] = [];
    if (source !== "none" && Array.isArray(raw.models)) {
      for (const m of raw.models) {
        if (room <= 0) break;
        const entry: Record<string, unknown> = isObj(m) ? m : { id: m };
        const id = cleanId(entry.id);
        if (id === null) continue;
        const window = typeof entry.window === "number" && Number.isInteger(entry.window) && entry.window > 0 ? entry.window : null;
        const item: ModelEntry = { id, window, local: entry.local === true, isDefault: entry.default === true };
        const mult = typeof entry.cost_multiplier === "number" && Number.isFinite(entry.cost_multiplier) && entry.cost_multiplier > 0 && entry.cost_multiplier <= 100
          ? entry.cost_multiplier
          : undefined;
        if (mult !== undefined) item.costMultiplier = mult;
        if (entry.supports_reasoning === true) item.supportsReasoning = true;
        if (Array.isArray(entry.reasoning_efforts)) {
          const effortsList = entry.reasoning_efforts.map((v) => cleanText(v, 24)).filter(Boolean);
          if (effortsList.length) item.reasoningEfforts = effortsList;
        }
        models.push(item);
        room -= 1;
      }
    }
    providers.push({
      name,
      protocol: asProtocol(raw.protocol),
      active: raw.active !== false,
      primary: raw.primary === true,
      reachable: raw.reachable === true,
      source,
      reason: source === "none" ? cleanText(raw.reason, 40) || "unreachable" : "",
      error: cleanText(raw.error),
      models,
    });
  }
  return { ok: true, providers };
}

// `harness provider list --json`; the field names of the saved config (protocol_type, is_active) are read too
export function parseProviderList(wire: unknown): { ok: true; providers: ProviderRow[] } | CoreFailure {
  if (!isObj(wire) || wire.ok === false) return parseFailure(wire);
  if (wire.ok !== true || !Array.isArray(wire.providers)) return BAD_SHAPE;
  const providers: ProviderRow[] = [];
  for (const raw of wire.providers) {
    if (!isObj(raw)) continue;
    const name = cleanText(raw.name, 80);
    if (!name) continue;
    const conc = Number(raw.max_concurrency);
    providers.push({
      name,
      baseUrl: cleanText(raw.base_url, 300),
      protocol: asProtocol(raw.protocol ?? raw.protocol_type),
      active: (raw.active ?? raw.is_active) !== false,
      defaultModel: cleanText(raw.default_model, MAX_ID),
      maxConcurrency: Number.isInteger(conc) && conc >= 1 ? conc : 1,
      hasKey: raw.has_key === true,
      fallback: cleanText(raw.fallback, 80),
    });
  }
  return { ok: true, providers };
}

// the first active provider in the config is the primary one everywhere the core gets no --provider
export const primaryName = (rows: ProviderRow[]): string => rows.find((r) => r.active)?.name ?? "";

// ---- addresses ----------------------------------------------------------------------------------------------

// host and port without the scheme, the path and any user:password@ part
export function hostOf(url: string): string {
  try {
    return new URL(url).host.slice(0, 80);
  } catch {
    return url.replace(/^[a-z]+:\/\//i, "").replace(/^[^/]*@/, "").split(/[/?#]/)[0]!.slice(0, 80);
  }
}

// the core's rule for `local`: ollama, localhost, 127.0.0.0/8, [::1] and private networks
export function isLocalUrl(url: string): boolean {
  let host = "";
  try {
    host = new URL(url).hostname.toLowerCase().replace(/^\[|\]$/g, "");
  } catch {
    return false;
  }
  if (host === "localhost" || host === "::1" || host.endsWith(".localhost")) return true;
  const m = /^(\d{1,3})\.(\d{1,3})\.\d{1,3}\.\d{1,3}$/.exec(host);
  if (!m) return false;
  const a = Number(m[1]);
  const b = Number(m[2]);
  return a === 127 || a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168);
}

export const isLocalProvider = (row: Pick<ProviderRow, "protocol" | "baseUrl">): boolean => row.protocol === "ollama" || isLocalUrl(row.baseUrl);

export function validUrl(url: string): boolean {
  try {
    const u = new URL(url.trim());
    return (u.protocol === "http:" || u.protocol === "https:") && u.hostname !== "";
  } catch {
    return false;
  }
}

export const PROTOCOL_LABEL: Record<Protocol, string> = {
  openai: "OpenAI-протокол", anthropic: "Anthropic", ollama: "Ollama", "openai-responses": "OpenAI Responses", chatgpt: "Вход через ChatGPT",
};

// the name a new provider is saved under: `provider add` replaces an entry of the same name, so a taken one gets -2, -3
export function uniqueProviderName(base: string, taken: string[]): string {
  const root = base || "provider";
  if (!taken.includes(root)) return root;
  for (let n = 2; n < 100; n++) if (!taken.includes(`${root}-${n}`)) return `${root}-${n}`;
  return `${root}-${taken.length + 1}`;
}

// the name a provider added in the settings is saved under, before uniqueness: anthropic, openai (or the host), ollama-local, ...
export function suggestName(preset: "anthropic" | "openai" | "selfhosted", protocol: Protocol, url: string): string {
  if (preset === "anthropic") return "anthropic";
  const host = hostOf(url).replace(/:\d+$/, "");
  const slug = host.replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "").toLowerCase();
  if (preset === "openai") return host === "api.openai.com" || !slug ? "openai" : slug;
  const kind = protocol === "ollama" ? "ollama" : "local";
  return isLocalUrl(url) && (host === "localhost" || host === "127.0.0.1") ? (kind === "ollama" ? "ollama-local" : "local") : `${kind}-${slug || "server"}`;
}

// ---- numbers and texts --------------------------------------------------------------------------------------

const trimmed = (n: number): string => n.toFixed(1).replace(/\.0$/, "").replace(".", ",");

// 32768 -> "32K", 200000 -> "200K", 1048576 -> "1M", 1500000 -> "1,5M"; null (unknown) -> ""
export function formatWindow(n: number | null): string {
  if (n === null || !(n > 0)) return "";
  // 32768 is "32K" and 128000 is "128K": binary only for exact powers of two
  const base = n >= 1024 && Number.isInteger(Math.log2(n)) ? 1024 : 1000;
  if (n >= base * base) return `${trimmed(n / (base * base))}M`;
  if (n >= base) return `${trimmed(n / base)}K`;
  return String(n);
}

export const windowTitle = (n: number): string => `Окно контекста: ${n.toLocaleString("ru-RU")} токенов`;

export function formatMultiplier(m: number | undefined): string {
  if (m === undefined || !(m > 0) || m === 1) return "";
  return `${String(Number(m.toFixed(2))).replace(".", ",")}×`;
}

export function formatSize(bytes: number): string {
  if (!(bytes > 0)) return "0 Б";
  if (bytes < 1024) return `${Math.round(bytes)} Б`;
  if (bytes < 1024 ** 2) return `${Math.round(bytes / 1024)} КБ`;
  if (bytes < 1024 ** 3) return `${trimmed(bytes / 1024 ** 2)} МБ`;
  return `${(bytes / 1024 ** 3).toFixed(2).replace(".", ",")} ГБ`;
}

export const HINT_TEXT = "Список встроен в приложение: сервер своего не отдал, и этот может не совпадать с тем, что есть на сервере.";

const REASONS: Record<string, string> = {
  unreachable: "Сервер не отвечает",
  unauthorized: "Ключ не принят",
  timeout: "Сервер слишком долго отвечает",
  bad_response: "Сервер ответил не так, как ожидалось",
  bad_url: "Адрес не подходит: нужен http:// или https://",
  unsupported: "Скачивание работает только для Ollama",
  bad_request: "Запрос не подошёл ядру",
  unknown_provider: "Такого провайдера нет в настройках",
  pull_failed: "Сервер не смог скачать модель",
  cancelled: "Скачивание отменено",
};

export function reasonText(reason: string): string {
  return REASONS[reason] ?? "Не удалось получить список";
}

// what to do about a reason, one short sentence
export function reasonHint(reason: string): string {
  switch (reason) {
    case "unreachable": return "Проверьте адрес и запущен ли сервер, потом повторите.";
    case "unauthorized": return "Проверьте ключ в настройках провайдера.";
    case "timeout": return "Повторите позже или проверьте сеть.";
    case "bad_url": return "Адрес должен начинаться с http:// или https://.";
    default: return "";
  }
}

export type ProviderState = "live" | "hint" | "dead";
export const providerState = (p: Pick<ProviderModels, "source">): ProviderState => (p.source === "live" ? "live" : p.source === "hint" ? "hint" : "dead");

export const STATE_WORD: Record<ProviderState, string> = { live: "список получен", hint: "встроенный список", dead: "нет ответа" };

// ---- the menu of the chat picker ----------------------------------------------------------------------------

export type MenuItem =
  | { kind: "model"; key: string; provider: string; entry: ModelEntry }
  | { kind: "retry"; key: string; provider: string };

export interface MenuGroup {
  provider: ProviderModels;
  items: MenuItem[];
  // every model of the group is local: the badge goes to the header, not to each row
  allLocal: boolean;
}

// a filter box appears above this many models
export const FILTER_MIN = 8;

export const modelCount = (providers: ProviderModels[]): number => providers.reduce((sum, p) => sum + p.models.length, 0);
export const needsFilter = (providers: ProviderModels[]): boolean => modelCount(providers) > FILTER_MIN;

// the groups as the menu draws them. the query matches a model id or a provider name; a group with nothing left is dropped
export function buildMenu(providers: ProviderModels[], query = ""): MenuGroup[] {
  const q = query.trim().toLowerCase();
  const groups: MenuGroup[] = [];
  for (const p of providers) {
    const byName = !q || p.name.toLowerCase().includes(q);
    const items: MenuItem[] = [];
    if (p.source === "none") {
      if (byName) items.push({ kind: "retry", key: `${p.name}\u0000retry`, provider: p.name });
    } else {
      for (const entry of p.models) {
        if (byName || entry.id.toLowerCase().includes(q)) items.push({ kind: "model", key: `${p.name}\u0000${entry.id}`, provider: p.name, entry });
      }
    }
    if (items.length === 0 && q) continue;
    groups.push({ provider: p, items, allLocal: p.models.length > 0 && p.models.every((m) => m.local) });
  }
  return groups;
}

export const flatItems = (groups: MenuGroup[]): MenuItem[] => groups.flatMap((g) => g.items);

// ---- the choice, per project --------------------------------------------------------------------------------

export const selectionKey = (root: string): string => `isocode.model.${root}`;

export const sameSelection = (a: Selection | null, b: Selection | null): boolean => a?.provider === b?.provider && a?.model === b?.model;

// a project without a root has nowhere to keep the choice; blocked storage is the same as nothing saved
export function loadSelection(store: Store | null, root: string): Selection | null {
  if (!store || !root) return null;
  try {
    const raw = store.getItem(selectionKey(root));
    const v: unknown = raw ? JSON.parse(raw) : null;
    if (isObj(v) && typeof v.provider === "string" && typeof v.model === "string" && v.provider && v.model && v.model.length <= MAX_ID) {
      return { provider: v.provider, model: v.model };
    }
  } catch {
    // broken json counts as nothing saved
  }
  return null;
}

export function saveSelection(store: Store | null, root: string, sel: Selection): boolean {
  if (!store || !root) return false;
  try {
    store.setItem(selectionKey(root), JSON.stringify(sel));
    return true;
  } catch {
    return false;
  }
}

function pickIn(p: ProviderModels): Selection | null {
  const model = p.models.find((m) => m.isDefault) ?? p.models[0];
  return model ? { provider: p.name, model: model.id } : null;
}

// the primary provider's default model; if it has no list, the first model of the first provider that has one (live before hint)
export function defaultSelection(providers: ProviderModels[]): Selection | null {
  const primary = providers.find((p) => p.primary);
  const first = (state: ProviderState) => providers.find((p) => providerState(p) === state && p.models.length > 0);
  const chosen = (primary && primary.models.length > 0 ? primary : undefined) ?? first("live") ?? first("hint");
  return chosen ? pickIn(chosen) : null;
}

// same idea from the saved config alone, before any list has arrived
export function defaultFromRows(rows: ProviderRow[]): Selection | null {
  const row = rows.find((r) => r.active);
  return row ? { provider: row.name, model: row.defaultModel } : null;
}

export interface Resolved {
  selection: Selection | null;
  // non-empty when the saved choice no longer exists and another one was taken
  notice: string;
}

// the saved choice against the lists that came back. a provider that did not answer cannot disprove a model, so it stays;
// a model missing from a live list, or a provider that is gone, is stale and falls back to the default with a notice
export function resolveSelection(saved: Selection | null, providers: ProviderModels[]): Resolved {
  const fallback = defaultSelection(providers);
  if (!saved) return { selection: fallback, notice: "" };
  const p = providers.find((x) => x.name === saved.provider);
  const stale = !p || (p.source === "live" && !p.models.some((m) => m.id === saved.model));
  if (!stale) return { selection: saved, notice: "" };
  const lost = `Модель «${saved.model}» (${saved.provider}) больше недоступна`;
  return { selection: fallback, notice: fallback ? `${lost}. Выбрана «${fallback.model}».` : `${lost}.` };
}

// what the run is started with: the saved choice if its provider is still active, else the primary provider's default
export function runSelection(saved: Selection | null, rows: ProviderRow[]): Selection | null {
  if (saved && rows.some((r) => r.active && r.name === saved.provider)) return saved;
  return defaultFromRows(rows);
}

// offline (template stubs, no model) is on only when nothing can answer: an explicit override wins, an unknown count is not "none"
export const resolveOffline = (override: boolean | null, activeCount: number | null): boolean => override ?? activeCount === 0;

// the flags `worker run|fix` and `clarify` take for the choice. the offline mode needs no provider
export function modelArgs(c: { offline: boolean | null; provider: string; model: string }): string[] {
  if (c.offline) return ["--offline"];
  const args: string[] = [];
  if (c.provider) args.push("--provider", c.provider);
  if (c.model) args.push("--model", c.model);
  return args;
}

// ---- providers screen ---------------------------------------------------------------------------------------

// what removing or switching off a provider leaves behind
export function impactOf(rows: ProviderRow[], name: string): { activeLeft: number; wasPrimary: boolean; dependents: string[] } {
  return {
    activeLeft: rows.filter((r) => r.active && r.name !== name).length,
    wasPrimary: primaryName(rows) === name,
    dependents: rows.filter((r) => r.fallback === name).map((r) => r.name),
  };
}

// who may be the fallback of `name`: anyone else, except a provider whose own chain ends at `name` (the core refuses a cycle)
export function fallbackChoices(rows: ProviderRow[], name: string): { name: string; disabled: boolean }[] {
  const leadsBack = (start: string): boolean => {
    const seen = new Set<string>();
    for (let at = start; at && !seen.has(at); at = rows.find((r) => r.name === at)?.fallback ?? "") {
      if (at === name) return true;
      seen.add(at);
    }
    return false;
  };
  return rows.filter((r) => r.name !== name).map((r) => ({ name: r.name, disabled: leadsBack(r.name) }));
}

// the models offered for a provider's default: the live list, else what the last check saw, plus the current value
export function modelOptions(live: string[] | undefined, checked: string[] | undefined, current: string): string[] {
  const list = live && live.length > 0 ? live : (checked ?? []);
  return current && !list.includes(current) ? [current, ...list] : [...list];
}

export interface TestOk {
  ok: true;
  reachable: boolean;
  latencyMs: number;
  source: Source;
  modelsCount: number;
  models: string[];
  probe: { ok: boolean; ms: number; error: string } | null;
}

// `harness provider test --json`
export function parseTestResult(wire: unknown): TestOk | CoreFailure {
  if (!isObj(wire) || wire.ok === false) return parseFailure(wire);
  if (wire.ok !== true) return BAD_SHAPE;
  const models = (Array.isArray(wire.models) ? wire.models : []).map(cleanId).filter((id): id is string => id !== null).slice(0, 50);
  const count = Number(wire.models_count);
  const probe = isObj(wire.probe) ? { ok: wire.probe.ok === true, ms: Math.max(0, Math.round(Number(wire.probe.ms) || 0)), error: cleanText(wire.probe.error) } : null;
  return {
    ok: true,
    reachable: wire.reachable !== false,
    latencyMs: Math.max(0, Math.round(Number(wire.latency_ms) || 0)),
    source: wire.source === "hint" ? "hint" : wire.source === "none" ? "none" : "live",
    modelsCount: Number.isInteger(count) && count >= 0 ? count : models.length,
    models,
    probe,
  };
}

export const modelsWord = (n: number): string => (n % 10 === 1 && n % 100 !== 11 ? "модель" : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14) ? "модели" : "моделей");

// the line under "Проверить": what came back, in words
export function testSummary(t: TestOk): string {
  const list = t.source === "hint" ? "встроенный список" : `${t.modelsCount} ${modelsWord(t.modelsCount)}`;
  return `Сервер отвечает за ${t.latencyMs} мс · ${list}`;
}

// ---- downloading a model (ollama) ---------------------------------------------------------------------------

const MODEL_NAME = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/;

// "" when the name is fine; the same rule the core applies before it touches the network
export function validateModelName(name: string): string {
  if (!name) return "Введите название модели, например qwen2.5:7b.";
  if (name.length > 128) return "Название не длиннее 128 символов.";
  if (!MODEL_NAME.test(name)) return "Название начинается с буквы или цифры, дальше буквы, цифры и . _ : / -";
  return "";
}

export interface PullProgress {
  status: string;
  completed: number;
  total: number;
}

export type PullLine = { kind: "progress"; progress: PullProgress } | { kind: "result"; payload: { ok: boolean; [k: string]: unknown } };

// one stdout line of `models pull`: a progress event, the closing envelope, or noise (null)
export function parsePullLine(line: string): PullLine | null {
  const text = line.trim();
  if (!text.startsWith("{")) return null;
  let v: unknown;
  try {
    v = JSON.parse(text);
  } catch {
    return null;
  }
  if (!isObj(v)) return null;
  if (v.event === "progress") {
    const num = (x: unknown) => (typeof x === "number" && Number.isFinite(x) && x > 0 ? x : 0);
    return { kind: "progress", progress: { status: cleanText(v.status, 80), completed: num(v.completed), total: num(v.total) } };
  }
  if (typeof v.ok === "boolean") return { kind: "result", payload: v as { ok: boolean } };
  return null;
}

// null while the total is unknown (the manifest step): the bar then runs back and forth
export function pullPercent(p: PullProgress | null): number | null {
  if (!p || !(p.total > 0)) return null;
  return Math.min(100, Math.max(0, Math.floor((p.completed * 100) / p.total)));
}

const PULL_STATUS: [RegExp, string][] = [
  // "writing manifest" must be read before "pulling manifest"
  [/writing/i, "Записываем модель"],
  [/verifying|digest/i, "Проверяем контрольную сумму"],
  [/manifest/i, "Получаем описание модели"],
  [/success/i, "Готово"],
  [/pulling|downloading/i, "Скачиваем"],
];

export function pullStatus(status: string): string {
  return PULL_STATUS.find(([re]) => re.test(status))?.[1] ?? (status ? cleanText(status, 60) : "Подключаемся к серверу");
}

// "1,20 ГБ из 4,10 ГБ · 29%" while the size is known, the stage name before that
export function pullText(p: PullProgress | null): string {
  const pct = pullPercent(p);
  if (!p || pct === null) return pullStatus(p?.status ?? "");
  return `${formatSize(p.completed)} из ${formatSize(p.total)} · ${pct}%`;
}

// what a screen reader hears: the stage, and every fifth of the download rather than every chunk
export function pullAnnouncement(p: PullProgress | null): string {
  const pct = pullPercent(p);
  if (!p || pct === null) return `${pullStatus(p?.status ?? "")}.`;
  return `Скачано ${Math.floor(pct / 20) * 20} процентов.`;
}

// ---- browser preview flags ----------------------------------------------------------------------------------

export const CHAT_PREVIEWS = ["ok", "loading", "hint", "dead", "unauthorized", "empty", "many", "local"] as const;
export const PROVIDER_PREVIEWS = ["ok", "deadone", "none", "pulling", "pullfail", "testfail"] as const;
export type ChatPreview = (typeof CHAT_PREVIEWS)[number];
export type ProviderPreview = (typeof PROVIDER_PREVIEWS)[number];

export interface ModelsPreview {
  chat: ChatPreview;
  providers: ProviderPreview;
  // open a flow right away: the add dialog, the download panel, the delete confirm
  open: "" | "add" | "pull" | "delete";
  // fill the flow with demo values and press its first button
  go: boolean;
}

// #/?models=hint   #/settings/model?providers=pullfail&open=pull&go
export function parseModelsPreview(hash: string): ModelsPreview {
  const q = new URLSearchParams(hash.split("?")[1] ?? "");
  const chat = q.get("models");
  const providers = q.get("providers");
  const open = q.get("open");
  return {
    chat: (CHAT_PREVIEWS as readonly string[]).includes(chat ?? "") ? (chat as ChatPreview) : "ok",
    providers: (PROVIDER_PREVIEWS as readonly string[]).includes(providers ?? "") ? (providers as ProviderPreview) : "ok",
    open: open === "add" || open === "pull" || open === "delete" ? open : "",
    go: q.has("go"),
  };
}
