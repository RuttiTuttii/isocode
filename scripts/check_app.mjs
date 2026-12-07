// starts the desktop app with a debug port on its webview and checks it from the inside:
// the page rendered, the app reports the expected version, the bundled core runs through the shell plugin.
//   node scripts/check_app.mjs <path to app exe> <expected version>
import { spawn, execFileSync } from "node:child_process";
import { mkdtempSync, existsSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [exe, expected] = process.argv.slice(2);
if (!exe || !expected) throw new Error("usage: check_app.mjs <app exe> <expected version>");
const port = 9333;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const app = spawn(exe, [], {
  env: { ...process.env, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${port}` },
  stdio: "ignore",
});
let exited = null;
app.on("exit", (code) => { exited = code; });

// records the first core process the window starts (the first screen calls the core right away, the call can be short)
const coreLog = join(tmpdir(), `isocode-core-${app.pid}.txt`);
const watcher = spawn("powershell", ["-NoProfile", "-Command", [
  `$app = ${app.pid}`,
  "$deadline = (Get-Date).AddSeconds(120)",
  "while ((Get-Date) -lt $deadline) {",
  "  $k = Get-CimInstance Win32_Process -Filter \"Name='harness.exe'\" | Where-Object { $_.ParentProcessId -eq $app } | Select-Object -First 1",
  `  if ($k) { Set-Content -Path '${coreLog.replace(/'/g, "''")}' -Value ('core child: pid ' + $k.ProcessId + ' ' + $k.CommandLine); exit 0 }`,
  "  Start-Sleep -Milliseconds 100",
  "}",
].join("\n")], { stdio: "ignore" });

function fail(msg) {
  console.error(`FAIL ${msg}`);
  // what the machine says about the webview runtime and the app's processes, before they are killed
  const ps = [
    "$id = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'",
    "foreach ($k in \"HKLM:\\SOFTWARE\\WOW6432Node\\Microsoft\\EdgeUpdate\\Clients\\$id\", \"HKCU:\\Software\\Microsoft\\EdgeUpdate\\Clients\\$id\") { $v = (Get-ItemProperty $k -ErrorAction SilentlyContinue).pv; Write-Output \"webview2 runtime at $k : $v\" }",
    "Get-CimInstance Win32_Process -Filter \"Name='msedgewebview2.exe'\" | Where-Object { $_.CommandLine -notmatch '--type=' } | ForEach-Object { Write-Output ('webview2 browser: ' + $_.CommandLine) }",
    "Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -ge 9000 -and $_.LocalPort -lt 10000 } | ForEach-Object { Write-Output ('listen ' + $_.LocalAddress + ':' + $_.LocalPort + ' pid ' + $_.OwningProcess) }",
    "Get-Process | Where-Object { $_.Name -match 'webview|isocode|agent-git|harness' } | ForEach-Object { Write-Output (\"{0} pid {1} window '{2}' {3}\" -f $_.Name, $_.Id, $_.MainWindowTitle, $_.Path) }",
  ].join("; ");
  try { console.error(execFileSync("powershell", ["-NoProfile", "-Command", ps], { encoding: "utf8" })); } catch (e) { console.error(String(e)); }
  try { execFileSync("taskkill", ["/PID", String(app.pid), "/T", "/F"]); } catch {}
  watcher.kill();
  process.exit(1);
}

async function page() {
  for (let i = 0; i < 30; i++) {
    if (exited !== null) fail(`the app exited with code ${exited} before its window opened`);
    // newer webview2 builds may listen on ::1 only
    for (const host of ["127.0.0.1", "[::1]"]) {
      try {
        const list = await (await fetch(`http://${host}:${port}/json`)).json();
        const p = list.find((t) => t.type === "page");
        if (p) return p;
      } catch {}
    }
    await sleep(1000);
  }
  return null;
}

// some webview2 builds keep the debug port closed whatever the env and the policy say. then the check falls back to what
// the window does by itself: its first screen runs the core through the shell plugin, so a harness.exe child of the app
// proves the page loaded its scripts and reached the core. the version comes from the exe's own version resource.
async function processCheck() {
  const { readFileSync } = await import("node:fs");
  let line = "";
  for (let i = 0; i < 60 && !line; i++) {
    if (existsSync(coreLog)) line = readFileSync(coreLog, "utf8").trim();
    else await sleep(1000);
  }
  if (!line) fail("no debug port and the window started no core process");
  console.log(line);
  const ver = execFileSync("powershell", ["-NoProfile", "-Command", `(Get-Item '${exe.replace(/'/g, "''")}').VersionInfo.ProductVersion`], { encoding: "utf8" }).trim();
  console.log(`exe version: ${ver}`);
  if (!ver.startsWith(expected)) fail(`the exe is ${ver}, expected ${expected}`);
  if (exited !== null) fail(`the app exited with code ${exited}`);
  try { execFileSync("taskkill", ["/PID", String(app.pid), "/T", "/F"]); } catch {}
  console.log("app check ok (no debug port: window alive, core started by the window)");
  watcher.kill();
  process.exit(0);
}

const target = await page();
if (!target) await processCheck();
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
let seq = 0;
const waiting = new Map();
ws.onmessage = (e) => {
  const m = JSON.parse(e.data);
  if (m.id && waiting.has(m.id)) { waiting.get(m.id)(m); waiting.delete(m.id); }
};
async function evaluate(expression) {
  const id = ++seq;
  const reply = await new Promise((res) => {
    waiting.set(id, res);
    ws.send(JSON.stringify({ id, method: "Runtime.evaluate", params: { expression, awaitPromise: true, returnByValue: true } }));
  });
  if (reply.result?.exceptionDetails) throw new Error(JSON.stringify(reply.result.exceptionDetails).slice(0, 400));
  return reply.result?.result?.value;
}

// the page has rendered something a user can read
let text = "";
for (let i = 0; i < 30 && !text.trim(); i++) {
  text = (await evaluate("document.body ? document.body.innerText : ''")) ?? "";
  if (!text.trim()) await sleep(1000);
}
if (!text.trim()) fail("the window stayed empty for 30 s");
console.log(`url: ${target.url}`);
console.log(`first screen: ${text.replace(/\s+/g, " ").slice(0, 200)}`);

const version = await evaluate("window.__TAURI_INTERNALS__.invoke('plugin:app|version')");
console.log(`app version: ${version}`);
if (version !== expected) fail(`the app reports ${version}, expected ${expected}`);

// the same call path the app uses for every core command (lib/sidecar.ts)
const run = (args) => evaluate(
  `window.__TAURI_INTERNALS__.invoke('plugin:shell|execute', { program: 'binaries/harness', args: ${JSON.stringify(args)}, options: { sidecar: true } })`,
);
const help = await run(["--help"]);
if (help?.code !== 0) fail(`core --help through the app: ${JSON.stringify(help).slice(0, 400)}`);
const root = mkdtempSync(join(tmpdir(), "isocode-check-"));
const init = await run(["init", "--root", root]);
if (init?.code !== 0) fail(`core init through the app: ${JSON.stringify(init).slice(0, 400)}`);
for (const rel of ["config.yaml", ".harness/harness.db"]) {
  if (!existsSync(join(root, rel))) fail(`core init through the app did not create ${rel}`);
}
console.log("core through the app: --help and init ok");

// screenshots of the screens a user meets first, with the text each one shows (SHOTS_DIR set)
if (process.env.SHOTS_DIR) {
  const { writeFileSync } = await import("node:fs");
  const call = (method, params = {}) => new Promise((res) => {
    const id = ++seq; waiting.set(id, res); ws.send(JSON.stringify({ id, method, params }));
  });
  await call("Emulation.setDeviceMetricsOverride", { width: 1280, height: 800, deviceScaleFactor: 2, mobile: false });
  const routes = [["first", null], ["setup", "#/setup"], ["login", "#/login"], ["register", "#/login?page=register"], ["settings", "#/settings"]];
  for (const [name, hash] of routes) {
    if (hash) await evaluate(`location.hash = ${JSON.stringify(hash)}`);
    await sleep(4000);
    const shot = await call("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(process.env.SHOTS_DIR, `${name}.png`), Buffer.from(shot.result.data, "base64"));
    const seen = (await evaluate("document.body.innerText")) ?? "";
    writeFileSync(join(process.env.SHOTS_DIR, `${name}.txt`), seen);
    console.log(`shot ${name}: ${seen.replace(/\s+/g, " ").slice(0, 160)}`);
  }
}

ws.close();
try { execFileSync("taskkill", ["/PID", String(app.pid), "/T", "/F"]); } catch {}
await sleep(2000);
rmSync(root, { recursive: true, force: true });
console.log("app check ok");
watcher.kill();
process.exit(0);
