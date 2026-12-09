// limits, base64 and the send command of chat attachments, and the browser mock that answers them: `npm run test:events`
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  MAX_FILES, MAX_FILE_BYTES, MAX_TOTAL_BYTES, attachKind, bytesToBase64, checkAdd, pastedName, readAttached, sendCommand, sizeText,
  toSent, toWire, wireProblem, type Attached,
} from "../src/lib/attachments.ts";
import type { StreamEvent } from "../src/lib/events.ts";
import { setPace, startChatMock } from "../src/mocks/chat-stub.ts";

setPace(0);

const file = (name: string, size: number, kind: Attached["kind"] = "file"): Attached => ({ id: name, name, mime: "x/y", size, kind, data: "QQ==" });

test("kind comes from the mime first, then from the extension", () => {
  assert.equal(attachKind("image/png", "a.bin"), "image");
  assert.equal(attachKind("image/svg+xml", "a.svg"), "file");
  assert.equal(attachKind("", "main.py"), "text");
  assert.equal(attachKind("text/plain", "x"), "text");
  assert.equal(attachKind("application/zip", "a.zip"), "file");
});

test("one file over 10 MB is refused with its size, the others still pass", () => {
  const out = checkAdd([], [{ name: "big.bin", size: MAX_FILE_BYTES + 1 }, { name: "ok.txt", size: 5 }]);
  assert.deepEqual(out.accepted, [1]);
  assert.match(out.errors[0]!, /big\.bin.*10,0 МБ/);
});

test("at most 10 files, counting those already attached", () => {
  const current = Array.from({ length: MAX_FILES - 1 }, (_, i) => ({ name: `f${i}`, size: 1 }));
  const out = checkAdd(current, [{ name: "a", size: 1 }, { name: "b", size: 1 }]);
  assert.deepEqual(out.accepted, [0]);
  assert.match(out.errors[0]!, /не больше 10 файлов/);
});

test("25 MB together: the file that does not fit is refused, smaller ones after it still fit", () => {
  const mb = 1024 * 1024;
  const out = checkAdd([{ name: "a", size: 9 * mb }, { name: "b", size: 9 * mb }], [{ name: "c", size: 8 * mb }, { name: "d", size: 6 * mb }, { name: "e", size: 100 }]);
  assert.deepEqual(out.accepted, [1, 2]);
  assert.equal(out.errors.length, 1);
  assert.ok(MAX_TOTAL_BYTES === 25 * mb);
});

test("base64 of a big array matches the buffer one and does not blow the stack", () => {
  const bytes = new Uint8Array(3_000_000).map((_, i) => i % 251);
  assert.equal(bytesToBase64(bytes), Buffer.from(bytes).toString("base64"));
  assert.equal(bytesToBase64(new Uint8Array()), "");
});

test("readAttached reads a File into base64 and previews only pictures", async () => {
  const text = await readAttached(new File(["привет"], "a.txt", { type: "text/plain" }), "f1", () => "blob:x");
  assert.equal(text.kind, "text");
  assert.equal(Buffer.from(text.data, "base64").toString("utf8"), "привет");
  assert.equal(text.preview, undefined);
  const pic = await readAttached(new File([new Uint8Array([137, 80, 78, 71])], "p.png", { type: "image/png" }), "f2", () => "blob:y");
  assert.deepEqual([pic.kind, pic.preview, pic.size], ["image", "blob:y", 4]);
});

test("the send command keeps the old form without files and carries name, mime and data with them", () => {
  assert.deepEqual(sendCommand("hi"), { cmd: "send", text: "hi" });
  const f = { ...file("a.png", 4, "image"), mime: "image/png", preview: "blob:z" };
  assert.deepEqual(sendCommand("look", [f]), { cmd: "send", text: "look", attachments: [{ name: "a.png", mime: "image/png", data: "QQ==" }] });
  assert.deepEqual(toWire([f])[0], { name: "a.png", mime: "image/png", data: "QQ==" });
  assert.deepEqual(toSent([f])[0], { name: "a.png", size: 4, kind: "image", preview: "blob:z" });
});

test("pasted pictures get a time-based name with the right extension", () => {
  assert.equal(pastedName("image/jpeg", new Date(2026, 11, 9, 7, 5, 3)), "снимок-20261209-070503.jpg");
  assert.equal(pastedName("image/png", new Date(2026, 0, 1, 0, 0, 0)), "снимок-20260101-000000.png");
});

test("sizes read in russian units", () => {
  assert.equal(sizeText(900), "900 Б");
  assert.equal(sizeText(2048), "2 КБ");
  assert.equal(sizeText(1.5 * 1024 * 1024), "1,5 МБ");
});

test("wire limits for the mock mirror the core", () => {
  assert.equal(wireProblem([{ data: "QQ==" }]), "");
  assert.match(wireProblem(Array.from({ length: 11 }, () => ({ data: "QQ==" }))), /слишком много/);
  const big = "A".repeat(Math.ceil((MAX_FILE_BYTES * 4) / 3) + 8);
  assert.match(wireProblem([{ data: big }]), /лимит на файл/);
  assert.match(wireProblem([{ data: "A".repeat(13_000_000) }, { data: "A".repeat(13_000_000) }, { data: "A".repeat(13_000_000) }]), /вместе/);
});

function mock() {
  const events: StreamEvent[] = [];
  const core = startChatMock({ root: ".", mode: "strict", onEvent: (e) => events.push(e), onFailure: () => undefined });
  const settled = async () => {
    for (let i = 0; i < 40 && events.at(-1)?.type !== "context"; i++) await new Promise((r) => setTimeout(r, 5));
  };
  return { events, core, settled };
}

test("the mock says it saw the files and reports them in turn_started", async () => {
  const { events, core, settled } = mock();
  await settled();
  events.length = 0;
  core.send("посмотри", [{ ...file("a.png", 4, "image"), mime: "image/png" }, file("notes.txt", 2, "text")]);
  await settled();
  const started = events.find((e) => e.type === "turn_started")!;
  assert.equal((started["attachments"] as unknown[]).length, 2);
  const answer = events.find((e) => e.type === "text_delta")!;
  assert.match(String(answer["text"]), /файлов: 2 \(картинок: 1\)/);
  await core.close();
});

test("the mock refuses a message over the limits and closes the turn with the reason", async () => {
  const { events, core, settled } = mock();
  await settled();
  events.length = 0;
  const many = Array.from({ length: 11 }, (_, i) => file(`f${i}`, 1));
  core.send("много", many);
  for (let i = 0; i < 40 && !events.some((e) => e.type === "turn_finished"); i++) await new Promise((r) => setTimeout(r, 5));
  const done = events.find((e) => e.type === "turn_finished")!;
  assert.equal(done["status"], "error");
  assert.match(String(done["error"]), /message not sent.*слишком много/);
  assert.ok(!events.some((e) => e.type === "text_delta"));
  await core.close();
});

test("the keyword demo explains how to attach", async () => {
  const { events, core, settled } = mock();
  await settled();
  events.length = 0;
  core.send("как прикрепить вложение?");
  await settled();
  assert.match(String(events.find((e) => e.type === "text_delta")!["text"]), /скрепкой/);
  await core.close();
});
