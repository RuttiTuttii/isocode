// browser preview only (npm run dev in a plain tab, never inside the app): look at any state from its address.
//   #/?projects=empty            the workspace as if the first run were done (see mocks/projects-stub.ts for the states)
//   #/setup?preflight=git        the first run (preflight modes: lib/api.ts, machine=docker,disk adds findings)
//   &theme=dark|light|system     the colors of that window
//   &motion=off|reduced|full     the motion level of that window ("off" is the "без анимаций" switch)
//   #/?models=ok|loading|hint|dead|unauthorized|empty|many|local             the model picker (mocks/models-stub.ts)
//   #/settings/model?providers=ok|deadone|none|pulling|pullfail|testfail     the providers screen, &open=add|pull|delete &go
// the attributes are written straight onto <html>, nothing is stored

import { inTauri } from "./env";
import { parseModelsPreview, type ModelsPreview } from "./models";

const query = () => new URLSearchParams(location.hash.split("?")[1] ?? "");

// a preview of a workspace state needs no completed setup behind it
export function previewFinished(): boolean {
  return !inTauri() && (query().has("projects") || query().has("models"));
}

// the model flags stick to the page: a screen that rewrites the address (the settings contents list does) must not lose them
let modelsHash = "";
export function modelsPreview(): ModelsPreview {
  if (/[?&](models|providers|open|go)\b/.test(location.hash)) modelsHash = location.hash;
  return parseModelsPreview(modelsHash);
}

export function applyPreview(): void {
  if (inTauri()) return;
  const q = query();
  const root = document.documentElement;
  const theme = q.get("theme");
  if (theme === "light" || theme === "dark" || theme === "system") root.dataset.theme = theme;
  const motion = q.get("motion");
  if (motion === "off" || motion === "reduced" || motion === "full") root.dataset.motion = motion;
}
