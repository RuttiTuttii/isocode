// guest sign-in: what `harness guest login|status --json` returns, and how it maps onto the nine screen states.
// pure functions only (npm run test:events covers them); the token never reaches the webview, the core keeps it

export type QuotaState = "ok" | "day_exhausted" | "exhausted";

export interface GuestQuota {
  state: QuotaState;
  remaining: number;
  total: number;
  used: number;
  // null: the service has no daily limit for this guest
  day_remaining: number | null;
  // unix seconds, when the next daily portion arrives
  resets_at: number;
  kind: string;
}

export interface GuestOk {
  ok: true;
  quota: GuestQuota;
  // login only
  provider?: string;
  model?: string;
}

export type GuestReason = "unreachable" | "no_service" | "signup_limit" | "signup_closed" | "bad_shape" | "guest_error" | "no_guest";

export interface GuestFailure {
  ok: false;
  // verbatim from the core, shown as is
  error: string;
  reason: GuestReason | string;
}

export type GuestResult = GuestOk | GuestFailure;

// the daily norm of the service. the core reports only what is left today, not the daily total,
// so the "today" bar is drawn against this constant (and against day_remaining itself if the service ever gives more)
export const DAY_NORM = 50_000;

const STATES: QuotaState[] = ["ok", "day_exhausted", "exhausted"];

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

// accept anything the sidecar printed; never throw, a broken envelope becomes a guest_error failure
export function parseGuestEnvelope(payload: unknown): GuestResult {
  const bad = (error: string): GuestFailure => ({ ok: false, error, reason: "bad_shape" });
  if (typeof payload !== "object" || payload === null) return bad("ответ ядра не разобран");
  const p = payload as Record<string, unknown>;
  if (p["ok"] === false) {
    const error = typeof p["error"] === "string" && p["error"] ? p["error"] : "ядро не назвало причину";
    const reason = typeof p["reason"] === "string" && p["reason"] ? p["reason"] : "guest_error";
    return { ok: false, error, reason };
  }
  if (p["ok"] !== true) return bad("ответ ядра не разобран");
  const q = p["quota"];
  if (typeof q !== "object" || q === null) return bad("в ответе ядра нет квоты");
  const raw = q as Record<string, unknown>;
  const state = raw["state"];
  const remaining = num(raw["remaining"]);
  const total = num(raw["total"]);
  if (!STATES.includes(state as QuotaState) || remaining === null || total === null) return bad("квота в ответе ядра неполная");
  const day = num(raw["day_remaining"]);
  const quota: GuestQuota = {
    state: state as QuotaState,
    remaining,
    total,
    used: num(raw["used"]) ?? Math.max(0, total - remaining),
    day_remaining: day,
    resets_at: num(raw["resets_at"]) ?? 0,
    kind: typeof raw["kind"] === "string" ? raw["kind"] : "guest",
  };
  const ok: GuestOk = { ok: true, quota };
  if (typeof p["provider"] === "string") ok.provider = p["provider"];
  if (typeof p["model"] === "string") ok.model = p["model"];
  return ok;
}

// ---- states of the screen ------------------------------------------------------------------------------

export type GuestView = "idle" | "busy" | "success" | "error" | "unconfigured" | "daily" | "total" | "connected" | "ip";

function failureView(reason: string): GuestView {
  if (reason === "no_service") return "unconfigured";
  if (reason === "signup_limit") return "ip";
  if (reason === "no_guest") return "idle";
  // unreachable, signup_closed, bad_shape, guest_error: the core's own text says which, the card is the same
  return "error";
}

function quotaView(q: GuestQuota, fresh: boolean): GuestView {
  if (q.state === "exhausted") return "total";
  if (q.state === "day_exhausted") return "daily";
  return fresh ? "success" : "connected";
}

// result of `guest login`: a fresh quota is "success"
export function viewFromLogin(result: GuestResult): GuestView {
  return result.ok ? quotaView(result.quota, true) : failureView(result.reason);
}

// result of `guest status` on opening the screen: a quota that already exists is "connected"
export function viewFromStatus(result: GuestResult): GuestView {
  return result.ok ? quotaView(result.quota, false) : failureView(result.reason);
}

// what the card reports when a button is pressed
export type GuestAct = "connect" | "cancel" | "enter" | "own" | "local" | "switch" | "leave" | "leave-yes" | "stay";

// the views that carry a quota block
export function hasQuota(view: GuestView): boolean {
  return view === "success" || view === "connected" || view === "daily" || view === "total";
}

// ---- quota numbers -------------------------------------------------------------------------------------

export type QuotaLevel = "ok" | "low" | "empty";

export function quotaPct(q: GuestQuota): number {
  return q.total > 0 ? Math.min(100, Math.max(0, Math.round((q.remaining / q.total) * 100))) : 0;
}

export function quotaLevel(q: GuestQuota): QuotaLevel {
  return q.remaining <= 0 ? "empty" : quotaPct(q) <= 10 ? "low" : "ok";
}

// what the "today" bar is drawn against
export function dayTotal(q: GuestQuota): number {
  return Math.max(DAY_NORM, q.day_remaining ?? 0);
}

export function dayFraction(q: GuestQuota): number {
  return q.day_remaining === null ? 0 : q.day_remaining / dayTotal(q);
}

const nf = new Intl.NumberFormat("ru-RU");
// ru-RU groups with a no-break space (U+00A0); other ICU builds use a narrow one, normalise so the number never wraps or shifts
export const formatTokens = (n: number): string => nf.format(Math.max(0, Math.round(n))).replace(/[\u00a0\u202f ]/g, "\u00a0");

export interface ResetIn {
  // local wall clock of the next portion, "03:00"
  clock: string;
  // "5 ч 12 мин", "40 мин"
  left: string;
}

// local time of the reset and how long is left. under a minute is shown as a minute, a past moment as "1 мин"
export function resetIn(resetsAt: number, nowMs: number = Date.now()): ResetIn {
  const at = new Date(resetsAt * 1000);
  const clock = at.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit", hour12: false });
  const mins = Math.max(1, Math.ceil((resetsAt * 1000 - nowMs) / 60000));
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  const left = h === 0 ? `${m} мин` : m === 0 ? `${h} ч` : `${h} ч ${m} мин`;
  return { clock, left };
}

export function resetLine(q: GuestQuota, nowMs: number = Date.now()): string {
  if (q.state === "exhausted") return "новых порций не будет";
  if (q.day_remaining === null || !q.resets_at) return "дневного лимита нет";
  const r = resetIn(q.resets_at, nowMs);
  return `новая порция в ${r.clock}, через ${r.left}`;
}
