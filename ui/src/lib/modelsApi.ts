// calls of `harness models list|pull` and `harness provider list|test|set|remove` (docs/MODELS.md). every call goes through the
// sidecar helpers of api.ts. a key goes to the core on stdin only, never as an argument, and is not kept here: it lives as
// long as one call. a plain browser tab has no sidecar: mocks/models-stub.ts answers in the same wire shapes (never inside the app,
// where a failing sidecar is a failure the person sees). preview flags: lib/preview.ts

import { execSidecar, runWithStdin } from "./api";
import { inTauri } from "./env";
import { LineSplitter } from "./gitfix";
import {
  cleanText, parseFailure, parseModelsList, parseProviderList, parsePullLine, parseTestResult, validateModelName,
  type CoreFailure, type PullProgress, type Protocol, type ProviderModels, type ProviderRow, type TestOk,
} from "./models";
import { modelsPreview } from "./preview";
import { sidecarCommand } from "./sidecar";

type Wire = { ok: boolean; [k: string]: unknown };

const fail = (reason: string, error: string): CoreFailure => ({ ok: false, reason, error });
// a line break inside a key would shift the lines the core reads
const hasBreak = (value: string) => /[\r\n]/.test(value);

async function exec(args: string[], stdin?: string): Promise<Wire> {
  if (!inTauri()) {
    const { mockModels } = await import("../mocks/models-stub");
    return mockModels(args, stdin, modelsPreview());
  }
  try {
    return stdin === undefined ? await execSidecar(args) : await runWithStdin(args, stdin);
  } catch (err) {
    return { ok: false, reason: "core_error", error: err instanceof Error ? err.message : String(err) };
  }
}

// "--name=value": a value that starts with a dash is still a value
const eq = (name: string, value: string) => `${name}=${value}`;

export async function modelsList(root: string, provider?: string): Promise<{ ok: true; providers: ProviderModels[] } | CoreFailure> {
  const args = ["models", "list", "--root", root, "--json"];
  if (provider) args.push(eq("--provider", provider));
  return parseModelsList(await exec(args));
}

export async function providerList(root: string): Promise<{ ok: true; providers: ProviderRow[] } | CoreFailure> {
  return parseProviderList(await exec(["provider", "list", "--root", root, "--json"]));
}

// a saved provider by name, or an unsaved one by address (the key then comes on stdin)
export interface TestInput {
  name?: string;
  baseUrl?: string;
  protocol?: Protocol;
  key?: string;
  model?: string;
  // one request with a single-token answer; costs a few tokens
  probe?: boolean;
}

export async function providerTest(root: string, input: TestInput): Promise<TestOk | CoreFailure> {
  const args = ["provider", "test", "--root", root, "--json"];
  if (input.name) args.push(eq("--name", input.name));
  else args.push(eq("--base-url", input.baseUrl ?? ""), "--protocol", input.protocol ?? "openai");
  if (input.model) args.push(eq("--model", input.model));
  if (input.probe) args.push("--probe");
  const key = input.name ? "" : (input.key ?? "").trim();
  if (hasBreak(key)) return fail("bad_request", "Ключ не должен содержать перевод строки");
  if (key) args.push("--key-stdin");
  return parseTestResult(await exec(args, key || undefined));
}

export interface ProviderPatch {
  model?: string;
  active?: boolean;
  primary?: boolean;
  // a name sets it, "" clears it
  fallback?: string;
}

export async function providerSet(root: string, name: string, patch: ProviderPatch): Promise<{ ok: true } | CoreFailure> {
  const args = ["provider", "set", "--root", root, eq("--name", name), "--json"];
  if (patch.model !== undefined) args.push(eq("--model", patch.model));
  if (patch.active !== undefined) args.push(patch.active ? "--active" : "--inactive");
  if (patch.primary) args.push("--primary");
  if (patch.fallback !== undefined) args.push(patch.fallback ? eq("--fallback", patch.fallback) : "--no-fallback");
  const wire = await exec(args);
  return wire.ok === true ? { ok: true } : parseFailure(wire);
}

export interface RemoveOk {
  ok: true;
  removed: string;
  fallbacksCleared: string[];
  activeLeft: number;
}

export async function providerRemove(root: string, name: string): Promise<RemoveOk | CoreFailure> {
  const wire = await exec(["provider", "remove", "--root", root, eq("--name", name), "--json"]);
  if (wire.ok !== true) return parseFailure(wire);
  const cleared = Array.isArray(wire.fallbacks_cleared) ? wire.fallbacks_cleared.map((n) => cleanText(n, 80)).filter(Boolean) : [];
  const left = Number(wire.active_left);
  return { ok: true, removed: cleanText(wire.removed, 80) || name, fallbacksCleared: cleared, activeLeft: Number.isInteger(left) && left >= 0 ? left : 0 };
}

export type PullResult = { ok: true; model: string } | CoreFailure;

export interface PullHandle {
  done: Promise<PullResult>;
  cancel(): void;
}

// downloads a model through an ollama provider. progress lines arrive before the closing envelope (like the portable git install)
export function modelsPull(root: string, provider: string, model: string, onProgress: (p: PullProgress) => void): PullHandle {
  const bad = validateModelName(model);
  if (bad) return { done: Promise.resolve(fail("bad_request", bad)), cancel: () => undefined };
  const args = ["models", "pull", "--root", root, eq("--provider", provider), eq("--model", model), "--json"];
  let cancelled = false;
  let kill: () => void = () => undefined;
  let closing: Wire | null = null;
  let err = "";
  const splitter = new LineSplitter();
  const take = (line: string) => {
    const parsed = parsePullLine(line);
    if (parsed?.kind === "progress") onProgress(parsed.progress);
    else if (parsed?.kind === "result") closing = parsed.payload;
  };

  const finish = (code: number | null): PullResult => {
    splitter.flush().forEach(take);
    const wire = closing as Wire | null;
    if (cancelled) return fail("cancelled", "Скачивание отменено");
    if (!wire) return fail("core_error", `ядро завершилось (код ${code}) без ответа${err.trim() ? `: ${cleanText(err)}` : ""}`);
    return wire.ok === true ? { ok: true, model: cleanText(wire.model) || model } : parseFailure(wire);
  };

  const done = (async (): Promise<PullResult> => {
    if (!inTauri()) {
      const ctl = new AbortController();
      kill = () => ctl.abort();
      const { mockModels } = await import("../mocks/models-stub");
      closing = await mockModels(args, undefined, modelsPreview(), { emit: (line) => splitter.push(`${line}\n`).forEach(take), signal: ctl.signal });
      return finish(0);
    }
    try {
      const cmd = await sidecarCommand(args);
      cmd.stdout.on("data", (chunk) => splitter.push(String(chunk)).forEach(take));
      cmd.stderr.on("data", (chunk) => (err += chunk));
      const closed = new Promise<number | null>((resolve) => {
        cmd.on("close", (data) => resolve(data.code));
        cmd.on("error", () => resolve(null));
      });
      const child = await cmd.spawn();
      kill = () => void child.kill().catch(() => undefined);
      // the cancel came while the process was still starting
      if (cancelled) kill();
      return finish(await closed);
    } catch (e) {
      return cancelled ? fail("cancelled", "Скачивание отменено") : fail("core_error", e instanceof Error ? e.message : String(e));
    }
  })();

  return {
    done,
    cancel: () => {
      cancelled = true;
      kill();
    },
  };
}
