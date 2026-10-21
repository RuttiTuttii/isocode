// pure helpers of the git fix: install stream parsing, progress text, identity form checks, preflight reading
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  announcement, gitFixState, LineSplitter, parseGitLine, percent, progressText, stageStates, validateIdentity,
} from "../src/lib/gitfix.ts";
import type { PreflightReport } from "../src/lib/setup.ts";

test("progress lines and the final envelope are told apart, noise is skipped", () => {
  const p = parseGitLine('{"event":"progress","stage":"verify","done":10,"total":20}');
  assert.deepEqual(p, { kind: "progress", progress: { stage: "verify", done: 10, total: 20 } });
  // a progress line without a stage is a download (the minimal shape of the contract)
  assert.deepEqual(parseGitLine('{"event":"progress","done":1,"total":2}'), { kind: "progress", progress: { stage: "download", done: 1, total: 2 } });
  assert.equal(parseGitLine('{"event":"progress","done":"x","total":2}'), null);
  const r = parseGitLine('{"ok":true,"path":"C:\\\\h\\\\git.exe"}');
  assert.equal(r?.kind, "result");
  assert.equal(parseGitLine('{"ok":false,"error":"Контрольная сумма"}')?.kind, "result");
  for (const noise of ["", "   ", "installing…", "{broken", "[1]", "null", '{"hello":1}']) assert.equal(parseGitLine(noise), null, noise);
});

test("the line splitter survives chunks cut anywhere, even inside a cyrillic word", () => {
  const s = new LineSplitter();
  const out: string[] = [];
  const text = '{"event":"progress","done":1,"total":2}\r\n{"ok":false,"error":"Файл повреждён"}\n{"ok":true}';
  for (let i = 0; i < text.length; i += 7) out.push(...s.push(text.slice(i, i + 7)));
  out.push(...s.flush());
  assert.equal(out.length, 3);
  assert.deepEqual(out.map((l) => parseGitLine(l)?.kind), ["progress", "result", "result"]);
  assert.deepEqual(s.flush(), []);
});

test("percent is clamped and safe for an unknown total", () => {
  assert.equal(percent(5, 0), 0);
  assert.equal(percent(50, 100), 50);
  assert.equal(percent(150, 100), 100);
  assert.equal(percent(-1, 100), 0);
});

test("progress text speaks megabytes and percent, with calm words before the first byte", () => {
  assert.equal(progressText(null), "Подключаюсь к хранилищу…");
  assert.equal(progressText({ stage: "download", done: 12.3 * 1048576, total: 38 * 1048576 }), "12,3 из 38,0 МБ · 32%");
  assert.equal(progressText({ stage: "verify", done: 1, total: 1 }), "Проверяю контрольную сумму…");
});

test("stages go download, verify, unpack and all turn done at the end", () => {
  assert.deepEqual(stageStates(null, false).map((s) => s.state), ["pending", "pending", "pending"]);
  assert.deepEqual(stageStates("verify", false).map((s) => s.state), ["done", "current", "pending"]);
  assert.deepEqual(stageStates("unpack", true).map((s) => s.state), ["done", "done", "done"]);
});

test("screen reader announcements come per quarter, not per chunk", () => {
  const at = (done: number) => announcement({ stage: "download", done, total: 100 });
  assert.equal(at(10), at(20));
  assert.notEqual(at(20), at(30));
  assert.match(announcement({ stage: "unpack", done: 1, total: 2 }), /Распаковываю/);
});

test("identity form: empty name, malformed e-mail, trimmed values pass", () => {
  assert.notEqual(validateIdentity("  ", "a@b.co").name, undefined);
  assert.notEqual(validateIdentity("Ann", "a@b").email, undefined);
  assert.notEqual(validateIdentity("Ann", "a b@c.de").email, undefined);
  assert.notEqual(validateIdentity("Ann", "").email, undefined);
  assert.deepEqual(validateIdentity(" Анна Иванова ", " anna@example.com "), {});
  assert.notEqual(validateIdentity("A<b>", "a@b.co").name, undefined);
});

const rep = (checks: PreflightReport["checks"]): PreflightReport => ({ ok: true, blocking: [], failures: 0, warnings: 0, checks });
const row = (id: string, status: "ok" | "warn" | "fail", data?: Record<string, unknown>) => ({ id, title: id, status, detail: "", hint: "", blocking: status === "fail", ms: 1, data });

test("preflight reading: missing and installable, found with a nameless identity", () => {
  const miss = gitFixState(rep([row("git", "fail", { installable: true })]));
  assert.deepEqual([miss.missing, miss.installable, miss.found], [true, true, false]);
  const noInstall = gitFixState(rep([row("git", "fail", { installable: false })]));
  assert.deepEqual([noInstall.missing, noInstall.installable], [true, false]);
  const noData = gitFixState(rep([row("git", "fail")]));
  assert.equal(noData.installable, false);
  const ident = gitFixState(rep([row("git", "ok", { version: "git version 2.45" }), row("git_identity", "warn", { name: "Ann", email: "" })]));
  assert.deepEqual([ident.found, ident.identityMissing, ident.name, ident.email], [true, true, "Ann", ""]);
  assert.equal(gitFixState(null).found, false);
});
