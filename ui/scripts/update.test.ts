// pure logic of the auto-update: banner state, «later» reminders, progress text, portable mode (npm run test:events runs this too)
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  applyDownload, bannerVisible, createReminders, createUpdater, errorText, formatBytes, initialState, previewMode, progressPercent, progressText,
  shortNotes, type DownloadEvent, type FoundUpdate, type UpdaterPort, type UpdaterState,
} from "../src/lib/update.ts";

type Fake = { port: UpdaterPort; calls: string[]; offer: { value: FoundUpdate | null | Error }; portable: { value: boolean | Error }; installFails: { value: Error | null } };

function fake(): Fake {
  const calls: string[] = [];
  const offer: Fake["offer"] = { value: null };
  const portable: Fake["portable"] = { value: false };
  const installFails: Fake["installFails"] = { value: null };
  const found = (version: string): FoundUpdate => ({
    version, notes: "- что-то новое",
    install: async (on: (e: DownloadEvent) => void) => {
      calls.push("install");
      on({ event: "Started", data: { contentLength: 1000 } });
      on({ event: "Progress", data: { chunkLength: 400 } });
      if (installFails.value) throw installFails.value;
      on({ event: "Progress", data: { chunkLength: 600 } });
      on({ event: "Finished" });
    },
  });
  const port: UpdaterPort = {
    isPortable: async () => { calls.push("portable?"); if (portable.value instanceof Error) throw portable.value; return portable.value; },
    currentVersion: async () => "0.1.0",
    check: async () => {
      calls.push("check");
      const v = offer.value;
      if (v instanceof Error) throw v;
      return v && "version" in v ? found(v.version) : null;
    },
    relaunch: async () => { calls.push("relaunch"); },
  };
  return { port, calls, offer, portable, installFails };
}
const offered = (version: string): FoundUpdate => ({ version, notes: "", install: async () => {} });

test("sizes and progress read in russian, unknown totals stay honest", () => {
  assert.equal(formatBytes(0), "0 Б");
  assert.equal(formatBytes(900), "900 Б");
  assert.equal(formatBytes(1536), "1,5 КБ");
  assert.equal(formatBytes(12_400_000), "11,8 МБ");
  assert.equal(formatBytes(2 * 1024 ** 2), "2 МБ");
  assert.equal(progressPercent(50, 200), 25);
  assert.equal(progressPercent(300, 200), 100);
  assert.equal(progressPercent(10, null), null);
  assert.equal(progressPercent(10, 0), null);
  assert.equal(progressText(1024 * 1024, 4 * 1024 * 1024), "1 МБ из 4 МБ · 25%");
  assert.equal(progressText(2048, null), "Загружено 2 КБ");
});

test("download events fold into counters and end in installing", () => {
  let s: UpdaterState = initialState();
  for (const e of [{ event: "Started", data: { contentLength: 100 } }, { event: "Progress", data: { chunkLength: 30 } }, { event: "Progress", data: { chunkLength: 20 } }] as DownloadEvent[]) s = applyDownload(s, e);
  assert.deepEqual([s.phase, s.downloaded, s.total], ["downloading", 50, 100]);
  s = applyDownload(s, { event: "Finished" });
  assert.deepEqual([s.phase, s.downloaded], ["installing", 100]);
  assert.equal(applyDownload(initialState(), { event: "Started", data: {} }).total, null);
});

test("release notes are flattened and cut at a word", () => {
  assert.equal(shortNotes("## Что нового\n- первое\n- **второе**\n"), "Что нового · первое · второе");
  assert.equal(shortNotes(""), "");
  assert.equal(shortNotes(undefined), "");
  const cut = shortNotes("слово ".repeat(80), 50);
  assert.ok(cut.endsWith("…") && cut.length <= 51, cut);
});

test("errors are explained without raw text, signature problems named separately", () => {
  assert.match(errorText(new Error("signature verification failed")), /подпись/);
  assert.match(errorText(new Error("error sending request: dns")), /загрузить/);
  assert.doesNotMatch(errorText(new Error("dns lookup failed")), /dns/);
  assert.match(errorText(undefined), /загрузить/);
});

test("«later» is remembered per version and only in memory", () => {
  const r = createReminders();
  r.postpone("0.2.0");
  assert.equal(r.isPostponed("0.2.0"), true);
  assert.equal(r.isPostponed("0.3.0"), false);
  assert.equal(createReminders().isPostponed("0.2.0"), false);
});

test("the banner shows for an offer, hides when postponed or portable, stays while downloading", () => {
  const base: UpdaterState = { ...initialState(), portable: false, update: { version: "0.2.0", notes: "" }, phase: "available" };
  assert.equal(bannerVisible(base), true);
  assert.equal(bannerVisible({ ...base, later: true }), false);
  assert.equal(bannerVisible({ ...base, later: true, phase: "downloading" }), true);
  assert.equal(bannerVisible({ ...base, phase: "error" }), true);
  assert.equal(bannerVisible({ ...base, portable: true }), false);
  assert.equal(bannerVisible({ ...base, portable: null }), false);
  assert.equal(bannerVisible({ ...base, update: null }), false);
});

test("browser preview mode comes from the address and ignores nonsense", () => {
  assert.equal(previewMode("#/?update=progress"), "progress");
  assert.equal(previewMode("#/?preflight=ok&update=none"), "none");
  assert.equal(previewMode("#/?update=bogus"), null);
  assert.equal(previewMode("#/"), null);
});

test("a portable copy is never checked, never offered, never installed", async () => {
  const f = fake();
  f.portable.value = true;
  f.offer.value = offered("9.9.9");
  const u = createUpdater(f.port, () => {});
  await u.init();
  await u.checkNow(true);
  await u.install();
  assert.equal(u.state.portable, true);
  assert.deepEqual(f.calls, ["portable?"]);
});

test("if the portable answer fails the updater stays off", async () => {
  const f = fake();
  f.portable.value = new Error("no such command");
  const u = createUpdater(f.port, () => {});
  await u.init();
  assert.equal(u.state.portable, true);
});

test("a background check is quiet when nothing is new or the network is down", async () => {
  const f = fake();
  const u = createUpdater(f.port, () => {});
  await u.init();
  assert.equal(u.state.version, "0.1.0");
  await u.checkNow();
  assert.deepEqual([u.state.phase, u.state.verdict], ["idle", ""]);
  f.offer.value = new Error("offline");
  await u.checkNow();
  assert.deepEqual([u.state.phase, u.state.verdict, u.state.error], ["idle", "", ""]);
});

test("«later» hides the version until a manual check, and a newer version comes back by itself", async () => {
  const f = fake();
  const u = createUpdater(f.port, () => {});
  await u.init();
  f.offer.value = offered("0.2.0");
  await u.checkNow();
  assert.deepEqual([u.state.phase, bannerVisible(u.state)], ["available", true]);
  u.later();
  assert.equal(bannerVisible(u.state), false);
  await u.checkNow(); // the six-hour tick
  assert.equal(bannerVisible(u.state), false);
  f.offer.value = offered("0.3.0");
  await u.checkNow();
  assert.deepEqual([u.state.update?.version, bannerVisible(u.state)], ["0.3.0", true]);
  u.later();
  await u.checkNow(true); // the button wins over the reminder
  assert.deepEqual([u.state.verdict, bannerVisible(u.state)], ["available", true]);
});

test("the button speaks: last version, available version, failure", async () => {
  const f = fake();
  const u = createUpdater(f.port, () => {});
  await u.init();
  await u.checkNow(true);
  assert.equal(u.state.verdict, "current");
  f.offer.value = new Error("offline");
  await u.checkNow(true);
  assert.deepEqual([u.state.verdict, u.state.phase], ["failed", "idle"]);
  f.offer.value = offered("0.2.0");
  await u.checkNow(true);
  assert.deepEqual([u.state.verdict, u.state.phase], ["available", "available"]);
});

test("install walks downloading to relaunch; a failure keeps the app and retry works", async () => {
  const f = fake();
  const seen: string[] = [];
  const u = createUpdater(f.port, (s) => seen.push(s.phase));
  await u.init();
  f.offer.value = offered("0.2.0");
  await u.checkNow();
  f.installFails.value = new Error("signature verification failed");
  await u.install();
  assert.equal(u.state.phase, "error");
  assert.match(u.state.error, /подпись/);
  assert.equal(bannerVisible(u.state), true);
  assert.equal(f.calls.includes("relaunch"), false);
  await u.checkNow(); // background ticks do not wipe the error
  assert.equal(u.state.phase, "error");
  f.installFails.value = null;
  await u.install(); // retry
  assert.ok(seen.includes("downloading") && seen.includes("installing"));
  assert.equal(f.calls.at(-1), "relaunch");
  assert.equal(u.state.error, "");
});
