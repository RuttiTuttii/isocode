// resource caps of the sandbox (`harness sandbox limits`, docs/API_CONTRACT.md). pure, scripts/sandbox.test.ts covers it

export interface SandboxLimits {
  cpus: number;
  memory_mb: number;
  pids: number;
  wasi_pip: boolean;
}

export const LIMIT_DEFAULTS: SandboxLimits = { cpus: 2, memory_mb: 1024, pids: 256, wasi_pip: true };

// same ranges as SandboxConfig in the core
const RANGES = {
  cpus: { min: 0.1, max: 64, label: "Ядра", int: false },
  memory_mb: { min: 128, max: 262144, label: "Память", int: true },
  pids: { min: 16, max: 65536, label: "Процессы", int: true },
} as const;
export type NumericLimit = keyof typeof RANGES;

// the error text for a typed value, or null when it fits
// a number input bound in svelte hands back a number, a typed draft is a string
export function limitError(key: NumericLimit, raw: string | number): string | null {
  const r = RANGES[key];
  const text = String(raw ?? "").trim().replace(",", ".");
  if (!text) return "Нужно число";
  const n = Number(text);
  if (!Number.isFinite(n)) return "Нужно число";
  if (r.int && !Number.isInteger(n)) return "Нужно целое число";
  if (n < r.min || n > r.max) return `От ${r.min} до ${r.max}`;
  return null;
}

export function parseLimit(raw: string | number): number {
  return Number(String(raw).trim().replace(",", "."));
}

// flags of `harness sandbox limits` for a change
export function limitsArgs(change: Partial<SandboxLimits>): string[] {
  const out: string[] = [];
  if (change.cpus !== undefined) out.push("--cpus", String(change.cpus));
  if (change.memory_mb !== undefined) out.push("--memory-mb", String(change.memory_mb));
  if (change.pids !== undefined) out.push("--pids", String(change.pids));
  if (change.wasi_pip !== undefined) out.push("--pip", change.wasi_pip ? "on" : "off");
  return out;
}

export function isDefault(limits: SandboxLimits): boolean {
  return (Object.keys(LIMIT_DEFAULTS) as (keyof SandboxLimits)[]).every((k) => limits[k] === LIMIT_DEFAULTS[k]);
}
