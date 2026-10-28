// calls of `harness account ...` and `harness ticket submit` (docs/API_CONTRACT.md). passwords go to the core on stdin only,
// never as an argument, and are not kept here: they live as long as one call.
// a plain browser tab has no sidecar: mocks/account-stub.ts answers in the same wire shapes. inside the app a failing
// sidecar is a failure the person sees, never a stub. preview: #/login?account=ok|badpass|locked|taken|weak|offline|mustchange|admin

import { execSidecar, runWithStdin } from "./api";
import { parseAccountEnvelope, parsePlainEnvelope, type AccountResult, type PlainResult } from "./account";
import { inTauri } from "./env";

type Wire = { ok: boolean; [k: string]: unknown };

// a line break inside a password would shift the lines the core reads
const hasBreak = (...values: string[]) => values.some((v) => /[\r\n]/.test(v));

async function exec(args: string[], stdin?: string): Promise<Wire> {
  if (!inTauri()) {
    const { mockAccount } = await import("../mocks/account-stub");
    return mockAccount(args, stdin);
  }
  try {
    return stdin === undefined ? await execSidecar(args) : await runWithStdin(args, stdin);
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : String(err), reason: "core_error" };
  }
}

const noPassword: Wire = { ok: false, error: "пароль не должен содержать перевод строки", reason: "no_password" };

// "--login=value": a value that starts with a dash is still a value
const withLogin = (verb: "register" | "login", root: string, login: string): string[] => ["account", verb, `--login=${login}`, "--password-stdin", "--root", root, "--json"];

export async function accountRegister(root: string, login: string, password: string): Promise<AccountResult> {
  return parseAccountEnvelope(hasBreak(password) ? noPassword : await exec(withLogin("register", root, login), password));
}

export async function accountLogin(root: string, login: string, password: string): Promise<AccountResult> {
  return parseAccountEnvelope(hasBreak(password) ? noPassword : await exec(withLogin("login", root, login), password));
}

// the saved session, asked at the start of the app: no password is stored anywhere, the core keeps the session token
export async function accountWhoami(root: string): Promise<AccountResult> {
  return parseAccountEnvelope(await exec(["account", "whoami", "--root", root, "--json"]));
}

export async function accountLogout(root: string): Promise<PlainResult> {
  return parsePlainEnvelope(await exec(["account", "logout", "--root", root, "--json"]));
}

// old password on the first stdin line, the new one on the second
export async function accountPassword(root: string, oldPassword: string, newPassword: string): Promise<PlainResult> {
  if (hasBreak(oldPassword, newPassword)) return parsePlainEnvelope(noPassword);
  return parsePlainEnvelope(await exec(["account", "password", "--password-stdin", "--root", root, "--json"], `${oldPassword}\n${newPassword}`));
}

export interface ResetRequest {
  login: string;
  contact: string;
}

// a password reset ticket for the admin. the service answers the same whether the login exists or not
export async function ticketSubmitReset(root: string, request: ResetRequest): Promise<PlainResult> {
  const title = "Сброс пароля";
  // one line, no breaks inside an argument
  const body = `Запрос из приложения IsoCode. Логин: ${request.login}. Контакт: ${request.contact}`;
  const args = ["ticket", "submit", "--kind", "password_reset", `--login=${request.login}`, `--contact=${request.contact}`, `--title=${title}`, `--body=${body}`, "--root", root, "--json"];
  return parsePlainEnvelope(await exec(args));
}
