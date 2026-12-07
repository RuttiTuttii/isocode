// pure logic of the settings screen: route, defaults, saving, the contents badges, the diagnostics report (npm run test:events runs this too)
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DEFAULTS, KEYS, SECTIONS, buildReport, currentSection, gitWhere, isDefault, motionAttr, motionSay, navBadges, osLine, parseSettingsHash,
  readMotion, readTheme, redact, saveMotion, saveTheme, sectionHash, smoothScroll, stubReport, stubSection, stubState, stubTheme, themeSay, writeSetting,
  type Store,
} from "../src/lib/settings.ts";
import { AUTO_CHECK_KEY, autoCheckEnabled, createUpdater, type FoundUpdate, type UpdaterPort } from "../src/lib/update.ts";

const memory = (seed: Record<string, string> = {}): Store & { data: Map<string, string> } => {
  const data = new Map(Object.entries(seed));
  return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => void data.set(k, v), removeItem: (k) => void data.delete(k) };
};

test("a new installation follows the system for both theme and motion", () => {
  assert.equal(DEFAULTS.theme, "system");
  assert.equal(DEFAULTS.motion, "system");
  assert.equal(readTheme(memory()), "system");
  assert.equal(readMotion(memory()), "system");
  assert.equal(readTheme(null), "system");
});

test("a chosen theme stays, junk falls back to the default", () => {
  assert.equal(readTheme(memory({ [KEYS.theme]: "dark" })), "dark");
  assert.equal(readTheme(memory({ [KEYS.theme]: "light" })), "light");
  assert.equal(readTheme(memory({ [KEYS.theme]: "purple" })), "system");
});

test("motion: the four levels, and the old key (off was a choice, full was the default)", () => {
  for (const v of ["full", "reduced", "off", "system"] as const) assert.equal(readMotion(memory({ [KEYS.motion]: v })), v);
  assert.equal(readMotion(memory({ [KEYS.legacyMotion]: "off" })), "off");
  assert.equal(readMotion(memory({ [KEYS.legacyMotion]: "full" })), "system");
  // the new key wins over the old one
  assert.equal(readMotion(memory({ [KEYS.legacyMotion]: "off", [KEYS.motion]: "full" })), "full");
});

test("a store that throws never throws out of the readers", () => {
  const broken: Store = { getItem: () => { throw new Error("blocked"); }, setItem: () => { throw new Error("blocked"); }, removeItem: () => {} };
  assert.equal(readTheme(broken), "system");
  assert.equal(readMotion(broken), "system");
  assert.equal(autoCheckEnabled(broken), true);
});

test("saving writes and reads back; a refusal is a result with the text, not an exception", () => {
  const m = memory();
  assert.deepEqual(saveTheme(m, "dark"), { ok: true });
  assert.equal(m.data.get(KEYS.theme), "dark");
  assert.deepEqual(saveMotion(m, "reduced"), { ok: true });
  assert.equal(m.data.get(KEYS.motion), "reduced");

  const full: Store = { getItem: () => null, setItem: () => { const e = new Error("The quota has been exceeded."); e.name = "QuotaExceededError"; throw e; }, removeItem: () => {} };
  const r = saveTheme(full, "dark");
  assert.equal(r.ok, false);
  assert.match(r.ok ? "" : r.error, /QuotaExceededError: The quota has been exceeded/);

  // a store that swallows the write is also a failed save
  const mute: Store = { getItem: () => null, setItem: () => {}, removeItem: () => {} };
  assert.equal(writeSetting(mute, "k", "v").ok, false);
  assert.equal(writeSetting(null, "k", "v").ok, false);
});

test("default against changed", () => {
  assert.equal(isDefault("theme", "system"), true);
  assert.equal(isDefault("theme", "dark"), false);
  assert.equal(isDefault("motion", "system"), true);
  assert.equal(isDefault("motion", "reduced"), false);
});

test("data-motion: «как в системе» removes the attribute, the rest write it", () => {
  assert.equal(motionAttr("system"), null);
  assert.equal(motionAttr("full"), "full");
  assert.equal(motionAttr("reduced"), "reduced");
  assert.equal(motionAttr("off"), "off");
});

test("words under the controls say what the system says", () => {
  assert.equal(themeSay("system", false), "Сейчас в системе светлая.");
  assert.equal(themeSay("system", true), "Сейчас в системе тёмная.");
  assert.equal(themeSay("dark", false), "Не зависит от системы.");
  assert.match(motionSay("system", false), /не включено.*поэтому полные/);
  assert.match(motionSay("system", true), /включено.*поэтому выключены/);
  assert.match(motionSay("reduced", true), /Без сдвигов/);
  assert.match(motionSay("off", false), /мгновенно/);
});

test("smooth scrolling follows the motion level and the system", () => {
  assert.equal(smoothScroll("full", true), true);
  assert.equal(smoothScroll("reduced", false), false);
  assert.equal(smoothScroll("off", false), false);
  assert.equal(smoothScroll("system", false), true);
  assert.equal(smoothScroll("system", true), false);
});

test("the address: sections, preview states and the aliases of the mockup", () => {
  assert.deepEqual(parseSettingsHash("#/settings"), { open: true, section: null, state: null });
  assert.deepEqual(parseSettingsHash("#/settings/"), { open: true, section: null, state: null });
  assert.deepEqual(parseSettingsHash("#/settings/git"), { open: true, section: "git", state: null });
  assert.deepEqual(parseSettingsHash("#/settings/nonsense"), { open: true, section: null, state: null });
  assert.deepEqual(parseSettingsHash("#/settings?state=git-missing"), { open: true, section: "git", state: "git-missing" });
  assert.deepEqual(parseSettingsHash("#/settings/about?state=changed"), { open: true, section: "about", state: "changed" });
  assert.deepEqual(parseSettingsHash("#/settings?state=save-error"), { open: true, section: "appearance", state: "error" });
  assert.deepEqual(parseSettingsHash("#/settings?state=updates-found"), { open: true, section: "updates", state: "update" });
  assert.deepEqual(parseSettingsHash("#/settings?state=bogus"), { open: true, section: null, state: null });
  for (const other of ["#/", "#/setup", "#/login", "#/settingsx", ""]) assert.equal(parseSettingsHash(other).open, false);
  assert.equal(sectionHash("projects"), "#/settings/projects");
  assert.equal(stubState("appearance-changed"), "changed");
  assert.equal(stubSection("git-dl"), "git");
  assert.equal(stubSection("model-key"), "model");
  assert.equal(stubSection("about-copied"), "about");
});

test("the theme of the changed previews comes from the address", () => {
  assert.equal(stubTheme("#/settings?state=changed"), "dark");
  assert.equal(stubTheme("#/settings?state=changed&theme=light"), "light");
  assert.equal(stubTheme("#/settings"), "dark");
});

test("the seven sections in the order of the design", () => {
  assert.deepEqual(SECTIONS.map((s) => s.title), ["Внешний вид", "Модель", "Git", "Проекты", "Обновления", "Песочница", "Память", "Скиллы", "MCP", "Плагины", "Контекст", "Чаты", "О программе"]);
});

test("contents badges: git, a failed save, a new version", () => {
  assert.deepEqual(navBadges({ gitMissing: false, saveErrorIn: null, updateVersion: null }), {});
  const b = navBadges({ gitMissing: true, saveErrorIn: "appearance", updateVersion: "0.9.4" });
  assert.equal(b.git?.kind, "warn");
  assert.equal(b.appearance?.label, "ошибка сохранения");
  assert.deepEqual(b.updates, { kind: "version", label: "0.9.4" });
});

test("the current section is the last one whose top passed the line", () => {
  const tops = [{ id: "appearance" as const, top: -400 }, { id: "model" as const, top: -50 }, { id: "git" as const, top: 300 }];
  assert.equal(currentSection(tops, 96), "model");
  assert.equal(currentSection([{ id: "appearance", top: 200 }], 96), "appearance");
  assert.equal(currentSection([], 96), "appearance");
});

test("git row from the preflight report", () => {
  assert.equal(gitWhere(null).found, false);
  const sys = gitWhere(stubReport("git-system"));
  assert.deepEqual([sys.found, sys.source], [true, "system"]);
  assert.match(sys.version, /^git version 2\.45/);
  assert.equal(gitWhere(stubReport("git-portable")).source, "portable");
  assert.equal(gitWhere(stubReport("git-missing")).found, false);
});

test("the report keeps keys, tokens, e-mails and user folders out", () => {
  assert.equal(redact("ключ sk-ant-api03-AbCdEf123456 тут"), "ключ [ключ скрыт] тут");
  assert.equal(redact("Authorization: Bearer abc.def.ghi"), "Authorization=[скрыто]");
  assert.equal(redact("заголовок Bearer abc.def.ghi"), "заголовок Bearer [скрыто]");
  assert.match(redact("api_key=hunter2hunter2"), /api_key=\[скрыто\]/);
  assert.equal(redact("пишите anna@example.com"), "пишите [e-mail скрыт]");
  assert.equal(redact("C:\\Users\\anna\\AppData\\Local\\git.exe"), "C:\\Users\\~\\AppData\\Local\\git.exe");
  assert.equal(redact("/Users/anna/code/x"), "/Users/~/code/x");
  assert.equal(redact("/home/anna/code"), "/home/~/code");
  assert.match(redact("0123456789abcdef0123456789abcdef0123"), /\[скрыто\]/);
  assert.equal(redact("свободно 48 ГБ"), "свободно 48 ГБ");
});

test("the report is about the machine: no project folder, no write check, no git name, nothing secret", () => {
  const r = stubReport("git-system");
  r.checks.push(
    { id: "project", title: "Папка проекта", status: "ok", detail: "C:\\Users\\anna\\secret-project", hint: "", blocking: false, ms: 1 },
    { id: "writable", title: "Запись", status: "ok", detail: "C:\\Users\\anna\\secret-project", hint: "", blocking: false, ms: 1 },
    { id: "git_identity", title: "Имя", status: "warn", detail: "anna@example.com", hint: "", blocking: false, ms: 1 },
    { id: "cloud", title: "Сервис", status: "ok", detail: "доступен, token=sk-live-ABCDEFGH123456", hint: "", blocking: false, ms: 1 },
  );
  const text = buildReport({ version: "0.9.3", shell: "tauri", os: "Windows 11 x64", preflight: r, model: "guest", quotaPct: 74, lastError: "ошибка с ключом sk-ant-zzzzzzzzzzzz" });
  assert.match(text, /^isocode 0\.9\.3\nshell tauri\nos Windows 11 x64\npreflight /);
  assert.match(text, /model guest, quota 74%/);
  assert.match(text, /git: git version 2\.45/);
  for (const bad of ["secret-project", "anna", "sk-live", "sk-ant", "git_identity", "writable", "project:"]) assert.equal(text.includes(bad), false, bad);
});

test("a report without a preflight says so, the last error defaults to a dash", () => {
  const text = buildReport({ version: "", shell: "browser", os: "macOS arm64", preflight: null });
  assert.match(text, /^isocode —/);
  assert.match(text, /preflight не выполнялся/);
  assert.match(text, /last error -$/);
});

test("the system line is short and names the system", () => {
  assert.equal(osLine("Mozilla/5.0 (Windows NT 10.0; Win64; x64)"), "Windows 10/11 x64");
  assert.match(osLine("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)", "macOS"), /^macOS/);
  assert.match(osLine("Mozilla/5.0 (X11; Linux x86_64)"), /^Linux x64/);
  assert.equal(osLine(""), "неизвестно");
});

test("the auto-check flag: on by default, «0» switches it off", () => {
  assert.equal(autoCheckEnabled(memory()), true);
  assert.equal(autoCheckEnabled(null), true);
  assert.equal(autoCheckEnabled(memory({ [AUTO_CHECK_KEY]: "1" })), true);
  assert.equal(autoCheckEnabled(memory({ [AUTO_CHECK_KEY]: "0" })), false);
});

test("with auto-check off the updater makes no background check, the button still works", async () => {
  let checks = 0;
  const offer: FoundUpdate = { version: "9.9.9", notes: "", install: async () => {} };
  const port: UpdaterPort = {
    isPortable: async () => false,
    currentVersion: async () => "0.1.0",
    check: async () => { checks += 1; return offer; },
    relaunch: async () => {},
  };
  let on = false;
  const u = createUpdater(port, () => {}, () => on);
  u.start(5);
  await new Promise((r) => setTimeout(r, 60));
  u.stop();
  assert.equal(checks, 0);

  const u2 = createUpdater(port, () => {}, () => on);
  await u2.init();
  await u2.checkNow(true);
  assert.equal(checks, 1);

  on = true;
  const u3 = createUpdater(port, () => {}, () => on);
  u3.start(5);
  await new Promise((r) => setTimeout(r, 60));
  u3.stop();
  assert.equal(checks, 2);
});
