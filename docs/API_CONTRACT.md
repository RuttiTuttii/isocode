# CLI ↔ UI contract (Tauri sidecar model)

> Single source of truth for how the desktop UI talks to the Python core.
> Both agents code against this file. Changing it requires bumping `contract_version`.

- `contract_version`: 1
- Invocation: Tauri spawns `harness <cmd> --json` as a sidecar, reads stdout.
- `stdout`: exactly one JSON object, no logs, no prints. All human text goes to `stderr`.
- Exit codes: `0` ok, `1` runtime failure (JSON still emitted when possible), `2` usage error.
- Envelope for failures: `{"ok": false, "error": "human readable"}`.

## init

`harness init --root R --json [--force]`

- ok: `{"ok": true, "config": "<path>", "db": "<path>", "tables": 9}`

## doctor

`harness doctor --root R --json`

- ok: `{"ok": true, "config": "<path>", "db": "<path>",
  "providers": [{"name": "local-ollama", "alive": false}], "runtime": "docker|null"}`
- `ok` mirrors process exit: any down provider or no isolation at all flips `ok` to false,
  details stay in the payload.
- Additive: `"sandbox": {"active": "docker|podman|wasi|null", "docker": "docker|null", "wasi": true}`.
  `runtime` stays the container runtime only; `wasi` is the built-in WebAssembly sandbox (python only),
  `active` is what `backend: auto` would use.

## sandbox status

`harness sandbox status --root R --json [--backend B]`

- ok: `{"ok": true, "active": "wasi", "configured": "auto", "docker": null, "wasi": true,
  "wasi_assets": "<path>", "wasi_commands": ["python", "pytest", ...], "note": "..."}`; exit 1 when nothing is available.

## clarify

`harness clarify --root R --title T --json [--offline] [--answers "a;b"] [--yes] [--max-steps N]`

- ok: `{"ok": true, "task_id": "abc12345", "branch": "task/abc12345-slug",
  "spec_path": "<path>", "tree_path": "<path>", "nodes": 3, "steps": 3}`
- Interactive use without `--answers` is a TTY-only path, the UI always passes `--answers`
  (one shot) or drives `--max-steps 1` loops per question in contract v2.

## gitbus checkout / commit / remove

- checkout: `{"ok": true, "branch": "...", "worktree": "<path>"}`
- commit: `{"ok": true, "sha": "abc123..."}`, clean tree: `{"ok": true, "sha": null, "clean": true}`
- remove: `{"ok": true}`

## sandbox exec

`harness sandbox exec --root R --task T --backend B --json -- <cmd...>`

- ok: `{"ok": true, "exit_code": 0, "stdout": "...", "stderr": "...", "duration_ms": 12}`
- Command failure is data, not a crash: `ok` stays true, `exit_code` carries it.
  Transport failures use the failure envelope with exit code 1.

## worker run

`harness worker run --root R --task T --json [--offline] [--backend B]`

- ok: `{"ok": true, "commits": [{"node": "t1", "sha": "abc..."}]}`
- Node failure: failure envelope `{"ok": false, "error": "[t2] gave up ...", "node": "t2"}`.
- Resume: reruns skip DONE nodes, entries carry additive `"skipped": true` with the old sha.

## worker fix

`harness worker fix --root R --task T --json [--max-rounds 2]`

- Needs a CHANGES_REQUESTED verdict, feeds notes back into the sandbox,
  re-verifies, re-reviews until APPROVED or the round cap.
- ok: `{"ok": true, "rounds": 1, "verdict": "APPROVED", "shas": ["abc..."]}`
- Still red: exit 1 with the last verdict in the payload.

## stream

`harness stream --root R --task T --json [--follow] [--new] [--timeout S]`

- The one command that breaks "exactly one JSON object": stdout is NDJSON, one event per line, flushed per line.
  Event shape and the full table live in `UI_EVENTS.md` (section 2). Every event carries `"v": 1`.
- Usage error (unknown task): a single failure envelope line, exit 2.
- Unknown event types and fields must be ignored by readers.

## pr create / show / merge

- create: `{"ok": true, "manifest": "<path>", "files": 3, "commits": 3}`
- show: full `PrManifest` object
  `{"ok": true, "task_id": "...", "source_branch": "...", "target_branch": "main",
    "files": [...], "commits": [...], "diff_stat": "...",
    "verdict": "PENDING|APPROVED|CHANGES_REQUESTED", "critique": [...]}`
- merge: `{"ok": true, "sha": "abc...", "target": "main"}`
- merge blocked: `{"ok": false, "error": "verdict is PENDING..."}`.

## review run

`harness review run --root R --task T --json [--offline]`

- ok: `{"ok": true, "verdict": "APPROVED|CHANGES_REQUESTED",
  "critique": [...], "files": 3, "diff_stat": "..."}`

## report

`harness report --root R --task T --json [--out PATH]`

- ok: `{"ok": true, "path": "<REPORT.md path>"}`

## Rules for both sides

1. Never print to stdout except the JSON object. `print()` for humans goes to `stderr`.
2. New fields are additive. Renames bump `contract_version`.
3. UI mocks payloads from this file until the backend lands `--json`; mocks live in
   `ui/src/mocks/` and must match these schemas exactly.
