# CLI ↔ UI contract (Tauri sidecar model)

> single source of truth for how the desktop UI talks to the Python core.
> both agents code against this file. changing it requires bumping `contract_version`.

- **`contract_version`:** 1
- **invocation:** Tauri spawns `harness <cmd> --json` as a sidecar, reads stdout.
- **`stdout`:** exactly one JSON object, no logs, no prints. all human text goes to `stderr`.
- **exit codes:** `0` ok, `1` runtime failure (JSON still emitted when possible), `2` usage error.
- **envelope for failures:** `{"ok": false, "error": "human readable"}`.

---

## init

`harness init --root R --json [--force]`

- **ok:** `{"ok": true, "config": "<path>", "db": "<path>", "tables": 13}`

---

## project

The projects the app shows in its switcher. The registry is `<harness home>/projects.json` (`HARNESS_HOME`, default
`~/.harness`), written atomically; a broken file is set aside as `projects.json.broken`. Nothing here deletes a folder.
New projects go to `~/IsoCode/<folder name>` (`HARNESS_PROJECTS_DIR` overrides). The folder name is the project name
lower-cased, whitespace to `-`, OS-forbidden characters removed, at most 64 characters. `.harness/` and `config.yaml`
are ignored through `.git/info/exclude`, so a new project starts with a clean working copy.

- `harness project list --json` -> `{"ok": true, "projects": [{"id", "name", "path", "available", "branch", "created_at", "last_opened_at"}], "last_id", "projects_dir", "home", "user_root", "git_found"}`, most recently opened first; `user_root` (the core's own folder, `~/.harness`) is where the first-run model choice (`provider add` / `guest login --root <user_root>`) is stored: `create` seeds the new project's `config.yaml` and secrets from it; `warning` when the registry had to be reset.
- `harness project suggest --name N --json` -> `{"ok": true, "name", "folder", "truncated", "path", "projects_dir", "home"}`.
- `harness project probe --path P --json` -> `{"ok": true, "path", "state", "exists", "empty", "file_count", "writable", "is_repo", "branch", "commit_count", "clean", "git_found", "registered", "error"?, "code"?}`; `state` is one of `new` (will be created), `empty`, `not_empty`, `repo`, `no_permission`, `unavailable`.
- `harness project create --name N [--path P] [--no-git] --json`: creates the folder if missing, `git init` with `main` and an empty first commit, `config.yaml` and the database, then registers it. Under `--json` stdout carries ndjson lines `{"event": "step", "step": "mkdir|git_init|first_commit|open", "ok": true}` and then the envelope `{"ok": true, "project": {...}}`. A repository without commits (left by a failed attempt) is resumed.
- `harness project open (--id ID | --path P) [--name N] --json`: opens a registered project, or adopts a folder: a repository as it is, any other folder gets one and a first commit with the files already there (files are not changed). Same step lines, `project.was_repo` says which.
- `harness project forget --id ID --json` -> `{"ok": true, "project": {...}}`, the folder and its history stay.
- `harness project relocate --id ID --path P --json` -> `{"ok": true, "project": {...}}`.
- **failure:** `{"ok": false, "error": "<russian text for the user>", "code": "...", ...}`. Codes: `name_empty`, `name_long`, `path_empty`, `not_empty` and `is_repo` (both carry `can_open: true` and `probe`), `no_permission`, `unavailable`, `not_a_folder`, `need_git` (carries `need_git: true`, the interface offers the portable Git download), `no_identity` (commit refused for lack of name and e-mail), `git_failed`, `config_conflict`, `missing` (the folder of a registered project is gone), `unknown_project`, `registry_unreadable`, `registry_unwritable`.

---

## doctor

`harness doctor --root R --json`

- **ok:** `{"ok": true, "config": "<path>", "db": "<path>",
  "providers": [{"name": "local-ollama", "alive": false}], "runtime": "docker|null", "sandbox": {"active": "docker|wasi|null", "docker": "docker|null", "wasi": false},
  "vm": {"os": "macos", "arch": "x86_64", "accelerators": ["hvf", "tcg"], "best": "hvf", "speed": "fast", "qemu": null, "hints": []}}`
- **`ok` mirrors process exit:** any down provider or no isolation at all flips `ok` to false,
  details stay in the payload.
- **additive:** `"sandbox": {"active": "docker|podman|wasi|null", "docker": "docker|null", "wasi": true}`.
  `runtime` stays the container runtime only; `wasi` is the built-in WebAssembly sandbox (python only),
  `active` is what `backend: auto` would use.

---

## sandbox status

`harness sandbox status --root R --json [--backend B]`

- **ok:** `{"ok": true, "active": "wasi", "configured": "auto", "docker": null, "wasi": true,
  "wasi_assets": "<path>", "wasi_commands": ["python", "pytest", ...], "note": "..."}`; exit 1 when nothing is available.

---

## clarify

`harness clarify --root R --title T --json [--offline] [--answers "a;b"] [--yes] [--max-steps N]`

- **ok:** `{"ok": true, "task_id": "abc12345", "branch": "task/abc12345-slug",
  "spec_path": "<path>", "tree_path": "<path>", "nodes": 3, "steps": 3}`
- interactive use without `--answers` is a TTY-only path, the UI always passes `--answers`
  (one shot) or drives `--max-steps 1` loops per question in contract v2.

---

## gitbus checkout / commit / remove

- **checkout:** `{"ok": true, "branch": "...", "worktree": "<path>"}`
- **commit:** `{"ok": true, "sha": "abc123..."}`, clean tree: `{"ok": true, "sha": null, "clean": true}`
- **remove:** `{"ok": true}`

---

## sandbox exec

`harness sandbox exec --root R --task T --backend B --json -- <cmd...>`

- **ok:** `{"ok": true, "exit_code": 0, "stdout": "...", "stderr": "...", "duration_ms": 12}`
- **command failure is data, not a crash:** `ok` stays true, `exit_code` carries it.
  transport failures use the failure envelope with exit code 1.

---

## worker run

`harness worker run --root R --task T --json [--offline] [--backend B]`

- **ok:** `{"ok": true, "commits": [{"node": "t1", "sha": "abc..."}]}`
- **node failure:** failure envelope `{"ok": false, "error": "[t2] gave up ...", "node": "t2"}`.
- **resume:** reruns skip DONE nodes, entries carry additive `"skipped": true` with the old sha.

---

## worker fix

`harness worker fix --root R --task T --json [--max-rounds 2]`

- needs a CHANGES_REQUESTED verdict, feeds notes back into the sandbox,
  re-verifies, re-reviews until APPROVED or the round cap.
- **ok:** `{"ok": true, "rounds": 1, "verdict": "APPROVED", "shas": ["abc..."]}`
- **still red:** exit 1 with the last verdict in the payload.

---

## stream

`harness stream --root R --task T --json [--follow] [--new] [--timeout S]`

- **the one command that breaks "exactly one JSON object":** stdout is NDJSON, one event per line, flushed per line.
  event shape and the full table live in `UI_EVENTS.md` (section 2). every event carries `"v": 1`.
- **usage error (unknown task):** a single failure envelope line, exit 2.
- unknown event types and fields must be ignored by readers.

---

## pr create / show / merge

- **create:** `{"ok": true, "manifest": "<path>", "files": 3, "commits": 3}`
- **show:** full `PrManifest` object
  `{"ok": true, "task_id": "...", "source_branch": "...", "target_branch": "main",
    "files": [...], "commits": [...], "diff_stat": "...",
    "verdict": "PENDING|APPROVED|CHANGES_REQUESTED", "critique": [...]}`
- **merge:** `{"ok": true, "sha": "abc...", "target": "main"}`
- **merge blocked:** `{"ok": false, "error": "verdict is PENDING..."}`.

---

## review run

`harness review run --root R --task T --json [--offline]`

- **ok:** `{"ok": true, "verdict": "APPROVED|CHANGES_REQUESTED",
  "critique": [...], "files": 3, "diff_stat": "..."}`

---

## report

`harness report --root R --task T --json [--out PATH]`

- **ok:** `{"ok": true, "path": "<REPORT.md path>"}`

---

## rules for both sides

1. never print to stdout except the JSON object. `print()` for humans goes to `stderr`.
2. new fields are additive. renames bump `contract_version`.
3. UI mocks payloads from this file until the backend lands `--json`; mocks live in
   `ui/src/mocks/` and must match these schemas exactly.

### `harness memory search <query> [--task ID] [--limit N] --json`
- ok: `{"ok": true, "hits": [{"id": 1, "task_id": "...", "role": "assistant", "agent_role": "WORKER", "snippet": "...[match]...", "created_at": "..."}]}`

### `harness sandbox probe [--home DIR] --json`
- ok: `{"ok": true, ...}` with the same object as `vm` in `doctor` (`os`, `arch`, `guest_arch`, `accelerators`, `best`, `speed`, `qemu`, `ram_bytes`, `disk_free_bytes`, `can_exec_from_home`, `hints`).
- Needs no admin; only writes and deletes a temp file under `~/.harness` to test that binaries can run there.
