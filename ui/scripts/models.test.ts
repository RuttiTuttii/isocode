// models and providers: reading the core's answers, the menu, window and size texts, reasons, the choice per project, name
// validation, the download stream, the preview flags, and the browser stub answering in the same wire shapes
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  FILTER_MIN, MAX_ID, MAX_MODELS, buildMenu, cleanText, defaultFromRows, defaultSelection, fallbackChoices, flatItems, formatSize, formatWindow,
  hostOf, impactOf, isLocalProvider, isLocalUrl, loadSelection, modelArgs, modelOptions, needsFilter, parseModelsList, parseModelsPreview,
  parseProviderList, parsePullLine, parseTestResult, primaryName, pullAnnouncement, pullPercent, pullStatus, pullText, reasonHint, reasonText,
  resolveOffline, resolveSelection, runSelection, saveSelection, selectionKey, suggestName, testSummary, uniqueProviderName, validUrl,
  validateModelName, HINT_TEXT,
  type ProviderModels, type ProviderRow, type Selection,
} from "../src/lib/models.ts";
import { LineSplitter } from "../src/lib/gitfix.ts";
import { mockModels, mockProviderAdd, resetStub, setPace } from "../src/mocks/models-stub.ts";
import type { Store } from "../src/lib/settings.ts";

const memory = (seed: Record<string, string> = {}): Store & { data: Map<string, string> } => {
  const data = new Map(Object.entries(seed));
  return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => void data.set(k, v), removeItem: (k) => void data.delete(k) };
};

const model = (id: string, extra: Record<string, unknown> = {}) => ({ id, window: null, local: false, default: false, ...extra });
const provider = (name: string, patch: Partial<ProviderModels> = {}, ids: string[] = ["a", "b"]): ProviderModels => ({
  name, protocol: "openai", active: true, primary: false, reachable: true, source: "live", reason: "", error: "",
  models: ids.map((id) => ({ id, window: null, local: false, isDefault: false })), ...patch,
});
const row = (name: string, patch: Partial<ProviderRow> = {}): ProviderRow => ({
  name, baseUrl: `https://${name}.example`, protocol: "openai", active: true, defaultModel: `${name}-m`, maxConcurrency: 3, hasKey: true, fallback: "", ...patch,
});

// ---- the core's answers ---------------------------------------------------------------------------------------

test("a models list keeps the contract fields and grows no others", () => {
  const r = parseModelsList({
    ok: true,
    providers: [{ name: "isocode", protocol: "openai", active: true, primary: true, reachable: true, source: "live", error: "", reason: "", api_key: "sk-secret", models: [{ id: "qwen3.8-flash", window: 131072, local: false, default: true }] }],
  });
  assert.equal(r.ok, true);
  if (!r.ok) return;
  assert.deepEqual(r.providers[0], {
    name: "isocode", protocol: "openai", active: true, primary: true, reachable: true, source: "live", reason: "", error: "",
    models: [{ id: "qwen3.8-flash", window: 131072, local: false, isDefault: true }],
  });
  assert.equal(JSON.stringify(r).includes("secret"), false);
});

test("server text is untrusted: control characters out, over-long ids dropped, the list capped", () => {
  assert.equal(cleanText("line\u0000one\ntwo‮!"), "line one two !");
  assert.equal(cleanText("x".repeat(400), 50).length, 50);
  assert.equal(cleanText(42), "");
  const r = parseModelsList({
    ok: true,
    providers: [{ name: "p", source: "live", models: [model("ok"), model("a".repeat(MAX_ID + 1)), model("bad\u0000id"), model(" padded "), model("fine-2")] }],
  });
  assert.ok(r.ok);
  if (r.ok) assert.deepEqual(r.providers[0]!.models.map((m) => m.id), ["ok", "fine-2"]);
  const many = parseModelsList({ ok: true, providers: [{ name: "p", source: "live", models: Array.from({ length: 900 }, (_, i) => model(`m${i}`)) }, { name: "q", source: "live", models: [model("late")] }] });
  assert.ok(many.ok);
  if (many.ok) assert.equal(many.providers.reduce((n, p) => n + p.models.length, 0), MAX_MODELS);
});

test("window must be a positive integer, a provider without an answer has no models and a reason", () => {
  const r = parseModelsList({
    ok: true,
    providers: [
      { name: "a", source: "live", models: [model("w1", { window: 8192 }), model("w2", { window: 1.5 }), model("w3", { window: -4 }), model("w4", { window: "big" })] },
      { name: "b", source: "none", reason: "unauthorized", error: "HTTP 401", models: [model("ghost")] },
      { name: "c", source: "weird", models: [model("x")] },
    ],
  });
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.deepEqual(r.providers[0]!.models.map((m) => m.window), [8192, null, null, null]);
  assert.deepEqual([r.providers[1]!.models.length, r.providers[1]!.reason, r.providers[1]!.source], [0, "unauthorized", "none"]);
  assert.equal(r.providers[2]!.source, "none");
  assert.equal(r.providers[2]!.reason, "unreachable");
});

test("failures and broken envelopes become failures instead of throwing", () => {
  assert.deepEqual(parseModelsList({ ok: false, reason: "unknown_provider", error: "no provider" }), { ok: false, reason: "unknown_provider", error: "no provider" });
  assert.deepEqual(parseModelsList({ ok: false }), { ok: false, reason: "core_error", error: reasonText("core_error") });
  for (const junk of [null, 5, "x", [], {}, { ok: true }, { ok: true, providers: "no" }]) {
    const r = parseModelsList(junk);
    assert.equal(r.ok, false, JSON.stringify(junk));
  }
});

test("the provider list reads both the contract and the saved-config field names", () => {
  const r = parseProviderList({ ok: true, providers: [
    { name: "a", base_url: "https://a.example", protocol_type: "anthropic", is_active: false, default_model: "m", max_concurrency: 2, has_key: true },
    { name: "b", base_url: "http://localhost:11434", protocol: "ollama", active: true, fallback: "a", max_concurrency: 0 },
    { name: "" },
  ] });
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.equal(r.providers.length, 2);
  assert.deepEqual([r.providers[0]!.protocol, r.providers[0]!.active, r.providers[0]!.defaultModel, r.providers[0]!.fallback], ["anthropic", false, "m", ""]);
  assert.deepEqual([r.providers[1]!.protocol, r.providers[1]!.fallback, r.providers[1]!.maxConcurrency], ["ollama", "a", 1]);
  assert.equal(primaryName(r.providers), "b");
});

// ---- grouping and the menu ------------------------------------------------------------------------------------

test("the menu groups models by provider in the core's order, a silent provider gets one retry row", () => {
  const groups = buildMenu([provider("one"), provider("two", { source: "none", reason: "timeout" }, []), provider("three", { source: "hint" }, ["h"])]);
  assert.deepEqual(groups.map((g) => g.provider.name), ["one", "two", "three"]);
  assert.deepEqual(groups.map((g) => g.items.map((i) => i.kind)), [["model", "model"], ["retry"], ["model"]]);
  assert.equal(flatItems(groups).length, 4);
  assert.equal(new Set(flatItems(groups).map((i) => i.key)).size, 4);
});

test("a group of only local models carries the badge in its header", () => {
  const local = provider("o", { protocol: "ollama" }, []);
  local.models = [{ id: "q", window: 32768, local: true, isDefault: false }];
  assert.equal(buildMenu([local])[0]!.allLocal, true);
  assert.equal(buildMenu([provider("x")])[0]!.allLocal, false);
});

test("the filter matches a model id or a provider name and drops empty groups", () => {
  const ps = [provider("alpha", {}, ["qwen-1", "llama-2"]), provider("beta", { source: "none" }, [])];
  assert.deepEqual(flatItems(buildMenu(ps, "qwen")).map((i) => i.kind === "model" && i.entry.id), ["qwen-1"]);
  // a provider name shows all of its models, and the retry row of a silent one
  assert.equal(flatItems(buildMenu(ps, "ALPHA")).length, 2);
  assert.deepEqual(flatItems(buildMenu(ps, "beta")).map((i) => i.kind), ["retry"]);
  assert.deepEqual(buildMenu(ps, "zzz"), []);
  assert.equal(buildMenu(ps, "  ").length, 2);
});

test("the filter box shows above eight models, not at eight", () => {
  const ids = (n: number) => Array.from({ length: n }, (_, i) => `m${i}`);
  assert.equal(FILTER_MIN, 8);
  assert.equal(needsFilter([provider("p", {}, ids(8))]), false);
  assert.equal(needsFilter([provider("p", {}, ids(5)), provider("q", {}, ids(4))]), true);
});

// ---- numbers and texts ----------------------------------------------------------------------------------------

test("a context window is written short, binary sizes as their round number, unknown as nothing", () => {
  assert.equal(formatWindow(null), "");
  assert.equal(formatWindow(0), "");
  assert.equal(formatWindow(4096), "4K");
  assert.equal(formatWindow(32768), "32K");
  assert.equal(formatWindow(131072), "128K");
  assert.equal(formatWindow(128000), "128K");
  assert.equal(formatWindow(200000), "200K");
  assert.equal(formatWindow(1048576), "1M");
  assert.equal(formatWindow(1000000), "1M");
  assert.equal(formatWindow(1500000), "1,5M");
  assert.equal(formatWindow(512), "512");
});

test("sizes in bytes", () => {
  assert.equal(formatSize(0), "0 Б");
  assert.equal(formatSize(900), "900 Б");
  assert.equal(formatSize(2048), "2 КБ");
  assert.equal(formatSize(5 * 1048576), "5 МБ");
  assert.equal(formatSize(1.5 * 1048576), "1,5 МБ");
  assert.equal(formatSize(4.1 * 1024 ** 3), "4,10 ГБ");
});

test("reasons have a russian text and a hint, an unknown one still says something", () => {
  for (const r of ["unreachable", "unauthorized", "timeout", "bad_response", "bad_url", "unsupported", "unknown_provider"]) {
    assert.match(reasonText(r), /[А-Яа-я]/, r);
  }
  assert.match(reasonText("something_new"), /[А-Яа-я]/);
  assert.match(reasonHint("unauthorized"), /ключ/i);
  assert.equal(reasonHint("something_new"), "");
  assert.match(HINT_TEXT, /встроен/);
  assert.match(HINT_TEXT, /не совпадать/);
});

test("the test result keeps latency, count, ids (at most 50) and a probe that may fail without failing the call", () => {
  const ids = Array.from({ length: 80 }, (_, i) => `m${i}`);
  const r = parseTestResult({ ok: true, reachable: true, latency_ms: 123.4, source: "live", models_count: 80, models: ids, probe: { ok: false, ms: 0, error: "HTTP 429" } });
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.equal(r.latencyMs, 123);
  assert.equal(r.models.length, 50);
  assert.equal(r.modelsCount, 80);
  assert.deepEqual(r.probe, { ok: false, ms: 0, error: "HTTP 429" });
  assert.match(testSummary(r), /123 мс · 80 моделей/);
  assert.equal(parseTestResult({ ok: true, models: ["a"] }).ok && (parseTestResult({ ok: true, models: ["a"] }) as { probe: unknown }).probe, null);
  assert.deepEqual(parseTestResult({ ok: false, reason: "unauthorized", error: "HTTP 401" }), { ok: false, reason: "unauthorized", error: "HTTP 401" });
  assert.match(testSummary({ ...r, source: "hint" }), /встроенный список/);
  assert.match(testSummary({ ...r, modelsCount: 3 }), /3 модели/);
  assert.match(testSummary({ ...r, modelsCount: 1 }), /1 модель/);
});

test("addresses: host without userinfo, local rule of the core, http and https only", () => {
  assert.equal(hostOf("https://user:pass@api.example.com:8443/v1?x=1"), "api.example.com:8443");
  assert.equal(hostOf("not a url"), "not a url");
  for (const u of ["http://localhost:11434", "http://127.0.0.5", "http://10.1.2.3", "http://172.16.0.1", "http://172.31.9.9", "http://192.168.1.5", "http://[::1]:8000", "http://box.localhost"]) assert.equal(isLocalUrl(u), true, u);
  for (const u of ["https://api.openai.com", "http://172.32.0.1", "http://8.8.8.8", "garbage"]) assert.equal(isLocalUrl(u), false, u);
  assert.equal(isLocalProvider({ protocol: "ollama", baseUrl: "https://remote.example" }), true);
  assert.equal(isLocalProvider({ protocol: "openai", baseUrl: "https://remote.example" }), false);
  assert.equal(validUrl("https://a.example"), true);
  assert.equal(validUrl("ftp://a.example"), false);
  assert.equal(validUrl("a.example"), false);
});

// ---- the choice, per project ----------------------------------------------------------------------------------

test("the choice is stored under the project root and read back", () => {
  const store = memory();
  const sel: Selection = { provider: "isocode", model: "qwen3.8-flash" };
  assert.equal(saveSelection(store, "/p/one", sel), true);
  assert.deepEqual(loadSelection(store, "/p/one"), sel);
  assert.equal(loadSelection(store, "/p/two"), null);
  assert.ok(store.data.has(selectionKey("/p/one")));
});

test("with no project, no storage, a broken value or a throwing store nothing is saved and nothing throws", () => {
  const store = memory();
  assert.equal(saveSelection(store, "", { provider: "p", model: "m" }), false);
  assert.equal(store.data.size, 0);
  assert.equal(loadSelection(store, ""), null);
  assert.equal(loadSelection(null, "/p"), null);
  assert.equal(saveSelection(null, "/p", { provider: "p", model: "m" }), false);
  for (const junk of ["{broken", "null", "[]", '{"provider":"p"}', '{"provider":"","model":"m"}', `{"provider":"p","model":"${"x".repeat(MAX_ID + 1)}"}`]) {
    assert.equal(loadSelection(memory({ [selectionKey("/p")]: junk }), "/p"), null, junk);
  }
  const blocked: Store = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("full"); }, removeItem: () => undefined };
  assert.equal(loadSelection(blocked, "/p"), null);
  assert.equal(saveSelection(blocked, "/p", { provider: "p", model: "m" }), false);
});

test("the default is the primary provider's default model, else the first live one, hints last", () => {
  const primary = provider("main", { primary: true }, ["x", "y"]);
  primary.models[1]!.isDefault = true;
  assert.deepEqual(defaultSelection([provider("other"), primary]), { provider: "main", model: "y" });
  // primary silent: the first provider that has models, live before hint
  const dead = provider("main", { primary: true, source: "none" }, []);
  assert.deepEqual(defaultSelection([dead, provider("h", { source: "hint" }, ["hm"]), provider("l", {}, ["lm"])]), { provider: "l", model: "lm" });
  assert.deepEqual(defaultSelection([dead, provider("h", { source: "hint" }, ["hm"])]), { provider: "h", model: "hm" });
  assert.equal(defaultSelection([dead]), null);
  assert.equal(defaultSelection([]), null);
  assert.deepEqual(defaultFromRows([row("off", { active: false }), row("on")]), { provider: "on", model: "on-m" });
  assert.equal(defaultFromRows([row("off", { active: false })]), null);
});

test("a saved choice that still exists is kept, without a notice", () => {
  const ps = [provider("a", { primary: true }, ["m1", "m2"])];
  assert.deepEqual(resolveSelection({ provider: "a", model: "m2" }, ps), { selection: { provider: "a", model: "m2" }, notice: "" });
  assert.deepEqual(resolveSelection(null, ps), { selection: { provider: "a", model: "m1" }, notice: "" });
});

test("a stale choice falls back to the default with a notice: a model gone from a live list, or a provider gone", () => {
  const ps = [provider("a", { primary: true }, ["m1"])];
  const gone = resolveSelection({ provider: "a", model: "retired" }, ps);
  assert.deepEqual(gone.selection, { provider: "a", model: "m1" });
  assert.match(gone.notice, /retired/);
  assert.match(gone.notice, /m1/);
  const lost = resolveSelection({ provider: "removed", model: "x" }, ps);
  assert.deepEqual(lost.selection, { provider: "a", model: "m1" });
  assert.match(lost.notice, /removed/);
  // nothing to fall back to: still a notice, no selection
  const none = resolveSelection({ provider: "removed", model: "x" }, []);
  assert.equal(none.selection, null);
  assert.match(none.notice, /больше недоступна/);
});

test("a provider that did not answer cannot make a choice stale; a hint list cannot either", () => {
  const silent = [provider("a", { source: "none", reason: "unreachable" }, [])];
  assert.deepEqual(resolveSelection({ provider: "a", model: "m" }, silent), { selection: { provider: "a", model: "m" }, notice: "" });
  const hint = [provider("a", { source: "hint" }, ["other"])];
  assert.equal(resolveSelection({ provider: "a", model: "mine" }, hint).notice, "");
});

test("a run starts with the saved choice if its provider is active, else the primary default", () => {
  const rows = [row("on"), row("off", { active: false })];
  assert.deepEqual(runSelection({ provider: "on", model: "x" }, rows), { provider: "on", model: "x" });
  assert.deepEqual(runSelection({ provider: "off", model: "x" }, rows), { provider: "on", model: "on-m" });
  assert.deepEqual(runSelection({ provider: "gone", model: "x" }, rows), { provider: "on", model: "on-m" });
  assert.deepEqual(runSelection(null, rows), { provider: "on", model: "on-m" });
  assert.equal(runSelection(null, []), null);
});

test("offline is on only when nothing is active: an override wins, an unknown count is not none", () => {
  assert.equal(resolveOffline(null, 0), true);
  assert.equal(resolveOffline(null, 2), false);
  assert.equal(resolveOffline(null, null), false);
  assert.equal(resolveOffline(true, 3), true);
  assert.equal(resolveOffline(false, 0), false);
});

test("the worker flags: both provider and model, nothing for an empty choice, only --offline when offline", () => {
  assert.deepEqual(modelArgs({ offline: false, provider: "p", model: "m" }), ["--provider", "p", "--model", "m"]);
  assert.deepEqual(modelArgs({ offline: null, provider: "p", model: "" }), ["--provider", "p"]);
  assert.deepEqual(modelArgs({ offline: false, provider: "", model: "" }), []);
  assert.deepEqual(modelArgs({ offline: true, provider: "p", model: "m" }), ["--offline"]);
});

// ---- providers screen -----------------------------------------------------------------------------------------

test("what a removal leaves behind: active left, the primary, who falls back to it", () => {
  const rows = [row("a"), row("b", { fallback: "a" }), row("c", { active: false })];
  assert.deepEqual(impactOf(rows, "a"), { activeLeft: 1, wasPrimary: true, dependents: ["b"] });
  assert.deepEqual(impactOf([row("only")], "only"), { activeLeft: 0, wasPrimary: true, dependents: [] });
  assert.deepEqual(impactOf(rows, "c"), { activeLeft: 2, wasPrimary: false, dependents: [] });
});

test("a fallback cannot close a cycle, directly or through a chain", () => {
  const rows = [row("a"), row("b", { fallback: "a" }), row("c", { fallback: "b" })];
  assert.deepEqual(fallbackChoices(rows, "a"), [{ name: "b", disabled: true }, { name: "c", disabled: true }]);
  assert.deepEqual(fallbackChoices(rows, "c"), [{ name: "a", disabled: false }, { name: "b", disabled: false }]);
  assert.deepEqual(fallbackChoices([row("solo")], "solo"), []);
});

test("default model options: the live list, else the last check, always with the current value", () => {
  assert.deepEqual(modelOptions(["a", "b"], ["z"], "b"), ["a", "b"]);
  assert.deepEqual(modelOptions([], ["z"], "old"), ["old", "z"]);
  assert.deepEqual(modelOptions(undefined, undefined, "only"), ["only"]);
  assert.deepEqual(modelOptions(undefined, undefined, ""), []);
});

test("a new provider never takes a name that is in use, and gets a readable one", () => {
  assert.equal(uniqueProviderName("openai", []), "openai");
  assert.equal(uniqueProviderName("openai", ["openai"]), "openai-2");
  assert.equal(uniqueProviderName("openai", ["openai", "openai-2"]), "openai-3");
  assert.equal(uniqueProviderName("", []), "provider");
  assert.equal(suggestName("anthropic", "anthropic", "https://api.anthropic.com"), "anthropic");
  assert.equal(suggestName("openai", "openai", "https://api.openai.com"), "openai");
  assert.equal(suggestName("openai", "openai", "https://openrouter.ai/api"), "openrouter-ai");
  assert.equal(suggestName("selfhosted", "ollama", "http://localhost:11434"), "ollama-local");
  assert.equal(suggestName("selfhosted", "openai", "http://127.0.0.1:8000"), "local");
  assert.equal(suggestName("selfhosted", "ollama", "http://gpu-box.lan:11434"), "ollama-gpu-box-lan");
});

// ---- downloading a model --------------------------------------------------------------------------------------

test("the model name rule is the core's: first char alphanumeric, then letters digits . _ : / -, 128 at most", () => {
  for (const ok of ["qwen2.5:7b", "llama3", "library/phi3:mini", "a", "A_b-c.d:e/f", "a".repeat(128)]) assert.equal(validateModelName(ok), "", ok);
  for (const bad of ["", "-x", ".x", ":x", "/x", "a b", "a;b", "a\nb", "модель", "a".repeat(129), "../etc", "a$(x)"]) assert.notEqual(validateModelName(bad), "", bad);
  assert.match(validateModelName(""), /Введите/);
  assert.match(validateModelName("a".repeat(129)), /128/);
});

test("the pull stream: progress lines, the closing envelope, noise skipped", () => {
  assert.deepEqual(parsePullLine('{"event":"progress","status":"downloading","completed":1048576,"total":4096000000}'), { kind: "progress", progress: { status: "downloading", completed: 1048576, total: 4096000000 } });
  assert.deepEqual(parsePullLine('{"event":"progress","status":"pulling manifest","completed":0,"total":0}'), { kind: "progress", progress: { status: "pulling manifest", completed: 0, total: 0 } });
  // bad numbers become 0, a status with control characters is cleaned
  assert.deepEqual(parsePullLine('{"event":"progress","status":"a\\u0000b","completed":"x","total":-5}'), { kind: "progress", progress: { status: "a b", completed: 0, total: 0 } });
  assert.deepEqual(parsePullLine('{"ok":true,"model":"qwen2.5:7b"}'), { kind: "result", payload: { ok: true, model: "qwen2.5:7b" } });
  assert.equal(parsePullLine('{"ok":false,"reason":"pull_failed","error":"x"}')?.kind, "result");
  for (const noise of ["", "  ", "pulling…", "{broken", "[1]", "null", '{"hello":1}']) assert.equal(parsePullLine(noise), null, noise);
});

test("the pull stream survives chunks cut anywhere and ends with the envelope", () => {
  const text = '{"event":"progress","status":"downloading","completed":5,"total":10}\r\n{"event":"progress","status":"verifying sha256 digest","completed":10,"total":10}\n{"ok":true,"model":"m"}';
  const s = new LineSplitter();
  const lines: string[] = [];
  for (let i = 0; i < text.length; i += 9) lines.push(...s.push(text.slice(i, i + 9)));
  lines.push(...s.flush());
  assert.deepEqual(lines.map((l) => parsePullLine(l)?.kind), ["progress", "progress", "result"]);
});

test("percent, bytes and stage words; an unknown total is an unknown percent", () => {
  assert.equal(pullPercent(null), null);
  assert.equal(pullPercent({ status: "", completed: 5, total: 0 }), null);
  assert.equal(pullPercent({ status: "", completed: 29, total: 100 }), 29);
  assert.equal(pullPercent({ status: "", completed: 150, total: 100 }), 100);
  assert.equal(pullText({ status: "downloading", completed: 1.2 * 1024 ** 3, total: 4.1 * 1024 ** 3 }), "1,20 ГБ из 4,10 ГБ · 29%");
  assert.equal(pullText({ status: "pulling manifest", completed: 0, total: 0 }), "Получаем описание модели");
  assert.equal(pullText(null), "Подключаемся к серверу");
  assert.equal(pullStatus("verifying sha256 digest"), "Проверяем контрольную сумму");
  assert.equal(pullStatus("writing manifest"), "Записываем модель");
  assert.equal(pullStatus("some new stage"), "some new stage");
  const at = (n: number) => pullAnnouncement({ status: "downloading", completed: n, total: 100 });
  assert.equal(at(21), at(39));
  assert.notEqual(at(39), at(41));
});

// ---- preview flags --------------------------------------------------------------------------------------------

test("preview flags: known values only, defaults for the rest", () => {
  assert.deepEqual(parseModelsPreview("#/"), { chat: "ok", providers: "ok", open: "", go: false });
  assert.equal(parseModelsPreview("#/?models=hint").chat, "hint");
  assert.equal(parseModelsPreview("#/?models=nonsense").chat, "ok");
  assert.deepEqual(parseModelsPreview("#/settings/model?providers=pullfail&open=pull&go"), { chat: "ok", providers: "pullfail", open: "pull", go: true });
  assert.equal(parseModelsPreview("#/settings/model?providers=x&open=y").open, "");
  for (const f of ["ok", "loading", "hint", "dead", "unauthorized", "empty", "many", "local"]) assert.equal(parseModelsPreview(`#/?models=${f}`).chat, f);
  for (const f of ["ok", "deadone", "none", "pulling", "pullfail", "testfail"]) assert.equal(parseModelsPreview(`#/settings/model?providers=${f}`).providers, f);
});

// ---- the browser stub answers in the wire shapes of docs/MODELS.md ---------------------------------------------

setPace(0);
const flags = (chat = "ok", providers = "ok") => ({ chat, providers });
const call = async (args: string[], f = flags(), stdin?: string) => {
  resetStub();
  return mockModels(args, stdin, f);
};

test("stub: models list parses in every chat flag, the shapes the picker needs are there", async () => {
  for (const chat of ["ok", "hint", "dead", "unauthorized", "many", "local", "loading"]) {
    const parsed = parseModelsList(await call(["models", "list", "--root", "/p", "--json"], flags(chat)));
    assert.ok(parsed.ok, chat);
    if (!parsed.ok) continue;
    assert.ok(parsed.providers.length > 0, chat);
    assert.equal(parsed.providers.filter((p) => p.primary).length, 1, chat);
    for (const p of parsed.providers) {
      if (p.source === "none") assert.deepEqual([p.models.length, p.reason !== ""], [0, true], `${chat}/${p.name}`);
      else assert.ok(p.models.length > 0, `${chat}/${p.name}`);
    }
  }
  const empty = parseModelsList(await call(["models", "list", "--json"], flags("empty")));
  assert.deepEqual(empty, { ok: true, providers: [] });
});

test("stub: ok has live, local and window facts; hint, dead and unauthorized say what they are", async () => {
  const ok = parseModelsList(await call(["models", "list", "--json"]));
  assert.ok(ok.ok);
  if (!ok.ok) return;
  assert.deepEqual(ok.providers.map((p) => p.name), ["isocode", "anthropic", "ollama-local"]);
  assert.equal(ok.providers[2]!.models.every((m) => m.local), true);
  assert.ok(ok.providers[1]!.models.some((m) => m.window === 200000));
  assert.ok(ok.providers[0]!.models.some((m) => m.window === null));
  assert.equal(ok.providers.flatMap((p) => p.models).filter((m) => m.isDefault).length, 3);
  const states = async (chat: string) => {
    const r = parseModelsList(await call(["models", "list", "--json"], flags(chat)));
    return r.ok ? r.providers.map((p) => `${p.name}:${p.source}:${p.reason}`) : [];
  };
  assert.deepEqual(await states("hint"), ["isocode:live:", "gateway:hint:"]);
  assert.deepEqual(await states("dead"), ["isocode:live:", "anthropic:none:unreachable"]);
  assert.deepEqual(await states("unauthorized"), ["isocode:live:", "anthropic:none:unauthorized"]);
  const many = parseModelsList(await call(["models", "list", "--json"], flags("many")));
  assert.ok(many.ok && many.providers[0]!.models.length === 64);
});

test("stub: one provider by name, even an inactive one; an unknown name is a failure", async () => {
  const one = parseModelsList(await call(["models", "list", "--provider=openrouter", "--json"]));
  assert.ok(one.ok && one.providers.length === 1 && one.providers[0]!.active === false);
  const bad = parseModelsList(await call(["models", "list", "--provider=ghost", "--json"]));
  assert.deepEqual(bad.ok === false && bad.reason, "unknown_provider");
});

test("stub: provider list is the saved config with a fallback, without secrets or internals", async () => {
  const r = parseProviderList(await call(["provider", "list", "--json"]));
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.deepEqual(r.providers.map((p) => [p.name, p.active]), [["isocode", true], ["anthropic", true], ["ollama-local", true], ["openrouter", false]]);
  assert.equal(r.providers[0]!.fallback, "anthropic");
  const raw = JSON.stringify(await call(["provider", "list", "--json"]));
  assert.equal(raw.includes("catalog"), false);
  assert.equal(raw.includes("behavior"), false);
  assert.equal(JSON.stringify(parseProviderList(await call(["provider", "list", "--json"], flags("empty")))), '{"ok":true,"providers":[]}');
});

test("stub: provider test by name and by address, the key only as stdin, a probe that can fail on its own", async () => {
  const named = parseTestResult(await call(["provider", "test", "--name=isocode", "--json"]));
  assert.ok(named.ok && named.latencyMs > 0 && named.models.length === 3 && named.probe === null);
  const dead = parseTestResult(await call(["provider", "test", "--name=anthropic", "--json"], flags("ok", "deadone")));
  assert.deepEqual(dead.ok === false && dead.reason, "unreachable");
  const withKey = parseTestResult(await call(["provider", "test", "--base-url=https://api.anthropic.com", "--protocol", "anthropic", "--key-stdin", "--probe", "--json"], flags(), "sk-test"));
  assert.ok(withKey.ok && withKey.probe?.ok === true && withKey.probe.ms > 0);
  const noKey = parseTestResult(await call(["provider", "test", "--base-url=https://api.anthropic.com", "--protocol", "anthropic", "--json"]));
  assert.deepEqual(noKey.ok === false && noKey.reason, "unauthorized");
  const keyless = parseTestResult(await call(["provider", "test", "--base-url=http://localhost:11434", "--protocol", "ollama", "--json"]));
  assert.ok(keyless.ok);
  const badUrl = parseTestResult(await call(["provider", "test", "--base-url=ftp://x", "--protocol", "openai", "--json"]));
  assert.deepEqual(badUrl.ok === false && badUrl.reason, "bad_url");
  const refused = parseTestResult(await call(["provider", "test", "--base-url=https://x.example", "--protocol", "openai", "--key-stdin", "--json"], flags("ok", "testfail"), "k"));
  assert.deepEqual(refused.ok === false && refused.reason, "unauthorized");
  const probeFail = parseTestResult(await call(["provider", "test", "--base-url=https://x.example", "--protocol", "openai", "--key-stdin", "--model=no-such-model", "--probe", "--json"], flags(), "k"));
  assert.ok(probeFail.ok && probeFail.probe?.ok === false && probeFail.probe.error.length > 0);
  // the key never comes back in an answer
  assert.equal(JSON.stringify(withKey).includes("sk-test"), false);
});

test("stub: set changes only what it is given and refuses a fallback cycle; remove clears fallbacks", async () => {
  resetStub();
  const f = flags();
  const run = (args: string[]) => mockModels(args, undefined, f);
  assert.equal((await run(["provider", "set", "--name=anthropic", "--model=claude-haiku-4-5", "--json"])).ok, true);
  assert.equal((await run(["provider", "set", "--name=anthropic", "--fallback=isocode", "--json"])).ok, false);
  const cycle = await run(["provider", "set", "--name=anthropic", "--fallback=isocode", "--json"]);
  assert.equal(cycle.reason, "bad_request");
  assert.equal((await run(["provider", "set", "--name=ghost", "--model=x", "--json"])).reason, "unknown_provider");
  assert.equal((await run(["provider", "set", "--name=openrouter", "--primary", "--json"])).ok, true);
  let rows = parseProviderList(await run(["provider", "list", "--json"]));
  assert.ok(rows.ok);
  if (rows.ok) {
    assert.equal(rows.providers[0]!.name, "openrouter");
    assert.equal(rows.providers[0]!.active, true);
    assert.equal(rows.providers.find((p) => p.name === "anthropic")!.defaultModel, "claude-haiku-4-5");
  }
  const removed = await run(["provider", "remove", "--name=anthropic", "--json"]);
  assert.deepEqual([removed.ok, removed.removed, removed.fallbacks_cleared, removed.active_left], [true, "anthropic", ["isocode"], 3]);
  rows = parseProviderList(await run(["provider", "list", "--json"]));
  assert.ok(rows.ok && rows.providers.find((p) => p.name === "isocode")!.fallback === "");
  assert.equal((await run(["provider", "remove", "--name=anthropic", "--json"])).reason, "unknown_provider");
});

test("stub: provider add from the browser shows up in the lists, and switches the others off unless told not to", async () => {
  resetStub();
  const f = flags();
  mockProviderAdd({ name: "extra", baseUrl: "https://x.example", protocol: "openai", model: "m", key: "k", maxConcurrency: 2, keepOthers: true }, f);
  let rows = parseProviderList(await mockModels(["provider", "list", "--json"], undefined, f));
  assert.ok(rows.ok);
  if (rows.ok) assert.deepEqual([rows.providers.at(-1)!.name, rows.providers.every((p) => p.name === "openrouter" || p.active)], ["extra", true]);
  mockProviderAdd({ name: "solo", baseUrl: "https://y.example", protocol: "anthropic", model: "m", key: "k", maxConcurrency: 1 }, f);
  rows = parseProviderList(await mockModels(["provider", "list", "--json"], undefined, f));
  assert.ok(rows.ok);
  if (rows.ok) assert.deepEqual(rows.providers.filter((p) => p.active).map((p) => p.name), ["solo"]);
});

test("stub: a pull streams progress lines the real parser reads, then ends with the envelope; failure and bad input are envelopes", async () => {
  resetStub();
  const lines: string[] = [];
  const done = await mockModels(["models", "pull", "--provider=ollama-local", "--model=qwen2.5:7b", "--json"], undefined, flags(), { emit: (l) => lines.push(l) });
  assert.deepEqual([done.ok, done.model], [true, "qwen2.5:7b"]);
  const parsed = lines.map((l) => parsePullLine(l));
  assert.ok(parsed.every((p) => p?.kind === "progress"));
  assert.ok(lines.length > 10);
  assert.equal(pullPercent((parsed.at(-1) as { progress: { status: string; completed: number; total: number } }).progress), 100);
  assert.equal(pullStatus((parsed[0] as { progress: { status: string } }).progress.status), "Получаем описание модели");
  // the model is in the lists afterwards
  const list = parseModelsList(await mockModels(["models", "list", "--provider=ollama-local", "--json"], undefined, flags()));
  assert.ok(list.ok && list.providers[0]!.models.some((m) => m.id === "qwen2.5:7b"));
  const failed = await call(["models", "pull", "--provider=ollama-local", "--model=x1", "--json"], flags("ok", "pullfail"));
  assert.deepEqual([failed.ok, failed.reason], [false, "pull_failed"]);
  assert.equal((await call(["models", "pull", "--provider=ollama-local", "--model=-bad", "--json"])).reason, "bad_request");
  assert.equal((await call(["models", "pull", "--provider=isocode", "--model=x", "--json"])).reason, "unsupported");
  assert.equal((await call(["models", "pull", "--provider=ghost", "--model=x", "--json"])).reason, "unknown_provider");
});

test("stub: a held pull stops when it is cancelled", async () => {
  resetStub();
  const ctl = new AbortController();
  setPace(0.001);
  const run = mockModels(["models", "pull", "--provider=ollama-local", "--model=held", "--json"], undefined, flags("ok", "pulling"), { emit: () => undefined, signal: ctl.signal });
  setTimeout(() => ctl.abort(), 40);
  const r = await run;
  setPace(0);
  assert.deepEqual([r.ok, r.reason], [false, "cancelled"]);
});

test("stub: an unknown command is a failure envelope, not a throw", async () => {
  const r = await call(["models", "nope"]);
  assert.deepEqual([r.ok, r.reason], [false, "core_error"]);
});

test("cost_multiplier and reasoning_efforts are parsed when present and formatted", () => {
  const r = parseModelsList({
    ok: true,
    providers: [{
      name: "isocode", protocol: "openai", active: true, primary: true, reachable: true, source: "live", error: "", reason: "",
      models: [{ id: "deepseek-v4.1-flash", window: 1048576, local: false, default: true, cost_multiplier: 0.19, supports_reasoning: true, reasoning_efforts: ["low", "max"] }],
    }],
  });
  assert.equal(r.ok, true);
  if (!r.ok) return;
  const entry = r.providers[0]!.models[0]!;
  assert.equal(entry.costMultiplier, 0.19);
  assert.equal(entry.supportsReasoning, true);
  assert.deepEqual(entry.reasoningEfforts, ["low", "max"]);
});
