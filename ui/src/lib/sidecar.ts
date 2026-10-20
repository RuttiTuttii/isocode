// one place that builds the command for the bundled core (tauri externalBin "binaries/harness").
// the built-in sandbox files ship as app resources, the core finds them through HARNESS_WASI_DIR

let wasiDir: string | undefined;

async function sandboxFiles(): Promise<string> {
  if (wasiDir === undefined) {
    try {
      const { resolveResource } = await import("@tauri-apps/api/path");
      wasiDir = await resolveResource("wasi");
    } catch {
      // no resource folder (dev run): the core falls back to its own search paths
      wasiDir = "";
    }
  }
  return wasiDir;
}

export async function sidecarCommand(args: string[]) {
  const { Command } = await import("@tauri-apps/plugin-shell");
  const dir = await sandboxFiles();
  return Command.sidecar("binaries/harness", args, dir ? { env: { HARNESS_WASI_DIR: dir } } : undefined);
}
