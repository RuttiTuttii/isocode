// stand-in for `harness account ...` and `harness ticket submit` in a browser tab (no sidecar). same wire shapes as the real
// core, so the parsing in lib/account.ts runs in both worlds. the session lives in memory: reload resets it.
//
// #/login?account=<mode>
//   ok          (default) register and login work, the answer is a plain user
//   badpass     login: invalid_credentials
//   locked      login: locked, retry_after 754 (12:34)
//   taken       register: login_taken
//   weak        register and password: weak_password
//   offline     every call: unreachable
//   mustchange  login works but the password is temporary (must_change_password), `password` clears it
//   admin       login works and the role is admin

import { parseAuthPreview } from "../lib/account";

type Wire = { ok: boolean; [k: string]: unknown };

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let session: { login: string; role: string; mustChange: boolean } | null = null;

const fail = (error: string, reason: string, extra: Record<string, unknown> = {}): Wire => ({ ok: false, error, reason, ...extra });
const offline = () => fail("сервис IsoCode недоступен", "unreachable");

// the login of `--login=x`
const login = (args: string[]): string => args.find((a) => a.startsWith("--login="))?.slice(8) ?? "";

export async function mockAccount(args: string[], stdin?: string): Promise<Wire> {
  const mode = parseAuthPreview(location.hash).account;
  // slower than a local call on purpose, so the busy state of the button can be looked at
  await sleep(args[0] === "account" && args[1] === "whoami" ? 60 : 1100);
  if (mode === "offline") return offline();

  if (args[0] === "ticket") {
    // the service always answers the same, whatever the login
    return { ok: true };
  }

  switch (args[1]) {
    case "register": {
      if (mode === "taken") return fail("Этот логин уже занят", "login_taken");
      if (mode === "weak") return fail("Пароль слишком простой", "weak_password");
      session = { login: login(args), role: "user", mustChange: false };
      return { ok: true, login: session.login, role: session.role, must_change_password: false, provider: "isocode-cloud" };
    }
    case "login": {
      if (mode === "badpass") return fail("Неверный логин или пароль", "invalid_credentials");
      if (mode === "locked") return fail("Слишком много неудачных попыток", "locked", { retry_after: 754 });
      session = { login: login(args), role: mode === "admin" ? "admin" : "user", mustChange: mode === "mustchange" };
      return { ok: true, login: session.login, role: session.role, must_change_password: session.mustChange, provider: "isocode-cloud" };
    }
    case "whoami":
      return session ? { ok: true, login: session.login, role: session.role, must_change_password: session.mustChange, quota: {} } : fail("вход не выполнен", "no_session");
    case "logout":
      session = null;
      return { ok: true, signed_out: true };
    case "password": {
      // the mustchange preview may open the change step directly, without a login before it
      if (!session && mode !== "mustchange") return fail("вход не выполнен", "no_session");
      if (mode === "weak") return fail("Пароль слишком простой", "weak_password");
      // two lines: the old password, then the new one
      if (!stdin || stdin.split("\n").length < 2) return fail("нужны две строки", "no_password");
      if (session) session.mustChange = false;
      return { ok: true };
    }
    default:
      return fail(`неизвестная команда ${args.join(" ")}`, "core_error");
  }
}
