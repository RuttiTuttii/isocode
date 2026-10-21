// guest sign-in: parsing the `harness guest login|status --json` envelopes and mapping them onto screen states
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DAY_NORM, dayFraction, dayTotal, formatTokens, hasQuota, parseGuestEnvelope, quotaLevel, quotaPct, resetIn, resetLine, viewFromLogin, viewFromStatus,
  type GuestQuota,
} from "../src/lib/guest.ts";

const quota = (patch: Partial<GuestQuota> = {}): GuestQuota => ({ state: "ok", remaining: 184300, total: 250000, used: 65700, day_remaining: 41800, resets_at: 1_800_000_000, kind: "guest", ...patch });
const okEnvelope = (q: GuestQuota) => ({ ok: true, provider: "isocode", model: "auto", quota: q });

test("a login success envelope keeps the quota and never grows a token field", () => {
  const r = parseGuestEnvelope({ ...okEnvelope(quota()), token: "secret" });
  assert.ok(r.ok);
  assert.equal(r.ok && r.provider, "isocode");
  assert.equal(r.ok && r.quota.remaining, 184300);
  assert.equal(JSON.stringify(r).includes("secret"), false);
});

test("a status envelope without provider and with a missing daily limit parses", () => {
  const r = parseGuestEnvelope({ ok: true, quota: quota({ day_remaining: null }) });
  assert.ok(r.ok && r.quota.day_remaining === null);
});

test("failures keep the core's text and reason verbatim, a missing reason is guest_error", () => {
  assert.deepEqual(parseGuestEnvelope({ ok: false, error: "лимит гостевых квот для этого IP на сегодня исчерпан", reason: "signup_limit" }), {
    ok: false, error: "лимит гостевых квот для этого IP на сегодня исчерпан", reason: "signup_limit",
  });
  const bare = parseGuestEnvelope({ ok: false, error: "harness exited with code 3" });
  assert.deepEqual(bare, { ok: false, error: "harness exited with code 3", reason: "guest_error" });
});

test("broken envelopes become bad_shape failures instead of throwing", () => {
  for (const junk of [null, 5, "x", [], {}, { ok: true }, { ok: true, quota: { state: "weird", remaining: 1, total: 2 } }, { ok: true, quota: { state: "ok", remaining: "1", total: 2 } }]) {
    const r = parseGuestEnvelope(junk);
    assert.equal(r.ok, false);
    assert.equal(r.ok === false && r.reason, "bad_shape");
  }
});

test("login results map onto the screen states of the design", () => {
  const fail = (reason: string) => viewFromLogin(parseGuestEnvelope({ ok: false, error: "e", reason }));
  assert.equal(fail("unreachable"), "error");
  assert.equal(fail("no_service"), "unconfigured");
  assert.equal(fail("signup_limit"), "ip");
  assert.equal(fail("signup_closed"), "error");
  assert.equal(fail("bad_shape"), "error");
  assert.equal(fail("guest_error"), "error");
  assert.equal(viewFromLogin(parseGuestEnvelope(okEnvelope(quota({ state: "ok" })))), "success");
  assert.equal(viewFromLogin(parseGuestEnvelope(okEnvelope(quota({ state: "day_exhausted", day_remaining: 0 })))), "daily");
  assert.equal(viewFromLogin(parseGuestEnvelope(okEnvelope(quota({ state: "exhausted", remaining: 0, day_remaining: 0 })))), "total");
});

test("status results: an existing quota is 'connected', no guest is the idle start", () => {
  const status = (payload: unknown) => viewFromStatus(parseGuestEnvelope(payload));
  assert.equal(status({ ok: true, quota: quota() }), "connected");
  assert.equal(status({ ok: true, quota: quota({ state: "day_exhausted", day_remaining: 0 }) }), "daily");
  assert.equal(status({ ok: true, quota: quota({ state: "exhausted", remaining: 0 }) }), "total");
  assert.equal(status({ ok: false, error: "гость не подключён", reason: "no_guest" }), "idle");
  assert.equal(status({ ok: false, error: "e", reason: "unreachable" }), "error");
  assert.equal(status({ ok: false, error: "e", reason: "no_service" }), "unconfigured");
});

test("only the four quota states carry a quota block", () => {
  assert.deepEqual((["idle", "busy", "success", "error", "unconfigured", "daily", "total", "connected", "ip"] as const).filter(hasQuota), ["success", "daily", "total", "connected"]);
});

test("level and numbers: low at 10 percent and below, empty at zero", () => {
  assert.equal(quotaPct(quota({ remaining: 125000 })), 50);
  assert.equal(quotaLevel(quota({ remaining: 125000 })), "ok");
  assert.equal(quotaLevel(quota({ remaining: 25000 })), "low");
  assert.equal(quotaLevel(quota({ remaining: 25001 })), "low");
  assert.equal(quotaLevel(quota({ remaining: 30000 })), "ok");
  assert.equal(quotaLevel(quota({ remaining: 0 })), "empty");
  assert.equal(quotaPct(quota({ total: 0, remaining: 0 })), 0);
});

test("the day bar is drawn against the daily norm, or against the remainder if that is larger", () => {
  assert.equal(dayTotal(quota({ day_remaining: 0 })), DAY_NORM);
  assert.equal(dayFraction(quota({ day_remaining: 25000 })), 0.5);
  assert.equal(dayTotal(quota({ day_remaining: 80000 })), 80000);
  assert.equal(dayFraction(quota({ day_remaining: 80000 })), 1);
  assert.equal(dayFraction(quota({ day_remaining: null })), 0);
});

test("numbers use a narrow no-break space between thousands", () => {
  assert.equal(formatTokens(250000), "250\u202f000");
  assert.equal(formatTokens(-5), "0");
});

test("the reset reads as local time and time left, under an hour only minutes", () => {
  const now = Date.UTC(2026, 9, 21, 10, 0, 0);
  const at = (ms: number) => Math.floor((now + ms) / 1000);
  assert.equal(resetIn(at(5 * 3600_000 + 12 * 60_000), now).left, "5 ч 12 мин");
  assert.equal(resetIn(at(2 * 3600_000), now).left, "2 ч");
  assert.equal(resetIn(at(40 * 60_000), now).left, "40 мин");
  assert.equal(resetIn(at(-5000), now).left, "1 мин");
  assert.match(resetIn(at(3600_000), now).clock, /^\d\d:\d\d$/);
  assert.match(resetLine(quota({ resets_at: at(3600_000) }), now), /^новая порция в \d\d:\d\d, через 1 ч$/);
  assert.equal(resetLine(quota({ state: "exhausted", remaining: 0 }), now), "новых порций не будет");
  assert.equal(resetLine(quota({ day_remaining: null }), now), "дневного лимита нет");
});
