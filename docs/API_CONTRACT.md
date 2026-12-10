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

## models

Model lists of the providers, the spec is in `docs/MODELS.md`. Every command takes `--root`, `--config` and `--json`. A key comes from stdin only (`--key-stdin`, one line), never from argv: an unknown option is refused without echoing its value, and no key appears in stdout, stderr, json or an error text.

- `harness models list [--provider NAME] [--timeout S] --json`
  - one request per provider, all in parallel, each limited to `--timeout` seconds (default 8, above 0 and at most 120). A hung provider does not delay the others. Without `--provider` every active provider is listed; `--provider` takes one provider, active or not.
  - **ok:** `{"ok": true, "providers": [{"name", "protocol", "active", "primary", "reachable", "source", "reason", "error", "models": [{"id", "window", "local", "default"}]}]}` (catalog fields `cost_multiplier`, `max_output_tokens`, `supports_reasoning`, `reasoning_efforts` are added when provided by the server or config)
  - `source`: `live` (the server sent a list), `hint` (the server answered without a list, the built-in hints are shown and the interface must say so), `none` (no list, `models` is empty).
  - `reason` is set only with `source: none`: `unreachable` (no connection), `timeout`, `unauthorized` (http 401 or 403), `bad_response` (http 5xx, not json, or no model list in the answer). `reachable` is true whenever the server answered.
  - `window` is `context_length`, `context_window` or `max_context_length` from the model object when it is an integer, otherwise `null`.
  - `local` is true for protocol `ollama` and for localhost, 127.0.0.0/8, ::1, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 and fc00::/7.
  - `default` is true for the model equal to the provider's `default_model`. `primary` is the first active provider in config order.
  - model ids: control and invisible characters are removed, ids longer than 200 characters are dropped, at most 500 models per provider. `error` never contains a key, a header or a query string.
  - a provider that needs a key and has none gets `source: none, reason: unauthorized`; the other providers are unaffected.
  - an unknown `--provider` gives `{"ok": false, "reason": "unknown_provider"}`, exit 2. Failed providers do not change the exit code, their state is in the payload.

- `harness models pull --provider NAME --model M --json`
  - only for protocol `ollama`, otherwise `{"ok": false, "reason": "unsupported"}`, exit 2. `M` must match `[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}`, otherwise `bad_request` before any request.
  - the core sends `POST <base_url>/api/pull` with `{"model": M, "stream": true}` and no key, and writes nothing to the config.
  - under `--json` stdout carries only ndjson: progress lines `{"event": "progress", "status": "...", "completed": 0, "total": 0}` and, as the last line, the envelope. Progress is written at most 4 times per second. When the stream ends, the last progress event that the throttle skipped is written after a short pause (so the rate still holds) and before the envelope.
  - **ok:** `{"ok": true, "model": "M"}`. **failure:** `{"ok": false, "reason": "...", "error": "..."}`, exit 1.
  - reasons: `unreachable`, `timeout` (no data for 60 seconds in a row, a connect timeout included), `pull_failed` (the server sent an `error`, or the stream ended before `success`). `unsupported`, `bad_request`, `bad_url` and `unknown_provider` are checked before the request and exit 2.
  - text mode prints `status completed/total` lines to stdout and `pulled M` at the end.

- `harness provider test` checks a provider and saves nothing: no config or secrets write, the key from stdin only.
  - by name: `--name N [--model M] [--probe]`, the saved key and settings are used.
  - without saving: `--base-url U --protocol openai|anthropic|ollama|openai-responses|chatgpt [--key-stdin] [--model M] [--probe]`.
  - `--name` and `--base-url` are exclusive, `--name` does not combine with `--protocol` or `--key-stdin`.
  - **ok:** `{"ok": true, "reachable": true, "latency_ms": 123, "source": "live", "models_count": 3, "models": ["a", "b", "c"], "probe": {"ok": true, "ms": 900, "error": ""}}`. `models` holds at most 50 ids, `models_count` counts all of them (up to 500). `source` can be `hint` as in `models list`.
  - `probe` appears only with `--probe`: one request with one user message `ping` and `max_tokens` 8. The model is `--model`, else the saved `default_model`, else the first listed model. A failed probe does not fail the command: `probe.ok` is false and `probe.error` says why. The ollama adapter does not send `max_tokens`, so its probe is not capped.
  - **failure:** `{"ok": false, "reason": "unreachable|unauthorized|timeout|bad_response|bad_url|unknown_provider", "error": "..."}`. `bad_url` and `unknown_provider` exit 2, the others exit 1.
  - each request has a 10 second limit.

- `harness provider set --name N [--model M] [--active|--inactive] [--primary] [--max-concurrency N] [--fallback F|--no-fallback] [--base-url U] [--key-stdin] --json`
  - changes only the given fields. `--primary` moves the provider to the front of the list and switches it on, the first active provider is the primary. `--primary` with `--inactive` is refused.
  - `--fallback F` takes only the name of another existing provider. A cycle (A to B and B back to A, or longer) is refused with `bad_request`, and a provider cannot fall back to itself.
  - `--max-concurrency` is from 1 to 32. `--base-url` must be http or https with a host.
  - `--key-stdin` writes the key into `.harness/secrets.env` under the variable the provider already uses. If another provider uses that variable too, the key goes to a new variable (`NAME_API_KEY`, then `NAME_API_KEY_2`, ...), so the other provider keeps its key.
  - the new config is written to a temporary file next to `config.yaml`, checked with `load_config`, and only then replaces the file. A refused change leaves the config and the secrets as they were.
  - **ok:** `{"ok": true, "name": "N", "is_active": true, "primary": false, "default_model": "", "max_concurrency": 3, "fallback": "", "key_saved": false}`.
  - **failure:** `{"ok": false, "reason": "unknown_provider|bad_request|bad_url|bad_config|write_failed", "error": "..."}`. usage and validation errors exit 2, write errors exit 1.

- `harness provider remove --name N --json`
  - deletes the entry. Providers whose `fallback` pointed to it get the field cleared. A secret that the removed provider used is deleted from `.harness/secrets.env` only when no other provider references it.
  - any provider can be removed, the last active one and the guest `isocode` included. The core does not refuse; the interface warns when `active_left` will be 0.
  - the new config is validated and replaces the old file first, the secret is deleted after that. A failed secret removal is reported as a warning on stderr and leaves an unused secret behind.
  - **ok:** `{"ok": true, "removed": "N", "fallbacks_cleared": ["X"], "active_left": 2}`.
  - **failure:** `{"ok": false, "reason": "unknown_provider", "error": "..."}`, exit 2. A broken config file gives `bad_config`.

### which provider the worker and clarify commands use

When `--provider` is empty, `clarify`, `worker run`, `worker fix` and `review run` take the first active provider in config order, the same one that `models list` marks `primary`. The code was checked and already does this, nothing changed for it.

- `clarify` without an active provider asks offline questions; `worker run` and `review run` run offline (templates, rules-only review).
- `worker fix` needs a model: with no active provider it fails with exit 1, `--offline` is refused.
- `--provider NAME` is used as given. It is not checked against the config or the active flag before the run starts, so the interface must pass a name from the `models list` output.
- `--model` defaults to the `default_model` of the chosen provider when it is `default` or empty.

---

## chatgpt login / logout / status / models

Sign in with ChatGPT, the spec is in `docs/CHATGPT.md`. All four take `--json`. Tokens never appear in stdout, stderr, json or an error text.

- `harness chatgpt login [--no-browser] [--port N] [--timeout S] [--model M] [--primary] [--root R] [--config C] --json`
  - opens the browser (also prints the url to stderr), waits for the loopback callback on `127.0.0.1:N` (default 1455, another free port if it is taken), exchanges the code and saves the tokens to `$HARNESS_HOME/chatgpt_auth.json` (0600). `--no-browser` only prints the url. `--timeout` is how long it waits, default 600.
  - then it creates or updates the provider `chatgpt` (`protocol_type: chatgpt`, `base_url: https://api.openai.com/v1`, no key) in the config. other providers keep their `is_active`; a new entry goes last, `--primary` moves it to the front. `--model` sets `default_model`, otherwise the first model the account lists (empty if the list is unavailable).
  - **ok:** `{"ok": true, "provider": "chatgpt", "email", "plan_usage", "first_sign_in", "model", "config", "created"}`. `plan_usage` false means the plan scope was not granted.
  - **errors:** `auth_error` (denied, timeout, state or id token mismatch, failed code exchange; exit 1), `config_error` (signed in, provider not saved; exit 1).
- `harness chatgpt logout --json` revokes the refresh token and clears the saved tokens, the config stays. **ok:** `{"ok": true, "signed_in": false, "revoked": bool}`; `revoked` false means the server did not confirm, the local tokens are cleared anyway. exit 0 also when nobody was signed in.
- `harness chatgpt status --json` -> `{"ok": true, "signed_in", "email", "plan_usage", "expires_at", "expires_in_s"}`. `expires_*` describe the access token (it is refreshed on use), null when not signed in. exit 0 in both states.
- `harness chatgpt models --json` -> `{"ok": true, "models": [{"slug", "name"}]}`, only models the account lists. **errors:** `not_signed_in` (exit 2), `auth_error`, `unreachable` (exit 1).
- env `HARNESS_CHATGPT_AUTH_BASE` replaces `https://auth.openai.com` (tests only).
- the provider protocols `openai-responses` (static key, `/responses`) and `chatgpt` are accepted by `provider add` and `provider test`; `provider list` reports `has_key: true` for `chatgpt` while signed in.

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
- **additive:** `"mcp": [{"name": "rea", "enabled": true, "state": "ok|down|off", "tools": 207, "error": ""}]`, one row per server in `$HARNESS_HOME/mcp.json`, empty array without the file.
  every enabled server is started once and its tools are listed. a down server does not change `ok` or the exit code. `error` carries the exit code and the end of stderr.

---

## sandbox status

`harness sandbox status --root R --json [--backend B]`

- **ok:** `{"ok": true, "active": "wasi", "configured": "auto", "docker": null, "wasi": true,
  "wasi_assets": "<path>", "wasi_commands": ["python", "pytest", ...],
  "limits": {"cpus": 2.0, "memory_mb": 1024, "pids": 256, "wasi_pip": true}, "note": "..."}`; exit 1 when nothing is available.

---

## sandbox limits

`harness sandbox limits --root R --json [--cpus N] [--memory-mb N] [--pids N] [--pip on|off]`

- without flags it reads, with flags it validates and writes the `sandbox` section of `config.yaml`.
- **ok:** `{"ok": true, "cpus": 1.5, "memory_mb": 768, "pids": 256, "wasi_pip": true, "changed": ["cpus", "memory_mb"]}`
- **error:** `{"ok": false, "error": "bad value for cpus: Input should be greater than 0"}`, exit 2. ranges: cpus 0 < N <= 64,
  memory 128..262144 MB, pids 16..65536.
- docker gets `--cpus`, `--memory` with `--memory-swap` equal to it and `--pids-limit`. when the runtime has no cgroup cpu
  controller (rootless podman) the container starts without the cpu cap, memory and process caps stay.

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

## chat

`harness chat ["message"] --root R --json [--provider P] [--model M] [--mode strict|direct] [--tools auto|native|text] [--web auto|on|off] [--context-window N] [--multiplier F] [--reasoning-effort E] [--auto-compact on|off] [--history on|off] [--backend B] [--max-steps 20] [--max-agents N] [--code-mode on|off]`

- the model gets file tools (`read_file`, `write_file`, `edit_file`, `multi_edit`, `apply_patch`, `move_path`, `delete_path`, `grep`, `glob`, `list_dir`) jailed to `--root`, shell tools (`run`, `read_output`, `diagnostics`) and talk tools (`show_user`, `send_file`, `ask_user`, `todo_write`, `todo_read`, `remember`, `recall`). the full list with parameters and limits: `docs/TOOLS.md`, protocol: `docs/PLAN_TOOLS.md`. all file tools share one path check (inside the project after symlinks, `.git`, `.harness`, `.env*`, `config.yaml` and databases closed), changes need a `read_file` first and fail when the file changed since.
- `read_file(path, lines?, offset?, limit?)`: `offset` (from 1) with `limit` is an alternative to `lines=a-b`. png, jpeg, gif and webp files (by magic bytes, up to 5 MB, 4 per step) are handed to the model as an image in the next message; if the provider refuses images the picture becomes a text placeholder with name, type and size and the turn goes on. pdf comes back as text when the optional `pypdf` is installed (`pip install 'agent-git-harness[pdf]'`), otherwise the tool says so. `multi_edit(path, edits)` applies `{old, new, replace_all?}` edits in order, all or nothing, errors name the edit number. `apply_patch(patch)` takes a unified diff for several files (create, delete, change), checks everything in memory first and needs no `patch` binary; renames are refused, use `move_path(src, dst)`. `delete_path(path, recursive=false)` deletes a folder only with `recursive=true` and refuses folders that hold protected paths.
- `diagnostics(path?)` runs `ruff check --no-fix` (a stdlib syntax check without ruff), `tsc --noEmit` (needs `tsconfig.json` and `node_modules/.bin/tsc`), `go vet ./...` or `cargo check` through the chat's runner, output goes to an `out#N` ref like `run`. with nothing to check with it says so instead of reporting a clean result.
- `show_user` copies a slice of an output (`out#N`) or a file on the core side and prints it as `--- title [kind] source:a-b` followed by the lines (stderr under `--json`). `ask_user` needs a terminal on stdin and no `--json`, otherwise the tool tells the model nobody can answer.
- `--events`: machine mode for the desktop ui, ndjson events on stdout and json commands on stdin, protocol in `docs/UI_EVENTS.md` section 7. implies `--json`: a startup failure is the usual `{"ok": false, ...}` envelope with exit 2.
- past chats, see `docs/CHATS.md`: with `--history on` (default) the chat is saved in the project database, the first line printed is `[chat:xxxxxxxx]` (stderr under `--json`, the id is also the `chat` field of the json answer). once another saved chat exists the model gets `chat_search(query, limit?)` and `chat_open(chat, lines?)`. there is no resume.
- interactive terminal, see `docs/REPL.md`: readline history and Tab completion, `/help`, `/model [name]`, `/tools`, `/clear`, `/usage`, `/exit`/`/quit`, multi-line input (`\` at the end of a line, `"""` blocks), Ctrl+C stops the running turn at once (the model request is abandoned), a second Ctrl+C leaves. a piped stdin keeps the plain line protocol with the same commands.
- context and compaction, see `docs/CONTEXT.md`: `/context` prints the window by segment, `/compact [focus]` and automatic compaction replace older messages by a summary, `/compact-model` chooses the model that writes it (asked once before the first compaction in a terminal, saved in `$HARNESS_HOME/compact.json`). `--context-window` overrides the provider's `context_window` (config field, 0 = unknown, then 128000). under `--json` the payload gains `context`: `{window, used_estimate, measured_last_request, free, reserve, compact_at, deferred_mcp_tokens, estimate: true, segments: [{name, tokens, detail}], usage: {chat|compaction: {input, output, calls}}}`. every number is an estimate (characters / 4) except `measured_last_request` and `usage`, which come from the provider.
- attachments, see `docs/ATTACHMENTS.md`: with `--events` the `send` command takes `attachments: [{name, mime, data(base64)}]` (10 MB per file, 25 MB and 10 files per message). files are saved under `<project>/.harness/uploads/<chat>/`; pictures (png, jpeg, gif, webp, by magic bytes) reach the model as images, utf-8 text up to 200 KB is inlined, other files are described by name and size. a limit hit closes the turn with `message not sent: ...` and nothing is sent. a provider 400 that names images ends the turn with an error instead of dropping the picture.
- skills and inputs, see `docs/SKILLS.md`: `skill_load(name, file?)` is registered when at least one skill is `on`, and the one-line listing of every `on` skill rides in the system prompt (3000 characters at most). `/skill:name request`, `/command args` and `@path` in the message are expanded before the model sees it; the person's typed text is what `remember` quotes are checked against. an unusable command (unknown skill, switched off, unknown `/word`) exits 2 in one-shot mode and prints the reason in the interactive prompt without sending anything to the model.
- sub-agents, see `docs/AGENTS.md`: the tool `agent_run(description, prompt, kind?, model?)` runs a child chat loop (`explore` reads only, `general` has the parent's tools minus `ask_user`, `show_user`, `remember`, `recall`, `todo_write` and `agent_run`). several `agent_run` calls in one answer run in parallel, at most `--max-agents N` at once (1..16, default `agents.max_parallel` in the config, 3), the rest queue; results keep the order of the calls. child tokens are billed to the chat as `usage` kind `agent`, and `--events` carries `agent_started`, `agent_finished` and child events tagged with `agent_id` (`docs/UI_EVENTS.md` section 7). `--max-agents` outside 1..16 exits 2.
- code mode, see `docs/CODE_MODE.md`: off by default. `--code-mode on|off` beats `chat.code_mode` in the config (`code_mode_timeout_s` default 120, `code_mode_max_calls` default 200); `/code-mode [on|off]` switches it in the interactive prompt, and the events stream takes the command `set_code_mode` and the text `/code-mode`. when it is on the model sees `run_script(code)` (python; the other tools are functions inside it, listed in its description) plus `ask_user` and `agent_run`, which a script cannot call. the script runs in a separate process with an empty environment and talks to the core over json lines; every tool call goes back through the same registry. engine: `docker exec -i python3` in the session container for docker; otherwise CPython in the built-in wasm sandbox without the project (named pipes, no sockets, no subprocess), also in direct mode; a local `python -I` only when the wasm files are missing (a packaged sidecar runs the hidden `harness codemode-worker` instead). vm and Windows without docker cannot hold a channel open: the mode stays off and the reason is printed (`notice` under `--events`). events: `script_started`, `script_finished`, `code_mode_changed`, tool events with `script_id`; `chat_started` carries `code_mode`.
- mcp: with a `$HARNESS_HOME/mcp.json` the model also gets `tool_search`, `mcp_call` and `mcp_servers` for external stdio and http servers, see `docs/MCP.md`. no file means no mcp tools, a broken file only prints `mcp warning: ...`.
- memory: the system prompt carries the enabled entries of the global memory (`$HARNESS_HOME/memory/global.json`) and the project memory (`<root>/.harness/memory/project.json`), capped at 3000 characters. an entry made by `remember` with a `quote` is stored as `user_said` only when the quote is an exact piece of something typed in the chat, otherwise as `inferred`.
- `--tools auto` (default) sends the tools as json schemas and reads structured calls for `openai` and `anthropic` providers, and uses fenced ```tool blocks for the rest. `native` and `text` force one. the ollama adapter refuses native calls on purpose, and a fallback chain that lands on it fails with a 400 instead of running without tools.
- git tools: `git_status`, `git_diff`, `git_log`, `git_commit(message, paths)`, `checkpoint`, `restore`. they run on the host with hooks, `core.fsmonitor`, external diff and pathspec magic switched off. `git_commit` takes explicit files or folders only (never the whole tree, no `-a`) and skips protected files such as `.env`, `config.yaml` and databases. `checkpoint` snapshots the working tree including untracked files into `refs/isocode/checkpoints/cpN` without touching the index or the tree; `restore` writes a checkpoint back, removes files created after it, never touches ignored or protected files, and saves the state it replaced first so a restore can be undone.
- background jobs: `job_start`, `job_status`, `job_tail`, `job_wait(id, timeout, pattern)`, `job_kill`. output streams into an `out#N` entry while the command runs (stderr merged in order), `job_wait` returns when the job exits, a line matches the regex, or the timeout passes. at most 5 running jobs, all are killed when the chat ends. supported by the local and docker backends, wasi and vm answer that they cannot.
- `web_search(query, limit?)`: DuckDuckGo html results (title, url, snippet; `limit` 1..10, default 5), no keys, 15 s, one request, no retries; a 202/403/429 or a captcha page is an error that says not to retry. same switch and network rules as `web_fetch`. fixture tests only, no network in the suite.
- `web_fetch(url)`: public http(s) pages as text. the dns answer is judged, not the name: loopback, private, link-local, CGNAT and reserved ranges (including `::ffff:` forms) are refused, every redirect hop is checked again, at most 5 redirects, 1 MB, 15 s, text content types only. the result is marked as untrusted data and long pages go to an `out#N` ref. `--web auto` (this flag controls both `web_fetch` and `web_search`) enables it in `direct` mode and in `strict` only when the configured sandbox network is not `none`, because the request leaves from the host and would step around a closed sandbox network. known gap: a dns answer can change between the check and the connection (rebinding).
- `--mode strict` (default) runs commands in the configured sandbox backend. without any isolation the command fails with exit 2 and a hint to use `--mode direct`. `direct` runs commands locally in the project folder, without isolation.
- with a message: one turn. without it: an interactive prompt, `/exit` or end of input leaves. under `--json` use a message, stdout carries one object.
- **ok:** `{"ok": true, "replies": ["..."], "prompt_tokens": 14, "completion_tokens": 6, "weighted_tokens": 4, "cost_multiplier": 0.2}`
- **failure:** `{"ok": false, "error": "..."}`, exit 1 for the step limit or a model that keeps breaking the tool format, exit 2 for a missing config or sandbox.
- not yet: no timeline events (`record_event`), no `--resume`. what the model sees of a chat lives only for the run, the saved copy is for search and reading.

---

## chats list / search / show / rm

`harness chats list|search QUERY [--limit N] [--json]`, `harness chats show ID [--lines 1-120] [--json]`, `harness chats rm ID [--json]` (all take `--root R`, `--config`, `--db`).

- **list ok:** `{"ok": true, "chats": [{"id": "chat:1a2b3c4d", "started": "2026-10-31 11:33:02", "last": "...", "messages": 9, "title": "first user message, 80 chars"}]}`, newest first, times in UTC.
- **search ok:** `{"ok": true, "hits": [{"chat": "chat:...", "when": "...", "role": "user", "tool": "", "snippet": "... [matched] words", "line": 5}]}`, at most two hits per chat.
- **show ok:** `{"ok": true, "chat": "chat:...", "total_lines": 31, "from": 1, "lines": ["[user] ..."]}`.
- **rm ok:** `{"ok": true, "removed": "chat:...", "messages": 9}`.
- **errors:** bad id (`chat:` plus 4 to 16 hex characters), unknown chat, bad `--lines`: `{"ok": false, "error": "..."}`, exit 2.

---

## skill list / check / show / on / off / roots

`harness skill list|check [--json]`, `harness skill show|on|off NAME [--json]`, `harness skill roots [on|off ID] [--json]` (all take `--root R`). skills are read from the harness, Claude Code, agents and Codex folders and from enabled plugins, see `docs/SKILLS.md`.

- **list ok:** `{"ok": true, "skills": [{"name": "pdf-tools", "status": "on|off|invalid|shadowed", "source": "user|project|plugin", "auto": true, "description": "...", "path": "...", "error": "", "listing_tokens": 31, "body_tokens": 240, "root": "claude", "plugin": "", "user_invocable": true, "allowed_tools": null, "model": null, "argument_hint": null}]}`. token numbers are estimates (characters / 4). `root` is the root id (`harness|claude|agents|codex|project-harness|project-claude|project-agents|plugins`), `plugin` the plugin name for plugin skills, whose `name` is `plugin:skill`. `allowed_tools`, `model` and `argument_hint` carry the Claude Code frontmatter values unchanged and are not applied.
- **roots ok:** `{"ok": true, "roots": [{"id": "claude", "path": "...", "source": "user|project|plugin", "enabled": true, "exists": true, "skills": 12}]}`. `skills` counts SKILL.md files in the folder, also when it is switched off. `roots on|off ID` switches a root and prints the same list; unknown id: `{"ok": false, "error": "unknown skill root ..."}`, exit 2. a switched off root is not searched. state is kept in `$HARNESS_HOME/skills-state.json` under `roots`.
- **check:** same payload plus `"invalid": N`, exit 1 when N > 0.
- **show:** `{"ok": true, "skill": {...}, "text": "..."}`, `text` is what the model gets from `skill_load` (the description for a switched off skill).
- **on / off:** state is kept in `$HARNESS_HOME/skills-state.json`. unknown name: `{"ok": false, "error": "unknown skill ..."}`, exit 2.

---

## plugin marketplace / list / install / uninstall / enable / disable / show / import

`harness plugin marketplace add SOURCE|list|update [NAME]|remove NAME [--json]`, `harness plugin list [--available] [--json]`, `harness plugin install PLUGIN@MARKETPLACE [--enable] [--json]`, `harness plugin uninstall|enable|disable|show PLUGIN@MARKETPLACE [--json]`, `harness plugin import claude [--with-plugins] [--enable] [--dry-run] [--json]`. formats, layout of `$HARNESS_HOME/plugins` and the security rules are in `docs/PLUGINS.md`. installing runs no code and leaves the plugin disabled unless `--enable`.

- **marketplace add:** SOURCE is `owner/repo`, a git url (`url#ref` pins a branch or tag) or a local folder (registered in place). ok: `{"ok": true, "marketplace": {"name", "source", "kind": "github|git|directory", "path", "updated", "commit", "plugins": 5, "error": "", "description": ""}}`. the same name from another source: error, exit 2.
- **marketplace list:** `{"ok": true, "marketplaces": [<row as above>]}`.
- **marketplace update:** `{"ok": true, "marketplaces": [{"name", "status": "updated|unchanged|local|error", "error", "commit"}]}`, exit 1 when a row is `error`, exit 2 for an unknown NAME.
- **marketplace remove:** `{"ok": true, "name": "...", "installed_plugins": ["x@name"]}`, plugins already installed from it stay.
- **list:** `{"ok": true, "plugins": [{"plugin": "x@m", "name", "marketplace", "version", "commit", "enabled", "path", "installed": true, "missing": false, "description", "author", "skills": ["x:s"], "commands": ["x:c"], "mcp_servers": ["srv"], "unsupported": {"hooks": false, "agents": 0}, "warnings": []}]}`. with `--available` the rows are the marketplace entries: `{"plugin", "name", "marketplace", "description", "version", "source": "path|github|git|git-subdir|<other>", "supported": true, "reason": "", "installed": false}`.
- **install / enable / disable:** `{"ok": true, "plugin": {<list row>}}`. install replaces an installed copy and keeps its enabled flag unless `--enable`. an entry with an unsupported source (npm and others), a path that escapes the plugin folder, an unknown plugin or marketplace: `{"ok": false, "error": "..."}`, exit 2, nothing is left in the cache.
- **show:** the list row for an installed plugin, with `"mcp_commands": {"srv": "command args"}`; for a plugin that is only in a marketplace `{"plugin", "name", "marketplace", "installed": false, "enabled": false, "description", "version", "source", "supported", "reason"}`. hooks and agents are reported in `unsupported` and printed as "not supported yet".
- **uninstall:** `{"ok": true, "plugin": "x@m"}`, deletes the cache copy.
- **import claude:** `{"ok": true, "dry_run": false, "marketplaces": [{"marketplace", "source", "status": "added|exists|would_add|skipped|error", "reason"}], "plugins": [{"plugin", "status": "installed|exists|would_install|skipped|error", "reason"}]}`, exit 1 when a row is `error`. reads `$HARNESS_CLAUDE_HOME` (default `~/.claude`), never writes there; `plugins` is empty without `--with-plugins`; only plugins enabled in Claude Code are installed.

---

## mcp list / add / remove / on / off

`harness mcp list [--root R] [--json]`, `harness mcp add NAME (--command=CMD [--arg=A ...] [--env=KEY=VALUE ...] | --url=URL [--header=KEY=VALUE ...]) [--type=stdio|http|sse] [--timeout=N] [--json]`, `harness mcp remove|on|off NAME [--json]`. they edit `$HARNESS_HOME/mcp.json` and never start a server. other servers and unknown keys in the file stay as they are, the file is replaced atomically.

- **ok:** `{"ok": true, "servers": [{"name", "enabled", "command", "args", "env": [{"key", "value"}], "timeout", "transport": "stdio|http|sse", "url", "headers": [{"key", "value"}]}]}`, the list after the change. a literal secret in a header value is shown as `***`. `list` adds `"project": {"root", "path", "state": "trusted|untrusted|changed", "servers": [names]}` when `--root` (default `.`) holds a `.mcp.json`.
- exactly one of `--command` and `--url` (exit 2 otherwise). `--header` and `--url` mean `--type http`. a header value that looks like a secret must reference a shell variable, `--header=Authorization="Bearer ${TOKEN}"`.
- a value that starts with a dash needs the `=` form (`--arg=-y`).
- **errors** (exit 2): bad name (letters, digits, `_`, `-`, 1 to 40), empty command, timeout outside 1..600, an `--env` value that looks like a secret (write `${VAR}` instead), a name that exists, an unknown name, a `mcp.json` that is not valid json (it is never overwritten).
- `harness mcp check` rows also carry `source` (`user|project|plugin:NAME`), `transport`, `url`, `schema_tokens` (what the schemas of that server would cost if all were loaded, characters / 4) and `command`.

---

## mcp catalog / add --from-catalog

`harness mcp catalog [--json]`, `harness mcp add --from-catalog ID [--name NAME] [--json]`. описание каталога: `docs/MCP.md`. ничего не запускается.

- **catalog ok:** `{"ok": true, "catalog": [{"id", "title", "description", "transport": "stdio|http", "entry": {...as written to mcp.json}, "requires": ["npx"], "available": true, "missing": [], "secrets": [{"var", "hint", "set": false}], "homepage", "note", "added": false, "added_as": ""}]}`. `available` это результат `shutil.which` для каждого пункта `requires`, `set` говорит только, задана ли переменная в окружении ядра, значение не печатается. `added_as` это имя записи в mcp.json, совпавшей по пакету или url.
- **add --from-catalog ok:** `{"ok": true, "added": {"id", "name"}, "warnings": [], "servers": [...as in mcp list]}`. предупреждения: нет инструмента из `requires`, не задана переменная секрета. запись пишется в любом случае.
- **errors** (exit 2): неизвестный id (в тексте список известных), имя уже есть, плохое имя, `--from-catalog` вместе с `--command`, `--url`, `--header`, `--arg`, `--env` или `--type`, два разных имени (`NAME` и `--name`). `harness mcp add` без имени и без `--from-catalog`: exit 2.

---

## mcp import / trust / untrust

`harness mcp import claude|codex [--project PATH] [--dry-run] [--replace] [--json]`, `harness mcp trust ROOT [--json]`, `harness mcp untrust ROOT [--json]`.

- **import ok:** `{"ok": true, "source": "claude", "dry_run": false, "imported": [names], "replaced": [names], "skipped": [{"name", "reason"}], "secrets": [{"server", "field", "var"}], "warnings": []}`. sources: `~/.claude.json` (`HARNESS_CLAUDE_JSON`, plus `PATH/.mcp.json` and `projects[PATH]` with `--project`) and `~/.codex/config.toml` (`HARNESS_CODEX_CONFIG`). a secret-looking value is written as `${NAME}` and listed in `secrets` by variable name, values are never printed or copied. `--project` is for `claude` only. a missing source file or invalid json/toml: exit 2.
- **trust ok:** `{"ok": true, "project": {"root", "state": "trusted"}}`, stored with the sha256 of `ROOT/.mcp.json` in `$HARNESS_HOME/mcp-trust.json` (0600). no `.mcp.json` there: exit 2.
- **untrust ok:** `{"ok": true, "project": {"root", "state": "untrusted"}}`, exit 2 when the folder was not trusted.
- `check`, `chat` and `doctor` use the project servers only in state `trusted`; `changed` or `untrusted` gives a warning and skips them.

---

## compact-model

`harness compact-model get|set [--provider=P --model=M | --clear] [--json]` -> `{"ok": true, "compact_model": {"provider", "model"} | null}`. the saved choice of the model that writes compaction summaries (`$HARNESS_HOME/compact.json`).

---

## files

`harness files --root R --query=Q [--limit=20] [--json]` -> `{"ok": true, "items": [{"path", "kind": "file|dir", "bytes"}]}`. project file names for `@` completion: a name that starts with the query comes first, shallow paths before deep ones, folders end with `/`, protected files and vendored folders are never listed.

`harness files open PATH [--root R] [--json]` and `harness files reveal PATH [--root R] [--json]` -> `{"ok": true, "action": "open|reveal", "path": "out/report.pdf", "opener": "xdg-open|gio|open|explorer|startfile"}`. `PATH` is relative to the project root (`--root`, default `.`). the path is resolved first and has to stay inside the project: `..`, absolute paths and symlinks that leave the project are refused, a missing path is refused. failure: `{"ok": false, "error": "..."}`, exit 2. `open` hands the file to the system app (linux `xdg-open`, macOS `open`, windows `os.startfile`), `reveal` shows it in the file manager (linux `gio open` on the parent folder, `xdg-open` when there is no `gio`; macOS `open -R`; windows `explorer /select,`). files that can run as a program (`.exe`, `.bat`, `.sh`, `.app`, `.desktop`, `.lnk` and similar) are not opened, only revealed. the opener is started detached and the command waits at most 2 seconds for an early failure. `harness files --query Q` without an action keeps working. details: `docs/FILES.md`.

---

## mcp check

`harness mcp check [--json]`

- reads `$HARNESS_HOME/mcp.json` and the trusted `.mcp.json` of `--root` (default `.`), no config and no db needed. starts every enabled server once, lists its tools, closes it.
- **ok:** `{"ok": true, "servers": [{"name": "rea", "enabled": true, "state": "ok|down|off", "tools": 207, "error": ""}], "warnings": []}`
- exit 1 when any server is `down` (the json is still printed), 0 otherwise, including no file at all.

---

## memory list / add / edit / on / off / rm

`harness memory list [--scope all|global|project] [--all] --json`, `harness memory add --scope S --text T --json`, `harness memory edit ID --text T`, `harness memory on|off|rm ID` (all take `--root R`). ids are `g<N>` for global and `p<N>` for project and are not reused.

- **list ok:** `{"ok": true, "entries": [{"id": "g1", "scope": "global", "text": "...", "source": "user_said", "quote": "...", "message_id": 1, "created_at": 1.7e9, "enabled": true}]}`. `--all` includes switched off entries.
- `source` is `user_said` or `inferred`. an entry added or edited here counts as `user_said` with an empty quote, because the person typed it.
- **errors:** unknown id, bad id prefix, empty or over 500 characters text, or text that looks like a key: `{"ok": false, "error": "..."}`, exit 2.
- the existing `harness memory search` (dialog index) is unchanged.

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
