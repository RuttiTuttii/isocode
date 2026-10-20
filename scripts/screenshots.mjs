// README screenshots, reproducible: drives headless Chrome over the DevTools protocol (node 22+, no packages).
//   cd ui && npm run dev -- --port 1434      (another terminal)
//   node scripts/screenshots.mjs http://localhost:1434
// writes docs/assets/screenshots/*.png. motion is switched off first so no frame is caught mid-animation.
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const base = (process.argv[2] ?? "http://localhost:1434").replace(/\/$/, "");
const out = resolve(import.meta.dirname, "..", "docs", "assets", "screenshots");
const chrome = process.env.CHROME ?? "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
mkdirSync(out, { recursive: true });

const port = 9333 + Math.floor(Math.random() * 400);
const proc = spawn(chrome, ["--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${mkdtempSync(join(tmpdir(), "shots-"))}`, "--hide-scrollbars", "--no-first-run", "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function connect() {
  for (let i = 0; i < 50; i++) {
    try {
      const targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
      const page = targets.find((t) => t.type === "page");
      if (page) return page.webSocketDebuggerUrl;
    } catch { /* chrome is still starting */ }
    await sleep(200);
  }
  throw new Error("chrome did not start");
}

const ws = new WebSocket(await connect());
await new Promise((r) => (ws.onopen = r));
let seq = 0;
const pending = new Map();
ws.onmessage = (e) => {
  const msg = JSON.parse(e.data);
  if (msg.id && pending.has(msg.id)) pending.get(msg.id)(msg);
};
const send = (method, params = {}) => new Promise((resolve, reject) => {
  const id = ++seq;
  pending.set(id, (m) => (m.error ? reject(new Error(`${method}: ${m.error.message}`)) : resolve(m.result)));
  ws.send(JSON.stringify({ id, method, params }));
});
const run = async (expression) => {
  const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description ?? "script failed");
  return r.result.value;
};

async function open(url, width = 1280, height = 800, scale = 2) {
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: scale, mobile: false });
  await send("Page.navigate", { url: "about:blank" });
  await send("Page.navigate", { url });
  await sleep(900);
}
const prefs = (theme, setup) =>
  run(`localStorage.clear(); localStorage.setItem('isocode.theme','${theme}'); localStorage.setItem('isocode.motion','off'); ${setup ? `localStorage.setItem('isocode.setup', JSON.stringify(${JSON.stringify(setup)}));` : ""} 1`);
const reload = async () => { await send("Page.reload"); await sleep(1500); };
async function shot(name) {
  const { data } = await send("Page.captureScreenshot", { format: "png" });
  writeFileSync(join(out, `${name}.png`), Buffer.from(data, "base64"));
  console.log("wrote", name);
}
const click = (re) => run(`(async()=>{const b=[...document.querySelectorAll('button')].find(x=>/${re}/.test(x.textContent)&&!x.disabled); if(!b) return 'no button ${re}'; b.click(); await new Promise(r=>setTimeout(r,700)); return 'ok'})()`);
const waitFor = async (selector, ms = 60000) => {
  for (let t = 0; t < ms; t += 500) { if (await run(`!!document.querySelector(${JSON.stringify(selector)})`)) return; await sleep(500); }
  throw new Error(`timeout waiting for ${selector}`);
};

const done = { done: true, root: ".", provider: "openai", model: "" };
const only = process.env.ONLY ?? ""; // ONLY=typography redraws just the type specimen
for (const theme of only ? [] : ["light", "dark"]) {
  // first launch: welcome, the machine check, the stacked provider cards
  await open(`${base}/#/`); await prefs(theme); await reload();
  await shot(`setup-welcome-${theme}`);
  await click("Начать"); await sleep(2500);
  await shot(`setup-system-${theme}`);
  await click("Дальше"); await sleep(900);
  await click("Создать конфигурацию"); await sleep(1200);
  await shot(`setup-model-${theme}`);

  // a machine that cannot work: the full-screen critical error (browser mock: preflight=fail)
  await open(`${base}/#/?preflight=fail`); await prefs(theme); await reload(); await sleep(1500);
  await shot(`setup-critical-${theme}`);

  // the workspace playing back a recorded real run: delegations, terminals, diff, verdict
  await open(`${base}/#/?replay=offline`); await prefs(theme, done); await reload();
  await waitFor(".verdict");
  await sleep(1200);
  await run(`document.querySelectorAll('.deleg .head').forEach((h) => h.getAttribute('aria-expanded') === 'false' && h.click()); 1`);
  await sleep(900);
  await run(`document.querySelector('.scroll')?.scrollTo(0, 0); 1`);
  await shot(`workspace-run-${theme}`);
  await run(`document.querySelector('.scroll')?.scrollTo(0, 1e6); 1`); await sleep(500);
  await shot(`workspace-review-${theme}`);

  // a run that recovers from a broken model answer and a failing test
  await open(`${base}/#/?replay=recovery`); await prefs(theme, done); await reload();
  await waitFor(".meta", 60000); await sleep(800);
  await run(`document.querySelectorAll('.deleg .head').forEach((h) => h.getAttribute('aria-expanded') === 'false' && h.click()); 1`);
  await sleep(900);
  await shot(`workspace-recovery-${theme}`);
}

await open(pathToFileURL(resolve(import.meta.dirname, "..", "docs", "design", "typography.html")).href, 1312, 700, 2);
await shot("typography");
ws.close(); proc.kill();
