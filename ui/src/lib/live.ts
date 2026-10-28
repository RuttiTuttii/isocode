// where the chat gets its events from. three sources, picked by LiveConfig:
//   demo   - the scripted scenario (lib/scenario.ts), no core involved
//   live   - the python core: `harness stream --follow` next to `harness worker run`, both as Tauri sidecars
//   replay - recorded real `harness stream` output (src/mocks/*.ndjson) for browser dev, where no sidecar exists
// the source is chosen from the hash query (#/?task=ID&root=PATH, #/?demo, #/?replay=offline) or localStorage

import { inTauri } from "./env";
import { sidecarCommand } from "./sidecar";
import { projects } from "./projectStore.svelte";
import { loadSetup } from "./setup";
import { modelArgs } from "./models";
import { lineBuffer, parseStreamLine, type StreamEvent } from "./events";
import offlineFixture from "../mocks/stream-offline.ndjson?raw";
import recoveryFixture from "../mocks/stream-recovery.ndjson?raw";
import modelFixture from "../mocks/stream-model.ndjson?raw";

export interface LiveConfig {
  mode: "demo" | "live" | "replay";
  root: string;
  task: string;
  // true runs the worker with template stubs and no model (harness worker run --offline). null: not decided yet, the
  // workspace decides from the providers (offline only when none is active) before the run starts; ?offline=1|0 forces it
  offline: boolean | null;
  // the choice from the chat picker, passed to the core as --provider and --model (empty: the core picks its primary)
  provider: string;
  model: string;
  replay: string;
}

export const replayFixtures: Record<string, string> = { offline: offlineFixture, recovery: recoveryFixture, model: modelFixture };

const STORE_KEY = "harness.live";

function stored(): Partial<LiveConfig> {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    return raw ? (JSON.parse(raw) as Partial<LiveConfig>) : {};
  } catch {
    return {};
  }
}

export function readConfig(): LiveConfig {
  const saved = stored();
  const query = new URLSearchParams(location.hash.split("?")[1] ?? "");
  const demo = query.has("demo") || import.meta.env.VITE_DEMO === "1" || saved.mode === "demo";
  const replay = query.get("replay") ?? "";
  const task = query.get("task") ?? saved.task ?? "";
  return {
    mode: demo ? "demo" : replay ? "replay" : "live",
    // the open project is the one source of the root; ?root= stays as a developer override, the old saved
    // values only answer when no project exists at all
    root: query.get("root") ?? (projects.root || saved.root || loadSetup().root),
    task,
    offline: query.has("offline") ? query.get("offline") !== "0" : null,
    provider: "",
    model: "",
    replay: replay in replayFixtures ? replay : "offline",
  };
}

export interface CoreRun {
  // resolves when the stream ended, normally or because it was stopped
  finished: Promise<void>;
  stop(): void;
}

export interface RunSinks {
  onEvent(event: StreamEvent): void;
  onFailure(message: string): void;
}

export { inTauri };

// recorded events come back at a readable pace, the way a live run would
function replayDelay(event: StreamEvent): number {
  switch (event.type) {
    case "delegation_started":
    case "task_created":
      return 650;
    case "command_finished":
    case "tool_call_finished":
      return 700;
    case "attempt_failed":
    case "diff_ready":
    case "review_check":
      return 900;
    case "delegation_state":
      return 350;
    default:
      return 250;
  }
}

export function startReplay(name: string, sinks: RunSinks): CoreRun {
  let stopped = false;
  const lines = (replayFixtures[name] ?? offlineFixture).split("\n");
  const finished = (async () => {
    for (const line of lines) {
      if (stopped) return;
      const parsed = parseStreamLine(line);
      if (parsed.kind !== "event") continue;
      await new Promise((resolve) => setTimeout(resolve, replayDelay(parsed.event)));
      if (stopped) return;
      sinks.onEvent(parsed.event);
    }
  })();
  return { finished, stop: () => (stopped = true) };
}

interface Child {
  kill(): Promise<void>;
}

// spawn the stream first and wait for its first line, otherwise `--new` could miss the worker's opening rows
export function startSidecars(config: LiveConfig, sinks: RunSinks): CoreRun {
  let stopped = false;
  const children: Child[] = [];
  const stop = () => {
    stopped = true;
    for (const child of children) void child.kill().catch(() => undefined);
  };

  const finished = (async () => {
    let sawTurnEnd = false;
    let firstLine: () => void = () => undefined;
    const started = new Promise<void>((resolve) => (firstLine = resolve));

    const buffer = lineBuffer((line) => {
      const parsed = parseStreamLine(line);
      if (parsed.kind === "failure") sinks.onFailure(parsed.error);
      if (parsed.kind !== "event") return;
      firstLine();
      if (parsed.event.type === "turn_finished") sawTurnEnd = true;
      if (!stopped) sinks.onEvent(parsed.event);
    });

    const streamCmd = await sidecarCommand(["stream", "--root", config.root, "--task", config.task, "--follow", "--new", "--json"]);
    const streamClosed = new Promise<void>((resolve) => {
      streamCmd.on("close", () => {
        buffer.flush();
        resolve();
      });
      streamCmd.on("error", (message) => {
        sinks.onFailure(String(message));
        resolve();
      });
    });
    streamCmd.stdout.on("data", (chunk) => buffer.push(chunk));
    children.push(await streamCmd.spawn());
    await Promise.race([started, new Promise((resolve) => setTimeout(resolve, 2500))]);

    const workerArgs = ["worker", "run", "--root", config.root, "--task", config.task, "--json", ...modelArgs(config)];
    const workerCmd = await sidecarCommand(workerArgs);
    let workerOut = "";
    workerCmd.stdout.on("data", (chunk) => (workerOut += chunk));
    const workerClosed = new Promise<number | null>((resolve) => {
      workerCmd.on("close", (data) => resolve(data.code));
      workerCmd.on("error", () => resolve(null));
    });
    children.push(await workerCmd.spawn());
    const code = await workerClosed;

    if (!stopped && !sawTurnEnd) {
      // the worker died before it wrote its closing event (bad task, no worktree): its stdout says why
      const last = workerOut.trim().split("\n").pop() ?? "";
      const parsed = parseStreamLine(last);
      sinks.onFailure(parsed.kind === "failure" ? parsed.error : `worker exited with code ${code}`);
      stop();
    }
    await streamClosed;
  })().catch((err) => {
    if (!stopped) sinks.onFailure(err instanceof Error ? err.message : String(err));
  });

  return { finished, stop };
}

export function startRun(config: LiveConfig, sinks: RunSinks): CoreRun {
  return config.mode === "replay" ? startReplay(config.replay, sinks) : startSidecars(config, sinks);
}
