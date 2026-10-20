// are we inside the Tauri shell (sidecar available) or a plain browser tab (dev, fixtures only)
export function inTauri(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}
