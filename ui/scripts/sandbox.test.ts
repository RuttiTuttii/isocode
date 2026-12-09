// resource caps of the sandbox: `npm run test:events` (node strips the types)
import assert from "node:assert/strict";
import { test } from "node:test";
import { LIMIT_DEFAULTS, isDefault, limitError, limitsArgs, parseLimit } from "../src/lib/sandboxLimits.ts";

test("typed values are checked against the core's ranges", () => {
  assert.equal(limitError("cpus", "1,5"), null);
  assert.equal(parseLimit("1,5"), 1.5);
  assert.equal(limitError("cpus", "0"), "От 0.1 до 64");
  assert.equal(limitError("memory_mb", "512.5"), "Нужно целое число");
  assert.equal(limitError("memory_mb", "64"), "От 128 до 262144");
  assert.equal(limitError("pids", ""), "Нужно число");
  assert.equal(limitError("pids", "abc"), "Нужно число");
  assert.equal(limitError("pids", 64), null);
  assert.equal(parseLimit(2), 2);
});

test("a change becomes the flags of harness sandbox limits", () => {
  assert.deepEqual(limitsArgs({ cpus: 1.5, wasi_pip: false }), ["--cpus", "1.5", "--pip", "off"]);
  assert.deepEqual(limitsArgs({ memory_mb: 768, pids: 64 }), ["--memory-mb", "768", "--pids", "64"]);
  assert.deepEqual(limitsArgs({}), []);
});

test("defaults are recognised", () => {
  assert.ok(isDefault({ ...LIMIT_DEFAULTS }));
  assert.ok(!isDefault({ ...LIMIT_DEFAULTS, pids: 64 }));
});
