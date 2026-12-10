// stand-in for `harness models ...` and `harness provider ...` in a browser tab (no sidecar). same wire shapes as docs/MODELS.md,
// so the parsing in lib/models.ts and the calls in lib/modelsApi.ts run in both worlds. the config lives in memory: reload resets it.
// never loaded inside the app. it imports nothing from lib/ by value, so scripts/models.test.ts can run it in node.
//
// flags (lib/preview.ts reads them from the address):
//   #/?models=ok | loading | hint | dead | unauthorized | empty | many | local        the list in the chat picker
//   #/settings/model?providers=ok | deadone | none | pulling | pullfail | testfail    the providers screen
//   ok         four providers: isocode (primary, falls back to anthropic), anthropic, ollama-local, openrouter (off)
//   loading    the models list never answers
//   hint       a gateway whose list is the built-in one
//   dead / unauthorized / deadone   anthropic does not answer / does not accept the key (retry fails again)
//   empty / none    no providers at all        many    one provider, 64 models        local   only ollama
//   pulling    a download stops at 45%         pullfail  a download fails at 62%      testfail  the test of an unsaved provider is refused

type Wire = { ok: boolean; [k: string]: unknown };
type Protocol = "openai" | "anthropic" | "ollama" | "openai-responses" | "chatgpt";
type Behavior = "live" | "hint" | "dead" | "unauthorized";
interface Entry { id: string; window: number | null; local?: boolean; cost_multiplier?: number }
interface Flags { chat: string; providers: string }
interface Prov {
  name: string; base_url: string; protocol_type: Protocol; is_active: boolean; default_model: string;
  max_concurrency: number; has_key: boolean; fallback: string; behavior: Behavior; catalog: Entry[];
}

// 0 in tests: no waiting
let pace = 1;
export const setPace = (p: number): void => void (pace = p);
const sleep = (ms: number, signal?: AbortSignal) =>
  new Promise<void>((resolve) => {
    const t = setTimeout(resolve, ms * pace);
    signal?.addEventListener("abort", () => (clearTimeout(t), resolve()), { once: true });
  });

const ISOCODE: Entry[] = [
  { id: "isocode-auto", window: null, cost_multiplier: 0.19 },
  { id: "qwen3.8-flash", window: 131072, cost_multiplier: 0.7 },
  { id: "qwen3.8-coder", window: 262144, cost_multiplier: 1 },
];
const ANTHROPIC: Entry[] = [{ id: "claude-opus-4-1", window: 200000 }, { id: "claude-sonnet-4-5", window: 200000 }, { id: "claude-haiku-4-5", window: 200000 }];
const OPENROUTER: Entry[] = [{ id: "deepseek-v3.2", window: 128000 }, { id: "glm-4.6", window: 200000 }, { id: "kimi-k2", window: 131072 }, { id: "gpt-oss-120b", window: 131072 }];
const OLLAMA: Entry[] = [{ id: "qwen3-coder:30b", window: 32768, local: true }, { id: "llama3.3:70b", window: 131072, local: true }, { id: "gemma3:12b", window: 131072, local: true }];
const HINTED: Entry[] = [{ id: "gpt-4o", window: null }, { id: "gpt-4o-mini", window: null }, { id: "o3-mini", window: null }, { id: "llama-3.3-70b", window: null }, { id: "mistral-large", window: null }];
const VENDORS = ["deepseek", "qwen", "meta-llama", "mistralai", "google", "cohere", "x-ai", "nvidia"];
const NAMES = ["chat-v3", "coder-32b", "instruct-70b", "mini-8b", "reasoner", "flash", "pro-max", "lite"];
const MANY: Entry[] = VENDORS.flatMap((v, i) => NAMES.map((n, j) => ({ id: `${v}/${n}`, window: (i + j) % 5 === 0 ? null : [32768, 65536, 131072, 200000, 1048576][(i * 3 + j) % 5]! })));

const prov = (name: string, base: string, protocol: Protocol, model: string, catalog: Entry[], extra: Partial<Prov> = {}): Prov => ({
  name, base_url: base, protocol_type: protocol, is_active: true, default_model: model, max_concurrency: protocol === "ollama" ? 1 : 3,
  has_key: protocol !== "ollama", fallback: "", behavior: "live", catalog, ...extra,
});

function seed(f: Flags): Prov[] {
  if (f.chat === "empty" || f.providers === "none") return [];
  const iso = prov("isocode", "https://moscow.fragmentzal.store/isocode/api", "openai", "isocode-auto", ISOCODE, { fallback: "anthropic" });
  const claude = prov("anthropic", "https://api.anthropic.com", "anthropic", "claude-sonnet-4-5", ANTHROPIC);
  const local = prov("ollama-local", "http://localhost:11434", "ollama", "qwen3-coder:30b", OLLAMA);
  const router = prov("openrouter", "https://openrouter.ai/api", "openai", "deepseek-v3.2", OPENROUTER, { is_active: false });
  if (f.chat === "many") return [prov("openrouter", "https://openrouter.ai/api", "openai", "deepseek/chat-v3", MANY)];
  if (f.chat === "local") return [local];
  if (f.chat === "hint") return [{ ...iso, fallback: "" }, prov("gateway", "https://llm.corp.example", "openai", "gpt-4o", HINTED, { behavior: "hint" })];
  if (f.chat === "dead") return [{ ...iso, fallback: "" }, { ...claude, behavior: "dead" }];
  if (f.chat === "unauthorized") return [{ ...iso, fallback: "" }, { ...claude, behavior: "unauthorized" }];
  return [iso, f.providers === "deadone" ? { ...claude, behavior: "dead" } : claude, local, router];
}

let cfg: Prov[] | null = null;
// a fresh config for the next call (tests switch flags between cases)
export const resetStub = (): void => void (cfg = null);
const ensure = (f: Flags): Prov[] => (cfg ??= seed(f));

const fail = (reason: string, error: string): Wire => ({ ok: false, reason, error });
// "--name x" and "--name=x"
function flag(args: string[], name: string): string | undefined {
  const i = args.findIndex((a) => a === name || a.startsWith(`${name}=`));
  if (i < 0) return undefined;
  return args[i]!.includes("=") ? args[i]!.slice(name.length + 1) : args[i + 1];
}
const has = (args: string[], name: string) => args.includes(name);
const isLocal = (p: Prov) => p.protocol_type === "ollama" || /^https?:\/\/(localhost|127\.|10\.|192\.168\.)/.test(p.base_url);
const latencyOf = (name: string) => 90 + ([...name].reduce((s, c) => s + c.charCodeAt(0), 0) % 260);

const REASON_ERROR: Record<string, string> = {
  dead: "dial tcp 10.40.0.12:443: connect: connection refused",
  unauthorized: "HTTP 401: invalid x-api-key",
};

function listEntry(p: Prov, primary: string): Record<string, unknown> {
  const base = { name: p.name, protocol: p.protocol_type, active: p.is_active, primary: p.name === primary };
  if (p.behavior === "dead" || p.behavior === "unauthorized") {
    const reason = p.behavior === "dead" ? "unreachable" : "unauthorized";
    return { ...base, reachable: p.behavior !== "dead", source: "none", error: REASON_ERROR[p.behavior], reason, models: [] };
  }
  return {
    ...base, reachable: true, source: p.behavior, error: "", reason: "",
    models: p.catalog.map((m) => ({
      id: m.id,
      window: m.window,
      local: m.local === true || isLocal(p),
      default: m.id === p.default_model,
      ...(m.cost_multiplier !== undefined ? { cost_multiplier: m.cost_multiplier } : {}),
    })),
  };
}

function testReply(probeWanted: boolean, model: string, ok: Entry[], source: "live" | "hint"): Wire {
  const ids = ok.map((m) => m.id);
  const reply: Wire = { ok: true, reachable: true, latency_ms: 0, source, models_count: ids.length, models: ids.slice(0, 50) };
  if (probeWanted) {
    const missing = model === "no-such-model";
    reply.probe = { ok: !missing, ms: missing ? 0 : 640 + (ids.length % 5) * 90, error: missing ? "HTTP 404: model not found" : "" };
  }
  return reply;
}

async function providerTest(args: string[], stdin: string | undefined, f: Flags, list: Prov[]): Promise<Wire> {
  const probe = has(args, "--probe");
  const model = flag(args, "--model") ?? "";
  const name = flag(args, "--name");
  await sleep(name ? 900 : 1300);
  if (name) {
    const p = list.find((x) => x.name === name);
    if (!p) return fail("unknown_provider", `провайдер ${name} не найден`);
    if (p.behavior === "dead") return fail("unreachable", REASON_ERROR.dead!);
    if (p.behavior === "unauthorized") return fail("unauthorized", REASON_ERROR.unauthorized!);
    return { ...testReply(probe, model, p.catalog, p.behavior), latency_ms: latencyOf(p.name) };
  }
  const url = flag(args, "--base-url") ?? "";
  const protocol = (flag(args, "--protocol") ?? "openai") as Protocol;
  if (!/^https?:\/\/[^/\s]+/.test(url)) return fail("bad_url", "адрес должен начинаться с http:// или https://");
  const host = url.replace(/^https?:\/\//, "").split(/[/:]/)[0]!;
  if (host.includes("down")) return fail("unreachable", `dial tcp ${host}:443: connect: connection refused`);
  if (host.includes("slow")) return fail("timeout", "нет ответа за 10 секунд");
  const needsKey = protocol !== "ollama" && !/^(localhost|127\.|10\.|192\.168\.)/.test(host);
  if (f.providers === "testfail" || (needsKey && !stdin?.trim())) return fail("unauthorized", "HTTP 401: invalid api key");
  const catalog = protocol === "anthropic" ? ANTHROPIC : protocol === "ollama" ? OLLAMA : OPENROUTER;
  return { ...testReply(probe, model, catalog, "live"), latency_ms: 140 + (host.length * 17) % 240 };
}

function fallbackProblem(list: Prov[], name: string, target: string): string {
  if (target === name) return "провайдер не может быть запасным сам для себя";
  if (!list.some((p) => p.name === target)) return `запасной провайдер ${target} не найден`;
  for (let at = target, seen = 0; at && seen < 20; at = list.find((p) => p.name === at)?.fallback ?? "", seen++) {
    if (at === name) return "запасные провайдеры замыкаются в цикл";
  }
  return "";
}

function providerSet(args: string[], list: Prov[]): Wire {
  const name = flag(args, "--name") ?? "";
  const p = list.find((x) => x.name === name);
  if (!p) return fail("unknown_provider", `провайдер ${name} не найден`);
  const fb = flag(args, "--fallback");
  if (fb !== undefined) {
    const problem = fallbackProblem(list, name, fb);
    if (problem) return fail("bad_request", problem);
    p.fallback = fb;
  }
  if (has(args, "--no-fallback")) p.fallback = "";
  const model = flag(args, "--model");
  if (model !== undefined) p.default_model = model;
  if (has(args, "--inactive")) p.is_active = false;
  if (has(args, "--active")) p.is_active = true;
  if (has(args, "--primary")) {
    p.is_active = true;
    list.splice(list.indexOf(p), 1);
    list.unshift(p);
  }
  return { ok: true, provider: name };
}

function providerRemove(args: string[], list: Prov[]): Wire {
  const name = flag(args, "--name") ?? "";
  const at = list.findIndex((p) => p.name === name);
  if (at < 0) return fail("unknown_provider", `провайдер ${name} не найден`);
  list.splice(at, 1);
  const cleared = list.filter((p) => p.fallback === name);
  cleared.forEach((p) => (p.fallback = ""));
  return { ok: true, removed: name, fallbacks_cleared: cleared.map((p) => p.name), active_left: list.filter((p) => p.is_active).length };
}

// ollama pull: ndjson lines through `emit`, then the closing envelope as the return value
async function modelsPull(args: string[], f: Flags, list: Prov[], emit: (line: string) => void, signal?: AbortSignal): Promise<Wire> {
  const name = flag(args, "--provider") ?? "";
  const model = flag(args, "--model") ?? "";
  const p = list.find((x) => x.name === name);
  if (!p) return fail("unknown_provider", `провайдер ${name} не найден`);
  if (p.protocol_type !== "ollama") return fail("unsupported", "models pull работает только с ollama");
  if (!/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/.test(model)) return fail("bad_request", "недопустимое название модели");
  const line = (status: string, completed: number, total: number) => emit(JSON.stringify({ event: "progress", status, completed, total }));
  const total = 4_100_000_000;
  line("pulling manifest", 0, 0);
  await sleep(700, signal);
  const stopAt = f.providers === "pulling" ? 0.45 : f.providers === "pullfail" ? 0.62 : 1;
  for (let i = 0; i <= 50 && !signal?.aborted; i++) {
    const share = i / 50;
    if (share > stopAt) break;
    line("downloading", Math.round(total * share), total);
    await sleep(170, signal);
  }
  if (signal?.aborted) return fail("cancelled", "скачивание отменено");
  if (f.providers === "pulling") {
    await sleep(600_000, signal);
    return fail("cancelled", "скачивание отменено");
  }
  if (f.providers === "pullfail") return fail("pull_failed", "max retries exceeded: Get \"https://registry.ollama.ai/v2/library/blobs\": unexpected EOF");
  line("verifying sha256 digest", total, total);
  await sleep(500, signal);
  line("writing manifest", total, total);
  await sleep(350, signal);
  if (!p.catalog.some((m) => m.id === model)) p.catalog.push({ id: model, window: 32768, local: true });
  return { ok: true, model };
}

export interface ModelsStubHooks {
  emit?: (line: string) => void;
  signal?: AbortSignal;
}

export async function mockModels(args: string[], stdin: string | undefined, flags: Flags, hooks: ModelsStubHooks = {}): Promise<Wire> {
  const list = ensure(flags);
  const [group, verb] = args;
  if (group === "models" && verb === "list") {
    // the loading preview: the core never answers
    if (flags.chat === "loading") await sleep(600_000);
    const wanted = flag(args, "--provider");
    const picked = wanted ? list.filter((p) => p.name === wanted) : list.filter((p) => p.is_active);
    if (wanted && picked.length === 0) return fail("unknown_provider", `провайдер ${wanted} не найден`);
    await sleep(wanted ? 1100 : 750);
    const primary = list.find((p) => p.is_active)?.name ?? "";
    return { ok: true, providers: picked.map((p) => listEntry(p, primary)) };
  }
  if (group === "models" && verb === "pull") return modelsPull(args, flags, list, hooks.emit ?? (() => undefined), hooks.signal);
  if (group === "provider" && verb === "list") {
    await sleep(120);
    return { ok: true, providers: list.map(({ behavior: _b, catalog: _c, ...row }) => row) };
  }
  if (group === "provider" && verb === "test") return providerTest(args, stdin, flags, list);
  if (group === "provider" && verb === "set") {
    await sleep(350);
    return providerSet(args, list);
  }
  if (group === "provider" && verb === "remove") {
    await sleep(450);
    return providerRemove(args, list);
  }
  return fail("core_error", `неизвестная команда ${args.join(" ")}`);
}

// `harness provider add`, used by lib/api.ts runProviderAdd in a browser tab
export function mockProviderAdd(input: { name: string; baseUrl: string; protocol: Protocol; model: string; key: string; maxConcurrency: number; keepOthers?: boolean }, flags: Flags): void {
  const list = ensure(flags);
  if (!input.keepOthers) list.forEach((p) => (p.is_active = false));
  const catalog = input.protocol === "anthropic" ? ANTHROPIC : input.protocol === "ollama" ? OLLAMA : OPENROUTER;
  const fresh = prov(input.name, input.baseUrl, input.protocol, input.model, structuredClone(catalog), { max_concurrency: input.maxConcurrency, has_key: Boolean(input.key) });
  const at = list.findIndex((p) => p.name === input.name);
  if (at >= 0) list[at] = fresh;
  else list.push(fresh);
}
