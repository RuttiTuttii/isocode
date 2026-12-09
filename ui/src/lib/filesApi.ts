// open or reveal a project file through the core (`harness files open|reveal`, docs/API_CONTRACT.md). the core checks that the path
// stays inside the project and refuses programs, so the ui passes the path as the agent wrote it

import { exec } from "./chatApi";
import { inTauri } from "./env";
import { args, type Failed } from "./coreWire";

export type FileAction = "open" | "reveal";
export type FileResult = { ok: true } | Failed;

const BROWSER_HINT = "Открыть файл можно только в настольном приложении, в браузерном превью это заглушка";

export async function actOnFile(action: FileAction, root: string, path: string): Promise<FileResult> {
  // no sidecar in a browser tab: say so instead of pretending
  if (!inTauri()) return { ok: false, error: BROWSER_HINT, reason: "browser" };
  const wire = await exec(args.filesAct(action, root, path));
  return wire.ok === true ? { ok: true } : { ok: false, error: String(wire["error"] ?? "Ядро не ответило"), reason: String(wire["reason"] ?? "core_error") };
}

export const openProjectFile = (root: string, path: string) => actOnFile("open", root, path);
export const revealProjectFile = (root: string, path: string) => actOnFile("reveal", root, path);
