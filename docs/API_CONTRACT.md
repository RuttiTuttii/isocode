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

## account

Accounts on the IsoCode service, the spec is in `docs/ACCOUNTS.md`. The password is read from stdin only, one line (two lines for `password`), and is never printed, logged or put into an envelope. The session and the gateway token go to `<root>/.harness/secrets.env` as `ISOCODE_SESSION` and `ISOCODE_CLOUD_TOKEN`, owner-only. Neither token ever appears on stdout.

Shared flags: `--root R`, `--config C`, `--url U` (default `cloud.url` from config, then the address the `isocode-cloud` provider was saved with), `--insecure` (allows plain http outside localhost).

- `harness account register --login L --password-stdin --json` -> `{"ok": true, "login": "...", "role": "user", "must_change_password": false, "provider": "isocode-cloud"}`
- `harness account login --login L --password-stdin --json` -> same shape. `must_change_password: true` means the password is temporary: the interface sends the user to `password` before anything else. The session is saved anyway.
- `harness account logout --json` -> `{"ok": true, "signed_out": true}`. The local session is deleted in every case. When the service did not confirm the logout, the envelope also carries `"warning": "<text>"`. The gateway token and the provider stay.
- `harness account whoami --json` -> `{"ok": true, "login": "...", "role": "...", "must_change_password": false, "quota": {...}}`, the quota object is the one `/v1/auth/me` returns.
- `harness account password --password-stdin --json` -> `{"ok": true}`. stdin carries the old password on the first line and the new one on the second. The other sessions of the account end, the saved one stays valid.
- `register` and `login` save the provider `isocode-cloud` and switch it on, the guest provider stays on. When a guest provider is saved, its `fallback` is set to `isocode-cloud`: the guest hands over to the account when its quota is gone or the service is down.
- **failure:** `{"ok": false, "error": "<text>", "reason": "<code>"}`, plus `"retry_after": <seconds>` when the service sent it. Exit `1` for a service answer or no connection, exit `2` for usage.
  - `reason` from the service is passed through unchanged, for example `invalid_credentials`, `locked`, `rate_limited`, `weak_password`, `bad_login`, `login_taken`, `unauthorized`, `forbidden`, `too_large`, `bad_request`.
  - local reasons: `unreachable` (no connection or timeout), `bad_response` (not an account answer), `bad_shape` (answer without a session or token), `bad_url`, `no_service` (no address known), `insecure_url` (plain http outside localhost without `--insecure`), `no_password` (stdin is empty or a line is missing), `no_session` (not signed in, for `whoami` and `password`), `provider_failed` (session saved, provider not, the reason is on stderr).
- the same `--insecure` and address rules apply to every command. `logout` still deletes the local session when the address is refused, and then reports `warning`.

---

## ticket

Bug reports, questions and password reset requests, the spec is in `docs/ACCOUNTS.md`. Flags as in `account` (`--root`, `--config`, `--url`, `--insecure`). A saved session goes as `Authorization: Bearer` and is never printed.

- `harness ticket submit --kind bug|question|password_reset --title T --body B [--contact C] [--login L] [--meta-json JSON] --json`
  - with a saved session every kind is sent signed in. `password_reset` takes its login from the session, `--contact` is still required.
  - without a session only `password_reset` is sent, anonymously, and needs `--login` and `--contact`. any other kind fails `no_session` before any request.
  - without `--meta-json` the meta is `{"version": ..., "platform": ...}`: `version` from the installed package (left out when there is none), `platform` is `sys.platform`. with `--meta-json` the json object is sent exactly as given, nothing is added to it. the limit of 1000 bytes applies to what is sent.
  - texts go to the service as given. the anonymous answer is `{"ok": true}` whether or not the login exists. a signed-in answer adds `"ticket": {...}`.
- `harness ticket list --json` -> `{"ok": true, "tickets": [...]}`, newest first.
- `harness ticket show --id N --json` -> `{"ok": true, "ticket": {..., "comments": [...]}}`.
- `harness ticket comment --id N --body B --json` -> `{"ok": true, "comment": {...}}`. the body is 1 to 2000 chars and not blank after trimming.

## admin

Moderation for accounts with role `admin`. Every command needs a saved session. A user session gets `forbidden`.

- `harness admin users --json` -> `{"ok": true, "users": [{"id", "login", "role", "disabled", "must_change", "created_at"}]}`.
- `harness admin role --id ID --role user|admin --json` -> `{"ok": true}`.
- `harness admin disable --id ID [--enable] --json` -> `{"ok": true}`. without `--enable` the account is blocked, with it the block is lifted.
- `harness admin reset-password --id ID --json` -> `{"ok": true, "temp_password": "..."}`. the temp password is shown once and written nowhere. text mode prints it with a warning line, the json warning goes to stderr. the user must change it before anything else.
- `harness admin tickets [--status S] [--kind K] [--limit N] [--offset N] --json` -> `{"ok": true, "tickets": [...], "counts": {"open": 0, "in_progress": 0, "closed": 0}}`. `limit` is 1 to 200 (service default 50), `offset` is 0 to 1000000000.
- `harness admin ticket --id N --json` -> `{"ok": true, "ticket": {...}}`, with `closed_by` in the admin view.
- `harness admin ticket-comment --id N --body B --json` -> `{"ok": true, "comment": {...}}`. the body is 1 to 2000 chars and not blank after trimming.
- `harness admin ticket-status --id N --status open|in_progress|closed --json` -> `{"ok": true}`.

Shared rules for both groups:

- **failure:** `{"ok": false, "error": "<text>", "reason": "<code>"}`, plus `"retry_after"` when the service sent it. exit `2` for usage and local checks, exit `1` for an answer or a failure of the service.
  - `reason` from the service is passed through unchanged: `unauthorized` (session missing or expired), `forbidden` (not an admin, last admin, or blocking yourself), `must_change_password` (temp password, change it first), `not_found` (also for a foreign ticket id), `conflict` (comment in a closed ticket), `rate_limited` (ticket cap reached), `bad_request`, `too_large`.
  - local reasons, all before any request: `bad_request` (ticket id, user id, enum, limit or offset, `--meta-json`, missing contact or login, text lengths and blank texts), `no_session` (not signed in, or a non-password kind without a session), `no_service`, `insecure_url`, `bad_url`. the network reasons are `unreachable` and `bad_response`, the shape reason is `bad_shape`.
- **ids:** ticket numbers are whole numbers from 1 to 999999999999999999. user ids are the service ids, 1 to 64 characters of letters, digits, `_` and `-`; the service issues hex ids.
- **texts:** `--title`, `--body`, `--contact` are sent as json strings, untouched. they are checked locally the way the service checks them: title 1 to 120 chars and body 1 to 4000 chars, both not blank; contact up to 200 chars after trimming. comment bodies are 1 to 2000 chars and not blank.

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
