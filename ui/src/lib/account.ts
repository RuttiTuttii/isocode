// accounts on the IsoCode service: shapes of `harness account ...` and `harness ticket submit` answers, the input rules
// of the forms, error texts, the lock countdown, a local password strength guess and the preview flags of the sign-in screen.
// pure functions only (npm run test:events covers them); passwords never pass through here except as arguments of the checks

// ---- what the core answers (docs/API_CONTRACT.md, "account") ---------------------------------------------

export interface AccountOk {
  ok: true;
  login: string;
  role: string;
  mustChange: boolean;
}

export interface AccountFailure {
  ok: false;
  // the core's own text, shown only when no russian text is known for the reason
  error: string;
  reason: string;
  // seconds, sent with `locked` (and sometimes `rate_limited`)
  retryAfter?: number;
}

export type AccountResult = AccountOk | AccountFailure;
export type PlainResult = { ok: true } | AccountFailure;

const str = (v: unknown): string => (typeof v === "string" ? v : "");

function failureOf(p: Record<string, unknown>): AccountFailure {
  const error = str(p["error"]) || "ядро не назвало причину";
  // a bare envelope (the sidecar crashed inside the app) has no reason
  const out: AccountFailure = { ok: false, error, reason: str(p["reason"]) || "core_error" };
  const after = p["retry_after"];
  if (typeof after === "number" && Number.isFinite(after) && after > 0) out.retryAfter = Math.ceil(after);
  return out;
}

// register, login and whoami: never throws, a broken envelope becomes a bad_shape failure
export function parseAccountEnvelope(payload: unknown): AccountResult {
  if (typeof payload !== "object" || payload === null) return { ok: false, error: "ответ ядра не разобран", reason: "bad_shape" };
  const p = payload as Record<string, unknown>;
  if (p["ok"] === false) return failureOf(p);
  const login = str(p["login"]);
  if (p["ok"] !== true || !login) return { ok: false, error: "в ответе ядра нет логина", reason: "bad_shape" };
  return { ok: true, login, role: str(p["role"]) || "user", mustChange: p["must_change_password"] === true };
}

// password, logout and ticket submit: only success or failure matters
export function parsePlainEnvelope(payload: unknown): PlainResult {
  if (typeof payload !== "object" || payload === null) return { ok: false, error: "ответ ядра не разобран", reason: "bad_shape" };
  const p = payload as Record<string, unknown>;
  if (p["ok"] === true) return { ok: true };
  return failureOf(p);
}

export const roleLabel = (role: string): string => (role === "admin" ? "администратор" : "пользователь");

// ---- pages of the card ---------------------------------------------------------------------------------

export type AuthPage = "login" | "register" | "forgot" | "change";

export interface PageCopy {
  title: string;
  // the line under the title: plain words, then a link to the neighbour page (empty when the page has no link)
  lead: string;
  link: string;
  to: AuthPage | "";
}

export const COPY: Record<AuthPage, PageCopy> = {
  login: { title: "Вход в IsoCode", lead: "Нет аккаунта?", link: "Регистрация", to: "register" },
  register: { title: "Создание аккаунта", lead: "Уже есть аккаунт?", link: "Войти", to: "login" },
  forgot: { title: "Восстановление доступа", lead: "Вспомнили пароль?", link: "Войти", to: "login" },
  change: { title: "Смена пароля", lead: "Временный пароль нужно заменить на свой.", link: "", to: "" },
};

export const isAuthPage = (v: unknown): v is AuthPage => v === "login" || v === "register" || v === "forgot" || v === "change";

// ---- input rules (the same as the gateway's, docs/ACCOUNTS.md) -----------------------------------------

export const LOGIN_MIN = 3;
export const LOGIN_MAX = 32;
export const PASSWORD_MIN = 10;
export const PASSWORD_MAX = 128;
export const CONTACT_MAX = 200;

// the gateway normalises before checking: NFKC, lower case, no spaces at the edges
export const normalizeLogin = (value: string): string => value.normalize("NFKC").trim().toLowerCase();

export type LoginProblem = "" | "short" | "long" | "start" | "chars";

export function loginProblem(value: string): LoginProblem {
  const login = normalizeLogin(value);
  if (login.length < LOGIN_MIN) return "short";
  if (login.length > LOGIN_MAX) return "long";
  if (!/^[a-z0-9_.-]+$/.test(login)) return "chars";
  return /^[a-z0-9]/.test(login) ? "" : "start";
}

export const LOGIN_PROBLEMS: Record<Exclude<LoginProblem, "">, string> = {
  short: `Минимум ${LOGIN_MIN} символа`,
  long: `Не больше ${LOGIN_MAX} символов`,
  start: "Начните с буквы или цифры",
  chars: "Только a-z, 0-9, _ . -",
};

export type PasswordProblem = "" | "short" | "long" | "login";

export function passwordProblem(password: string, login = ""): PasswordProblem {
  if ([...password].length < PASSWORD_MIN) return "short";
  if ([...password].length > PASSWORD_MAX) return "long";
  return login && normalizeLogin(password) === normalizeLogin(login) ? "login" : "";
}

export const PASSWORD_PROBLEMS: Record<Exclude<PasswordProblem, "">, string> = {
  short: `Минимум ${PASSWORD_MIN} символов`,
  long: `Не больше ${PASSWORD_MAX} символов`,
  login: "Пароль не должен совпадать с логином",
};

export const MISMATCH = "Пароли не совпадают";

// a live hint under a field: nothing typed yet, a rule broken, a rule kept
export type RuleState = "idle" | "bad" | "ok";

export const loginRule = (value: string): RuleState => (!value.trim() ? "idle" : loginProblem(value) ? "bad" : "ok");
export const passwordRule = (value: string, login = ""): RuleState => (!value ? "idle" : passwordProblem(value, login) ? "bad" : "ok");
export const matchRule = (password: string, repeat: string): RuleState => (!repeat ? "idle" : password === repeat ? "ok" : "bad");

// ---- password strength: a local guess, the gateway has the last word -----------------------------------

export interface Strength {
  // 0 weak ... 4 strong; 0 also when nothing is typed (see `empty`)
  score: 0 | 1 | 2 | 3 | 4;
  label: string;
  empty: boolean;
}

const COMMON = ["password", "passw0rd", "qwerty", "qwertyuiop", "123456", "12345678", "123456789", "1234567890", "iloveyou", "letmein", "welcome", "admin", "isocode", "пароль", "йцукен"];
const LABELS = ["слабый", "простоват", "нормальный", "хороший", "крепкий"];

export function passwordStrength(password: string): Strength {
  if (!password) return { score: 0, label: "", empty: true };
  const chars = [...password];
  const lower = password.toLowerCase();
  // a common word with a few digits after it is still a common password
  const stem = lower.replace(/[0-9!@#$%^&*._-]+$/, "");
  if (COMMON.some((word) => lower === word || stem === word)) return { score: 0, label: LABELS[0]!, empty: false };
  const pool = (/[a-zа-яё]/.test(lower) ? 26 : 0) + (/[A-ZА-ЯЁ]/.test(password) ? 26 : 0) + (/[0-9]/.test(password) ? 10 : 0) + (/[^a-zA-Zа-яёА-ЯЁ0-9]/.test(password) ? 33 : 0);
  // repeated characters add little: count each distinct one at most twice
  const effective = Math.min(chars.length, new Set(chars).size * 2);
  const bits = effective * Math.log2(Math.max(pool, 2));
  let score: 0 | 1 | 2 | 3 | 4 = bits < 28 ? 0 : bits < 44 ? 1 : bits < 60 ? 2 : bits < 80 ? 3 : 4;
  // below the minimum length it cannot be better than "простоват"
  if (chars.length < PASSWORD_MIN && score > 1) score = 1;
  return { score, label: LABELS[score]!, empty: false };
}

// ---- lock countdown ------------------------------------------------------------------------------------

// "12:34", and "1:02:03" past an hour
export function formatCountdown(seconds: number): string {
  const s = Math.max(0, Math.ceil(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

// whole seconds left until a moment, never negative
export const secondsLeft = (untilMs: number, nowMs: number): number => Math.max(0, Math.ceil((untilMs - nowMs) / 1000));

// ---- error texts ---------------------------------------------------------------------------------------

// a message for the label row of a field. a new `id` shakes the field and shows the text for 3 s; the same id only
// updates the text (a lock counting down). `sticky` keeps it until the screen drops it
export interface FieldError {
  id: number;
  text: string;
  sticky?: boolean;
}

let errorCounter = 0;
export const nextErrorId = (): number => ++errorCounter;

export type ErrorField = "login" | "old" | "password" | "repeat" | "contact" | "form";
export type ErrorContext = "login" | "register" | "change" | "ticket";

export interface ErrorView {
  text: string;
  // which row of the card carries the message; "form" is the line above the button
  field: ErrorField;
  // true while a lock runs: the message stays and counts down instead of fading after 3 s
  countdown: boolean;
  // red border on the other fields of the form as well (a wrong login or password is not told apart)
  all: boolean;
}

// the text for one failure. `left` is the seconds of the lock still running (see secondsLeft), only used when `countdown`
export function errorView(failure: AccountFailure, context: ErrorContext, left?: number): ErrorView {
  const view = (text: string, field: ErrorField, extra: Partial<ErrorView> = {}): ErrorView => ({ text, field, countdown: false, all: false, ...extra });
  const wait = left ?? failure.retryAfter ?? 0;
  switch (failure.reason) {
    case "invalid_credentials":
      // after a rejected password change the old password is the wrong one
      return context === "change" ? view("Старый пароль не подошёл", "old") : view("Неверный логин или пароль", "password", { all: true });
    case "locked":
      return view(`Вход закрыт, попробуйте через ${formatCountdown(wait)}`, "password", { countdown: true, all: true });
    case "rate_limited":
      return failure.retryAfter
        ? view(`Слишком много попыток, подождите ${formatCountdown(wait)}`, "form", { countdown: true })
        : view(context === "ticket" ? "Слишком много запросов, попробуйте через час" : "Слишком много попыток, попробуйте позже", "form");
    case "weak_password":
      return view("Слишком простой пароль", "password");
    case "login_taken":
      return view("Логин занят", "login");
    case "bad_login":
      return view("Логин не подходит", "login");
    case "unreachable":
      return view("Нет связи с сервером", "form");
    case "insecure_url":
      return view("Адрес сервиса без шифрования, соединение отклонено", "form");
    case "must_change_password":
      return view("Сначала смените временный пароль", "form");
    case "no_session":
    case "unauthorized":
      return view("Сессия закончилась, войдите заново", "form");
    case "no_service":
      return view("Адрес сервиса не задан", "form");
    case "bad_url":
      return view("Адрес сервиса указан неверно", "form");
    case "core_error":
      return view("Ядро приложения не отвечает", "form");
    default:
      // anything else: what the service or the core said, verbatim
      return view(failure.error || "Не получилось, попробуйте ещё раз", "form");
  }
}

// ---- who is signed in ----------------------------------------------------------------------------------

export interface Session {
  login: string;
  role: string;
  mustChange: boolean;
}

// ---- preview flags of the sign-in screen ---------------------------------------------------------------

export const ACCOUNT_MODES = ["ok", "badpass", "locked", "taken", "weak", "offline", "mustchange", "admin"] as const;
export type AccountMode = (typeof ACCOUNT_MODES)[number];

export interface AuthPreview {
  // #/login?account=...: what the stub answers
  account: AccountMode;
  // #/login?page=register|forgot|change: the page the card opens on
  page: AuthPage | "";
  // #/login?guest=...: opens the guest sheet at once (the guest stub reads the value itself)
  guest: boolean;
  // #/login?...&go: fills the fields with demo values and presses the button, so a state can be looked at without typing
  go: boolean;
}

export function parseAuthPreview(hash: string): AuthPreview {
  const q = new URLSearchParams(hash.split("?")[1] ?? "");
  const account = q.get("account") ?? "";
  const page = q.get("page") ?? "";
  return {
    account: (ACCOUNT_MODES as readonly string[]).includes(account) ? (account as AccountMode) : "ok",
    page: isAuthPage(page) && page !== "login" ? page : "",
    guest: q.has("guest"),
    go: q.has("go"),
  };
}

// what &go types into the fields of the preview (the stub accepts any values, these are only for the eye)
export const DEMO = { login: "demo", password: "demo-password-1", contact: "@demo" } as const;
