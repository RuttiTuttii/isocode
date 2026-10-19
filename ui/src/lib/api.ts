// sidecar client for the python core, see docs/API_CONTRACT.md (contract v1)
// every call spawns `harness <cmd> --json`, reads one json object from stdout
// mock mode serves fixtures from src/mocks/ until the backend lands --json

import type { DoctorResult, InitResult, EventsResult, TaskResult, FailureEnvelope } from "./types";
import { isFailure } from "./types";
import doctorFixture from "../mocks/doctor.json";
import initFixture from "../mocks/init.json";

const MOCK_KEY = "harness.mock";
const CONTRACT_VERSION = 1;

// live is the default now that the sidecar speaks contract v1;
// fixtures only serve as a fallback when the binary is missing or crashes
function defaultMock(): boolean {
  // build-time flag wins when set, otherwise fall back to stored choice
  const flag = import.meta.env.VITE_MOCK as string | undefined;
  if (flag === "0" || flag === "false") return false;
  if (flag === "1" || flag === "true") return true;
  try {
    const stored = localStorage.getItem(MOCK_KEY);
    if (stored !== null) return stored !== "0";
  } catch {
    // storage can be unavailable in some webviews, live is the safe default
  }
  return false;
}

let mockMode = defaultMock();

export function getMockMode(): boolean {
  return mockMode;
}

export function setMockMode(value: boolean): void {
  // persist the choice so a reload keeps the same data source
  mockMode = value;
  try {
    localStorage.setItem(MOCK_KEY, value ? "1" : "0");
  } catch {
    // ignore storage errors, in-memory flag still applies
  }
}

export function contractVersion(): number {
  return CONTRACT_VERSION;
}

function failure(message: string): FailureEnvelope {
  // single constructor keeps the envelope shape consistent everywhere
  return { ok: false, error: message };
}

function parseStdout(raw: string): { ok: boolean; [k: string]: unknown } {
  // contract: stdout holds exactly one json object, human text goes to stderr
  const trimmed = raw.trim();
  if (!trimmed) throw new Error("sidecar returned empty stdout");
  const parsed: unknown = JSON.parse(trimmed);
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("sidecar stdout was not a json object");
  }
  return parsed as { ok: boolean; [k: string]: unknown };
}

function guardDoctor(payload: { ok: boolean; [k: string]: unknown }): DoctorResult {
  // light shape check against the contract, extra fields stay allowed
  if (isFailure(payload)) return payload;
  const p = payload as Record<string, unknown>;
  const providers = p["providers"];
  const ok =
    typeof p["config"] === "string" &&
    typeof p["db"] === "string" &&
    Array.isArray(providers) &&
    providers.every(
      (entry) =>
        typeof entry === "object" &&
        entry !== null &&
        typeof (entry as Record<string, unknown>)["name"] === "string" &&
        typeof (entry as Record<string, unknown>)["alive"] === "boolean"
    ) &&
    (typeof p["runtime"] === "string" || p["runtime"] === null);
  if (!ok) return failure("doctor payload failed contract v1 validation");
  return payload as unknown as DoctorResult;
}

function guardInit(payload: { ok: boolean; [k: string]: unknown }): InitResult {
  // same idea: required fields present with the right json types
  if (isFailure(payload)) return payload;
  const p = payload as Record<string, unknown>;
  const ok =
    typeof p["config"] === "string" &&
    typeof p["db"] === "string" &&
    typeof p["tables"] === "number";
  if (!ok) return failure("init payload failed contract v1 validation");
  return payload as unknown as InitResult;
}

async function execSidecar(args: string[]): Promise<{ ok: boolean; [k: string]: unknown }> {
  // dynamic import keeps browser `npm run dev` working with zero tauri globals
  const { Command } = await import("@tauri-apps/plugin-shell");
  const output = await Command.create("harness", args).execute();
  // exit 1 still carries a json envelope per the contract, only 2+ is usage noise
  if (output.code !== 0 && output.code !== 1) {
    throw new Error(`harness exited with code ${output.code}: ${(output.stderr || "").trim()}`);
  }
  return parseStdout(output.stdout);
}

async function withFallback<T>(live: () => Promise<T>, mock: () => T): Promise<T> {
  // if the binary is missing we degrade to fixtures instead of a dead screen
  if (mockMode) return mock();
  try {
    return await live();
  } catch (err) {
    console.warn("sidecar call failed, falling back to mock fixture:", err);
    return mock();
  }
}

export async function runDoctor(root: string): Promise<DoctorResult> {
  const args = ["doctor", "--root", root, "--json"];
  return withFallback(
    async () => guardDoctor(await execSidecar(args)),
    () => guardDoctor(structuredClone(doctorFixture) as { ok: boolean; [k: string]: unknown })
  );
}

export async function runInit(root: string, force = false): Promise<InitResult> {
  const args = force
    ? ["init", "--root", root, "--json", "--force"]
    : ["init", "--root", root, "--json"];
  return withFallback(
    async () => guardInit(await execSidecar(args)),
    () => guardInit(structuredClone(initFixture) as { ok: boolean; [k: string]: unknown })
  );
}

export async function runEvents(root: string, taskId: string, limit = 50): Promise<EventsResult> {
  const args = ["events", "--root", root, "--task", taskId, "--limit", String(limit), "--json"];
  return withFallback(
    async () => {
      const payload = await execSidecar(args);
      if (isFailure(payload)) return payload;
      if (!Array.isArray(payload.events)) return failure("events payload failed contract v1 validation");
      return payload as unknown as EventsResult;
    },
    () => ({ ok: true, events: [] })
  );
}

export async function runTask(root: string, taskId: string): Promise<TaskResult> {
  const args = ["task", "show", "--root", root, "--task", taskId, "--json"];
  return withFallback(
    async () => {
      const payload = await execSidecar(args);
      if (isFailure(payload)) return payload;
      const task = payload.task;
      if (typeof task !== "object" || task === null) return failure("task payload failed contract v1 validation");
      const required = ["id", "title", "status", "branch_name"];
      if (!required.every((key) => typeof (task as Record<string, unknown>)[key] === "string")) {
        return failure("task payload failed contract v1 validation");
      }
      return payload as unknown as TaskResult;
    },
    () => ({
      ok: true,
      task: {
        id: taskId,
        title: "демонстрационная задача",
        status: "REVIEW_PENDING",
        branch_name: `task/${taskId}`,
        worktree_path: null,
        created_at: null,
        completed_at: null,
        reviewer_verdict: "APPROVED",
        merged_at: null,
      },
    })
  );
}

export interface MergeOk {
  ok: true;
  sha: string;
  target: string;
}

// merging changes the user's branch, so there is deliberately no mock fallback: a missing binary is a failure
export async function runPrMerge(root: string, taskId: string): Promise<MergeOk | FailureEnvelope> {
  try {
    const payload = await execSidecar(["pr", "merge", "--root", root, "--task", taskId, "--json"]);
    if (isFailure(payload)) return payload;
    return { ok: true, sha: String(payload.sha ?? ""), target: String(payload.target ?? "main") };
  } catch (err) {
    return failure(err instanceof Error ? err.message : String(err));
  }
}
