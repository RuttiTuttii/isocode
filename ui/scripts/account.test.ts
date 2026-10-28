// accounts on the sign-in screen: envelopes of `harness account ...`, input rules, error texts, the lock countdown,
// the password strength guess and the preview flags (npm run test:events runs this too)
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  COPY, DEMO, LOGIN_PROBLEMS, PASSWORD_PROBLEMS, errorView, formatCountdown, loginProblem, loginRule, matchRule, nextErrorId, normalizeLogin,
  parseAccountEnvelope, parseAuthPreview, parsePlainEnvelope, passwordProblem, passwordRule, passwordStrength, roleLabel, secondsLeft,
  type AccountFailure,
} from "../src/lib/account.ts";

const fail = (reason: string, patch: Partial<AccountFailure> = {}): AccountFailure => ({ ok: false, error: "текст сервера", reason, ...patch });

test("a login envelope keeps the public facts and never grows a password or token field", () => {
  const r = parseAccountEnvelope({ ok: true, login: "egor", role: "admin", must_change_password: true, provider: "isocode-cloud", password: "x", gateway_token: "isc_secret" });
  assert.deepEqual(r, { ok: true, login: "egor", role: "admin", mustChange: true });
  assert.equal(JSON.stringify(r).includes("secret"), false);
});

test("a missing role is a plain user, a missing flag is false", () => {
  assert.deepEqual(parseAccountEnvelope({ ok: true, login: "a1b" }), { ok: true, login: "a1b", role: "user", mustChange: false });
  assert.equal(parseAccountEnvelope({ ok: true, login: "a1b", must_change_password: "true" }).ok && (parseAccountEnvelope({ ok: true, login: "a1b", must_change_password: "true" }) as { mustChange: boolean }).mustChange, false);
});

test("failures keep the reason and the retry time, a bare envelope gets core_error", () => {
  assert.deepEqual(parseAccountEnvelope({ ok: false, error: "Слишком много попыток", reason: "locked", retry_after: 754 }), { ok: false, error: "Слишком много попыток", reason: "locked", retryAfter: 754 });
  assert.deepEqual(parseAccountEnvelope({ ok: false, error: "harness exited with code 3" }), { ok: false, error: "harness exited with code 3", reason: "core_error" });
  // a fractional or silly retry_after is rounded up or dropped
  assert.equal((parseAccountEnvelope({ ok: false, error: "e", reason: "locked", retry_after: 12.2 }) as AccountFailure).retryAfter, 13);
  assert.equal((parseAccountEnvelope({ ok: false, error: "e", reason: "locked", retry_after: -5 }) as AccountFailure).retryAfter, undefined);
});

test("broken envelopes become bad_shape failures instead of throwing", () => {
  for (const junk of [null, 5, "x", [], {}, { ok: true }, { ok: true, login: "" }, { ok: "yes", login: "a" }]) {
    const r = parseAccountEnvelope(junk);
    assert.equal(r.ok, false, JSON.stringify(junk));
    assert.equal(r.ok === false && r.reason, "bad_shape");
  }
  assert.equal(parsePlainEnvelope("x").ok, false);
});

test("plain envelopes (password, logout, ticket): success or the failure as it came", () => {
  assert.deepEqual(parsePlainEnvelope({ ok: true }), { ok: true });
  assert.deepEqual(parsePlainEnvelope({ ok: true, signed_out: true, warning: "сервис не подтвердил" }), { ok: true });
  assert.deepEqual(parsePlainEnvelope({ ok: false, error: "лимит", reason: "rate_limited" }), { ok: false, error: "лимит", reason: "rate_limited" });
});

test("login rules: normalised first, then 3-32 of a-z 0-9 _ . - starting with a letter or digit", () => {
  assert.equal(normalizeLogin("  Egor.X  "), "egor.x");
  // full-width letters fold to ascii under NFKC, as in the gateway
  assert.equal(normalizeLogin("ａｂｃ"), "abc");
  assert.equal(loginProblem("abc"), "");
  assert.equal(loginProblem("Egor_x-1.y"), "");
  assert.equal(loginProblem("a".repeat(32)), "");
  assert.equal(loginProblem("ab"), "short");
  assert.equal(loginProblem("   "), "short");
  assert.equal(loginProblem("a".repeat(33)), "long");
  assert.equal(loginProblem("_abc"), "start");
  assert.equal(loginProblem("-abc"), "start");
  assert.equal(loginProblem("ab c"), "chars");
  assert.equal(loginProblem("логин1"), "chars");
  assert.equal(loginProblem("a@b.c"), "chars");
  assert.equal(LOGIN_PROBLEMS.short, "Минимум 3 символа");
});

test("password rules: 10-128 characters (not bytes), not the login", () => {
  assert.equal(passwordProblem("123456789"), "short");
  assert.equal(passwordProblem("1234567890"), "");
  assert.equal(passwordProblem("x".repeat(128)), "");
  assert.equal(passwordProblem("x".repeat(129)), "long");
  // ten emoji are ten characters even though they are many bytes
  assert.equal(passwordProblem("😀".repeat(10)), "");
  assert.equal(passwordProblem("😀".repeat(9)), "short");
  assert.equal(passwordProblem("egor-egor-egor", "Egor-Egor-Egor"), "login");
  assert.equal(passwordProblem("egor-egor-egor", "egor"), "");
  assert.equal(PASSWORD_PROBLEMS.short, "Минимум 10 символов");
});

test("live hints: idle until something is typed, then bad or ok", () => {
  assert.equal(loginRule(""), "idle");
  assert.equal(loginRule("ab"), "bad");
  assert.equal(loginRule("abc"), "ok");
  assert.equal(passwordRule(""), "idle");
  assert.equal(passwordRule("short"), "bad");
  assert.equal(passwordRule("long enough password"), "ok");
  assert.equal(matchRule("abc", ""), "idle");
  assert.equal(matchRule("abc", "abd"), "bad");
  assert.equal(matchRule("abc", "abc"), "ok");
});

test("password strength: common words and repeats stay weak, length and variety lift it", () => {
  assert.equal(passwordStrength("").empty, true);
  assert.equal(passwordStrength("password").score, 0);
  assert.equal(passwordStrength("Password123").score, 0);
  assert.equal(passwordStrength("1234567890").score, 0);
  assert.equal(passwordStrength("aaaaaaaaaaaaaaaaaaaa").score <= 1, true);
  // too short to pass the rule: never better than the second step
  assert.equal(passwordStrength("aB3$xY").score <= 1, true);
  const mid = passwordStrength("correct horse");
  const strong = passwordStrength("correct horse battery staple 42!");
  assert.equal(mid.score >= 2, true);
  assert.equal(strong.score, 4);
  assert.equal(strong.label, "крепкий");
  assert.equal(passwordStrength("x").empty, false);
});

test("the lock countdown reads m:ss, and h:mm:ss past an hour", () => {
  assert.equal(formatCountdown(754), "12:34");
  assert.equal(formatCountdown(300), "5:00");
  assert.equal(formatCountdown(59), "0:59");
  assert.equal(formatCountdown(0), "0:00");
  assert.equal(formatCountdown(-3), "0:00");
  assert.equal(formatCountdown(3723), "1:02:03");
  assert.equal(formatCountdown(0.2), "0:01");
  assert.equal(secondsLeft(10_000, 4_500), 6);
  assert.equal(secondsLeft(10_000, 10_000), 0);
  assert.equal(secondsLeft(10_000, 20_000), 0);
});

test("every server code has its russian text and its row", () => {
  const v = (reason: string, context: "login" | "register" | "change" | "ticket" = "login", extra: Partial<AccountFailure> = {}) => errorView(fail(reason, extra), context);
  assert.deepEqual(v("invalid_credentials"), { text: "Неверный логин или пароль", field: "password", countdown: false, all: true });
  assert.deepEqual(v("invalid_credentials", "change"), { text: "Старый пароль не подошёл", field: "old", countdown: false, all: false });
  assert.deepEqual(v("locked", "login", { retryAfter: 754 }), { text: "Вход закрыт, попробуйте через 12:34", field: "password", countdown: true, all: true });
  assert.equal(v("weak_password", "register").text, "Слишком простой пароль");
  assert.equal(v("login_taken", "register").field, "login");
  assert.equal(v("bad_login", "register").field, "login");
  assert.equal(v("unreachable").text, "Нет связи с сервером");
  assert.equal(v("unreachable").field, "form");
  assert.equal(v("insecure_url").field, "form");
  assert.equal(v("must_change_password").text, "Сначала смените временный пароль");
  assert.equal(v("rate_limited").text, "Слишком много попыток, попробуйте позже");
  assert.equal(v("rate_limited", "ticket").text, "Слишком много запросов, попробуйте через час");
  assert.equal(v("rate_limited", "login", { retryAfter: 90 }).countdown, true);
  assert.equal(v("rate_limited", "login", { retryAfter: 90 }).text, "Слишком много попыток, подождите 1:30");
});

test("an unknown reason shows the text of the service as it is, an empty one a generic line", () => {
  assert.equal(errorView(fail("forbidden", { error: "Нет доступа" }), "login").text, "Нет доступа");
  assert.equal(errorView(fail("zzz", { error: "" }), "login").text, "Не получилось, попробуйте ещё раз");
  assert.equal(errorView(fail("core_error", { error: "harness exited with code 3" }), "login").text, "Ядро приложения не отвечает");
});

test("the countdown text follows the seconds left that the screen passes in", () => {
  const f = fail("locked", { retryAfter: 754 });
  assert.equal(errorView(f, "login", 61).text, "Вход закрыт, попробуйте через 1:01");
  assert.equal(errorView(f, "login", 1).text, "Вход закрыт, попробуйте через 0:01");
});

test("error ids are new every time, so a field shakes again for a repeated error", () => {
  const a = nextErrorId();
  assert.equal(nextErrorId() > a, true);
});

test("pages of the card: titles, the neighbour link and the roles", () => {
  assert.equal(COPY.forgot.title, "Восстановление доступа");
  assert.equal(COPY.login.to, "register");
  assert.equal(COPY.register.to, "login");
  assert.equal(COPY.change.to, "");
  assert.equal(roleLabel("admin"), "администратор");
  assert.equal(roleLabel("user"), "пользователь");
});

test("preview flags come from the address and ignore nonsense", () => {
  assert.deepEqual(parseAuthPreview("#/login"), { account: "ok", page: "", guest: false, go: false });
  assert.deepEqual(parseAuthPreview("#/login?account=locked&page=register&go"), { account: "locked", page: "register", guest: false, go: true });
  assert.equal(parseAuthPreview("#/login?account=weird").account, "ok");
  assert.equal(parseAuthPreview("#/login?page=nope").page, "");
  // login is the default page, naming it changes nothing
  assert.equal(parseAuthPreview("#/login?page=login").page, "");
  assert.equal(parseAuthPreview("#/login?page=change").page, "change");
  assert.equal(parseAuthPreview("#/login?guest=daily").guest, true);
  for (const m of ["ok", "badpass", "locked", "taken", "weak", "offline", "mustchange", "admin"]) assert.equal(parseAuthPreview(`#/login?account=${m}`).account, m);
  assert.equal(typeof DEMO.password, "string");
});
