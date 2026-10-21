// pure helpers of the setup flow: preflight report handling and provider cards (npm run test:events runs this too)
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  activeSandbox, attentionChecks, blockingChecks, classifyChecks, guestAvailable, guestReason, providerIdFor, shouldAutoGuest, providerPresets, reportText, rowState,
  stepFromQuery, steps, stopsApp, summaryLine,
  type PreflightCheck, type PreflightReport,
} from "../src/lib/setup.ts";

const row = (id: string, status: PreflightCheck["status"], blocking = false, extra: Partial<PreflightCheck> = {}): PreflightCheck => ({
  id, title: id, status, detail: `${id} detail`, hint: status === "ok" ? "" : `${id} hint`, blocking, ms: 1, ...extra,
});
const report = (checks: PreflightCheck[]): PreflightReport => {
  const blocking = checks.filter((c) => c.status === "fail" && c.blocking).map((c) => c.id);
  return { ok: blocking.length === 0, blocking, failures: checks.filter((c) => c.status === "fail").length, warnings: checks.filter((c) => c.status === "warn").length, checks };
};

test("info rows are neutral, only warn and fail ask for attention, blocking first", () => {
  const r = report([row("a", "ok"), row("b", "info"), row("c", "warn"), row("d", "fail", false), row("e", "fail", true)]);
  assert.deepEqual(r.checks.map(rowState), ["ok", "ok", "warn", "bad", "bad"]);
  assert.deepEqual(blockingChecks(r).map((c) => c.id), ["e"]);
  assert.deepEqual(attentionChecks(r).map((c) => c.id), ["e", "d", "c"]);
});

test("the copied report says what failed and why, without noise for passing rows", () => {
  const text = reportText(report([row("git", "fail", true), row("disk", "ok")]));
  assert.match(text, /BLOCKED/);
  assert.match(text, /FAIL git: git detail {2}-> git hint/);
  assert.doesNotMatch(text, /disk detail {2}->/);
});

test("the active sandbox and guest availability come from the report rows", () => {
  const r = report([row("sandbox", "ok", false, { data: { active: "wasi" } }), row("cloud", "info")]);
  assert.equal(activeSandbox(r), "wasi");
  assert.equal(guestAvailable(r), false);
  assert.match(guestReason(r), /cloud hint/);
  assert.equal(guestAvailable(report([row("cloud", "ok")])), true);
  assert.equal(activeSandbox(null), undefined);
  assert.match(guestReason(null), /ещё не выполнена/);
});

test("four cards: two protocols, own server, guest", () => {
  assert.deepEqual(providerPresets.map((p) => p.id), ["anthropic", "openai", "selfhosted", "guest"]);
  assert.equal(providerPresets.find((p) => p.id === "selfhosted")?.keyless, true);
  assert.equal(providerPresets.find((p) => p.id === "guest")?.kind, "guest");
});

test("provider names: stable for known endpoints, host-based for other openai-protocol gateways", () => {
  const byId = (id: string) => providerPresets.find((p) => p.id === id)!;
  assert.equal(providerIdFor(byId("openai"), "https://api.openai.com"), "openai");
  assert.equal(providerIdFor(byId("openai"), "https://ru.cheapvibecode.ru"), "ru-cheapvibecode-ru");
  assert.equal(providerIdFor(byId("anthropic"), "https://api.anthropic.com"), "anthropic");
  assert.equal(providerIdFor(byId("selfhosted"), "http://localhost:11434"), "selfhosted");
  assert.equal(providerIdFor(byId("guest"), ""), "isocode");
});

test("the guest connects by itself only on a clean first pass with the service answering", () => {
  const clean = { available: true, direct: false, userPicked: false, attempted: false };
  assert.equal(shouldAutoGuest(clean), true);
  assert.equal(shouldAutoGuest({ ...clean, available: false }), false);
  assert.equal(shouldAutoGuest({ ...clean, savedProvider: "anthropic" }), false);
  assert.equal(shouldAutoGuest({ ...clean, savedProvider: "guest" }), false);
  assert.equal(shouldAutoGuest({ ...clean, done: true }), false);
  assert.equal(shouldAutoGuest({ ...clean, direct: true }), false);
  assert.equal(shouldAutoGuest({ ...clean, userPicked: true }), false);
  // cancelled, failed or succeeded once: never again, so a step back cannot loop
  assert.equal(shouldAutoGuest({ ...clean, attempted: true }), false);
});

test("the two steps and the deep links of the sign-in screen", () => {
  assert.deepEqual(steps.map((s) => s.id), ["computer", "model"]);
  assert.equal(stepFromQuery("provider"), "model");
  assert.equal(stepFromQuery("model"), "model");
  assert.equal(stepFromQuery("computer"), "computer");
  assert.equal(stepFromQuery(null), "computer");
  assert.equal(stepFromQuery("sandbox"), "computer");
});

test("a missing git does not stop the app, any other blocking failure does", () => {
  const git = row("git", "fail", true);
  assert.deepEqual(stopsApp(report([git, row("disk", "ok")])), []);
  assert.deepEqual(stopsApp(report([git, row("integrity", "fail", true)])).map((c) => c.id), ["integrity"]);
});

test("findings: git and the commit name block, disk and a missing container runtime only improve, the rest passes", () => {
  const checks = [
    row("platform", "ok", false, { detail: "Windows 11 x64, ядро в составе приложения" }),
    row("git", "fail", true, { detail: "git не найден в PATH", data: { installable: true } }),
    row("git_identity", "warn"),
    row("disk", "warn", false, { detail: "свободно 6 ГБ" }),
    row("sandbox", "ok", false, { data: { active: "wasi" } }),
    row("internet", "ok"),
    row("clock", "warn", false, { detail: "часы расходятся на 47 мин", hint: "Включите установку времени" }),
  ];
  const f = classifyChecks(report(checks));
  assert.deepEqual(f.blocks.map((b) => [b.id, b.action]), [["git", "git_download"], ["git_identity", "git_identity"], ["clock", null]]);
  assert.equal(f.blocks[0]?.title, "Git не найден");
  assert.equal(f.blocks[2]?.text, "часы расходятся на 47 мин. Включите установку времени");
  assert.deepEqual(f.improve.map((b) => b.id), ["disk", "sandbox"]);
  assert.equal(f.improve[0]?.title, "Свободно 6 ГБ на диске");
  assert.deepEqual(f.passed.map((c) => c.id), ["platform", "internet"]);
});

test("a tool that exists but fails keeps the core's words and offers no download", () => {
  const f = classifyChecks(report([row("git", "fail", true, { detail: "git не запускается: x", hint: "Переустановите Git.", data: { path: "C:\\git.exe" } })]));
  assert.equal(f.blocks[0]?.action, null);
  assert.equal(f.blocks[0]?.title, "git");
  assert.equal(f.blocks[0]?.text, "git не запускается: x. Переустановите Git.");
});

test("the image finding appears only with a container runtime and a missing image, and offers the pull only with an address", () => {
  const ok = report([row("sandbox", "ok", false, { data: { active: "docker" } })]);
  const missing = { runtime: "docker", present: false, image: "isocode/sandbox:0.1", imageUrl: "https://x/manifest.json" };
  assert.deepEqual(classifyChecks(ok, missing).improve.map((i) => [i.id, i.action]), [["image", "sandbox_image"]]);
  assert.equal(classifyChecks(ok, { ...missing, imageUrl: "" }).improve[0]?.action, null);
  assert.equal(classifyChecks(ok, { ...missing, present: true }).improve.length, 0);
  assert.equal(classifyChecks(ok, { ...missing, runtime: null }).improve.length, 0);
  assert.equal(classifyChecks(ok, null).improve.length, 0);
});

test("the all-clear line names system, git, isolation and disk", () => {
  const r = report([
    row("platform", "ok", false, { detail: "Windows 11 x64, ядро в составе приложения" }),
    row("git", "ok", false, { detail: "git version 2.45.1.windows.1" }),
    row("disk", "ok", false, { detail: "свободно 48 ГБ" }),
    row("sandbox", "ok", false, { data: { active: "docker" } }),
  ]);
  assert.equal(summaryLine(r), "Windows 11 x64 · git 2.45.1 · Docker · свободно 48 ГБ");
  assert.equal(summaryLine(report([])), "");
});
