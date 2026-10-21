// pure helpers of the setup flow: preflight report handling and provider cards (npm run test:events runs this too)
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  activeSandbox, attentionChecks, blockingChecks, guestAvailable, guestReason, providerIdFor, shouldAutoGuest, providerPresets, reportText, rowState,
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
