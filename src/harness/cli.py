"""cli entry, thin wrapper over config + db + gateway."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import httpx

from harness import models
from harness.clarifier.engine import ClarifierEngine
from harness.clarifier.repository import create_task, finish_task, load_history, save_answer, save_question
from harness.clarifier.spec import write_spec_files
from harness.clarifier.tui import ask_one, confirm_spec
from harness.clarifier.types import ConversationTurn
from harness.config import HarnessConfig, default_config_path, load_config, read_secrets, resolve_model, write_secret
from harness.db import init_db, table_names
from harness.gitbus.commits import build_commit_message
from harness.gitbus.manager import GitBus, GitError
from harness.gitbus.store import fetch_task, list_events, mark_in_sandbox, mark_ready
from harness.memory import backfill_clarifications, search_messages
from harness.jsonout import ProviderStatus, WorkerCommit, emit, emit_fail, emit_ok, fail, is_json, json_parser, tell
from harness.pr.cli import register_pr_commands
from harness.pr.manifest import build_manifest, write_manifest
from harness.pr.store import create_or_update_pr, fetch_pr, set_verdict
from harness.providers.gateway import build_gateway
from harness.reviewer.cli import register_review_commands
from harness.reviewer.engine import ReviewerEngine, default_hub
from harness.sandbox.install import InstallError, install_image
from harness.sandbox.probe import probe_machine
from harness.sandbox.runner import build_runner, detect_runtime, limits_from, resolve_backend
from harness.sandbox.worker import WorkerError, WorkerLoop, load_nodes_from_db
from harness.plugins_cli import register_plugin_commands
from harness.tools.cli import register_chat_command, register_mcp_commands, register_memory_commands, register_skill_commands, register_chats_commands, register_misc_commands


def _find_example_config() -> Path | None:
    # repo checkout first, then cwd, then frozen bundle, none in bare installs
    import sys

    candidates = [
        Path(__file__).resolve().parents[2] / "config.example.yaml",
        Path.cwd() / "config.example.yaml",
    ]
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        candidates.append(Path(meipass) / "config.example.yaml")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    try:
        import importlib.resources as resources

        bundled = resources.files("harness") / "config.example.yaml"
        if bundled.is_file():
            return Path(str(bundled))
    except (ImportError, TypeError):
        pass
    return None


def write_default_config(path: str | Path) -> Path:
    # minimal working config rendered from code defaults, no repo files needed
    import yaml

    from harness import gitprovision
    from harness.config import HarnessConfig

    data = HarnessConfig().model_dump()
    data["cloud"] = {"url": gitprovision.DEFAULT_SERVICE_URL}
    data["providers"] = [
        {
            "name": "local-ollama",
            "base_url": "http://localhost:11434",
            "protocol_type": "ollama",
            "api_key": "{env:OLLAMA_API_KEY}",
            "max_concurrency": 3,
            "is_active": True,
        }
    ]
    path = Path(path)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return path


def _cmd_init(args: argparse.Namespace) -> int:
    # copy example config and bootstrap sqlite, safe to rerun
    root = Path(args.root)
    config_path = Path(args.config) if args.config else default_config_path(root)
    if config_path.exists() and not args.force:
        tell(args, f"config already exists: {config_path} (use --force to overwrite)")
    else:
        example = _find_example_config()
        config_path.parent.mkdir(parents=True, exist_ok=True)
        if example is not None:
            shutil.copyfile(example, config_path)
        else:
            # frozen binary or bare pip install, render working defaults instead
            write_default_config(config_path)
        tell(args, f"wrote {config_path}")

    config = load_config(config_path)
    db_path = Path(args.db) if args.db else Path(root) / config.database.path
    init_db(db_path)
    tables = table_names(db_path)
    tell(args, f"db ready: {db_path} ({len(tables)} tables/views)")
    # harness state stays out of user diffs, otherwise every merge looks dirty
    gitignore = root / ".gitignore"
    try:
        existing = gitignore.read_text(encoding="utf-8") if gitignore.is_file() else ""
        if ".harness/" not in existing:
            with gitignore.open("a", encoding="utf-8") as handle:
                if existing and not existing.endswith("\n"):
                    handle.write("\n")
                handle.write(".harness/\n")
            tell(args, "gitignored .harness/")
    except OSError as exc:
        tell(args, f"gitignore skipped: {exc}")
    if is_json(args):
        emit_ok({"config": str(config_path), "db": str(db_path), "tables": len(tables)})
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    # check config, db, providers and docker, print human-readable report
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    if not config_path.is_file():
        return fail(args, f"no config at {config_path}, run `harness init` first", 2)
    config = load_config(config_path)
    tell(args, f"config ok: {config_path} ({len(config.providers)} providers)")

    db_path = Path(args.db) if args.db else Path(args.root) / config.database.path
    try:
        tables = table_names(db_path)
        tell(args, f"db ok: {db_path} ({len(tables)} tables/views)")
    except sqlite3.Error as exc:
        return fail(args, f"db broken: {exc}", 1)

    gateway = build_gateway(config, args.root)
    results = gateway.ping_all()
    providers = [ProviderStatus(name=name, alive=bool(alive)) for name, alive in results.items()]
    failed = any(not entry.alive for entry in providers)
    if not providers:
        tell(args, "no providers configured")
    for entry in providers:
        tell(args, f"provider {entry.name}: {'alive' if entry.alive else 'down'}")

    docker = shutil.which("docker") or shutil.which("podman")
    runtime = Path(docker).name if docker else None
    if docker:
        try:
            proc = subprocess.run([docker, "--version"], capture_output=True, text=True, timeout=5)
            tell(args, f"runtime ok: {proc.stdout.strip() or docker}")
        except (subprocess.SubprocessError, OSError) as exc:
            tell(args, f"runtime broken: {exc}")
    else:
        tell(args, "runtime missing: install docker or podman for sandbox week")
    from harness.sandbox.wasi import wasi_available

    wasi = wasi_available()
    active = runtime or ("wasi" if wasi else None)
    if wasi:
        tell(args, "runtime ok: built-in wasm sandbox (python only)")
    vm = probe_machine()
    tell(args, f"vm: best accelerator {vm.best} ({vm.speed})")
    for hint in vm.hints:
        tell(args, f"vm hint: {hint}")
    # mcp servers are reported but never fail doctor: an optional sidecar must not block the first task
    from harness.mcp.servers import probe_servers

    mcp_rows, mcp_warnings = probe_servers(project_root=Path(args.root))
    for warning in mcp_warnings:
        tell(args, f"mcp warning: {warning}")
    if not mcp_rows:
        tell(args, "mcp: no servers configured")
    for row in mcp_rows:
        detail = f", {row['tools']} tools" if row["tools"] is not None else ""
        tell(args, f"mcp {row['name']}: {row['state']}{detail}{' - ' + row['error'] if row['error'] else ''}")
    ok = not failed and active is not None
    if is_json(args):
        emit(
            {
                "ok": ok,
                "config": str(config_path),
                "db": str(db_path),
                "providers": [entry.model_dump() for entry in providers],
                "runtime": runtime,
                "sandbox": {"active": active, "docker": runtime, "wasi": wasi},
                "vm": probe_machine().model_dump(),
                "mcp": mcp_rows,
            }
        )
    return 0 if ok else 1


def _cmd_events(args: argparse.Namespace) -> int:
    """Show the redacted append-only execution timeline for one task."""
    root = Path(args.root).resolve()
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    config = load_config(config_path) if config_path.is_file() else HarnessConfig()
    db_path = Path(args.db) if args.db else root / config.database.path
    init_db(db_path)
    try:
        fetch_task(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc.args[0]) if exc.args else str(exc), 2)
    events = list_events(db_path, args.task, args.limit)
    if is_json(args):
        emit_ok({"events": events})
        return 0
    for event in events:
        node = f" [{event['node_id']}]" if event.get("node_id") else ""
        tell(args, f"{event['created_at']} {event['event_type']}{node} {event['payload']}")
    return 0


def _cmd_sandbox_probe(args: argparse.Namespace) -> int:
    """Report which VM accelerators this machine offers, no admin and no side effects."""
    result = probe_machine(Path(args.home).expanduser() if args.home else None)
    if is_json(args):
        emit_ok(result.model_dump())
        return 0
    tell(args, f"{result.os}/{result.arch}: best accelerator {result.best} ({result.speed})")
    tell(args, f"available: {', '.join(result.accelerators)}")
    tell(args, f"qemu: {result.qemu or 'not found (will be downloaded on first use)'}")
    for hint in result.hints:
        tell(args, f"hint: {hint}")
    return 0


def _cmd_sandbox_install(args: argparse.Namespace) -> int:
    """Download or unpack the guest image into the user dir; accepts a manifest url or an offline bundle."""
    try:
        target = install_image(
            args.source, Path(args.home).expanduser() if args.home else None, args.arch or None,
            progress=None if is_json(args) else lambda name, done, total: tell(args, f"{name}: {done}/{total or '?'}"),
        )
    except (InstallError, OSError, ValueError) as exc:
        return fail(args, f"install failed: {exc}", 1)
    if is_json(args):
        emit_ok({"image_dir": str(target)})
    else:
        tell(args, f"image installed: {target}")
    return 0


def _cmd_memory_search(args: argparse.Namespace) -> int:
    """Full-text search over stored dialog turns, imports old interviews first."""
    root = Path(args.root).resolve()
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    config = load_config(config_path) if config_path.is_file() else HarnessConfig()
    db_path = Path(args.db) if args.db else root / config.database.path
    init_db(db_path)
    backfill_clarifications(db_path)
    hits = [hit.model_dump() for hit in search_messages(db_path, args.query, task_id=args.task, limit=args.limit)]
    if is_json(args):
        emit_ok({"hits": hits})
        return 0
    for hit in hits:
        tell(args, f"#{hit['id']} {hit['created_at']} {hit['agent_role']}/{hit['role']}: {hit['snippet']}")
    return 0


def _cmd_stream(args: argparse.Namespace) -> int:
    """Print the task timeline as ui events (docs/UI_EVENTS.md), NDJSON under --json."""
    from harness import stream

    root = Path(args.root).resolve()
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    config = load_config(config_path) if config_path.is_file() else HarnessConfig()
    db_path = Path(args.db) if args.db else root / config.database.path
    init_db(db_path)
    try:
        fetch_task(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc.args[0]), 2)

    def emit_line(event: dict) -> None:
        if is_json(args):
            # one object per line, flushed so the desktop sees it while the worker runs
            print(json.dumps(event, ensure_ascii=False), flush=True)
        else:
            print(f"{event['seq']:>3} {event['type']} " + " ".join(
                f"{k}={v}" for k, v in event.items() if k not in {"v", "seq", "ts", "type"} and v not in (None, "", [])
            )[:160], flush=True)

    try:
        stream.follow(
            db_path,
            args.task,
            emit_line,
            only_new=bool(args.new),
            tail=bool(args.follow),
            timeout_s=float(args.timeout),
        )
    except KeyboardInterrupt:
        return 0
    return 0


def _config_file(args: argparse.Namespace) -> Path:
    return Path(args.config) if args.config else default_config_path(args.root)


def _read_raw_config(path: Path) -> dict:
    # raw yaml, placeholders untouched: what we write back must not contain expanded secrets
    import yaml

    if not path.is_file():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _cmd_provider_add(args: argparse.Namespace) -> int:
    """Save a provider; the key comes from stdin (never argv) into the owner-only secrets file."""
    import yaml

    root = Path(args.root).resolve()
    path = _config_file(args)
    key = ""
    if args.key_stdin:
        key = sys.stdin.readline().strip()
        if not key:
            return fail(args, "--key-stdin given but stdin was empty", 2)
    env_name = args.key_env or "".join(c if c.isalnum() else "_" for c in args.name).upper() + "_API_KEY"
    try:
        if key:
            write_secret(root, env_name, key)
    except ValueError as exc:
        return fail(args, str(exc), 2)
    refusal = models.check_url(args.base_url)
    if refusal:
        return fail(args, refusal, 2, reason="bad_url")
    data = _read_raw_config(path)
    previous = next((p for p in data.get("providers", []) if isinstance(p, dict) and p.get("name") == args.name), None)
    providers = [p for p in data.get("providers", []) if isinstance(p, dict) and p.get("name") != args.name]
    # adding a provider again without a key keeps the key it already had, instead of silently blanking it
    kept_key = (previous or {}).get("api_key", "") if not (key or args.key_env) else ""
    entry = {
        "name": args.name,
        "base_url": args.base_url,
        "protocol_type": args.protocol,
        "api_key": "{env:" + env_name + "}" if (key or args.key_env) else kept_key,
        "max_concurrency": int(args.max_concurrency),
        "is_active": True,
        "default_model": args.model,
    }
    if not args.keep_others:
        # the desktop wizard configures exactly one provider; extras stay switched off, not deleted
        for other in providers:
            other["is_active"] = False
    providers.append(entry)
    data["providers"] = providers
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    try:
        load_config(path)
    except Exception as exc:  # validation failure: say so, the file is already written but visibly wrong
        return fail(args, f"provider saved but config is invalid: {exc}", 1)
    tell(args, f"provider {args.name} saved to {path}" + (f", key in {SECRETS_HINT}" if key else ""))
    if is_json(args):
        emit_ok({"provider": args.name, "config": str(path), "key_saved": bool(key), "key_env": env_name})
    return 0


SECRETS_HINT = ".harness/secrets.env"


def _chatgpt_provider_entry(args: argparse.Namespace, model: str) -> tuple[Path, bool]:
    """Create or update the "chatgpt" provider entry after a sign-in; other providers keep their state."""
    import yaml

    path = _config_file(args)
    data = _read_raw_config(path)
    providers = [p for p in data.get("providers", []) if isinstance(p, dict)]
    old = next((p for p in providers if p.get("name") == CHATGPT_PROVIDER), None)
    entry = {
        "name": CHATGPT_PROVIDER,
        "base_url": CHATGPT_BASE_URL,
        "protocol_type": "chatgpt",
        "api_key": "",
        "max_concurrency": int((old or {}).get("max_concurrency") or 2),
        "is_active": True,
        "default_model": model or (old or {}).get("default_model", ""),
    }
    for keep in ("fallback", "context_window"):
        if old and old.get(keep):
            entry[keep] = old[keep]
    others = [p for p in providers if p.get("name") != CHATGPT_PROVIDER]
    # a new entry goes last so the current primary stays primary, --primary moves it to the front
    if args.primary:
        providers = [entry, *others]
    elif old is not None:
        providers = [entry if p.get("name") == CHATGPT_PROVIDER else p for p in providers]
    else:
        providers = [*others, entry]
    data["providers"] = providers
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    load_config(path)
    return path, old is None


CHATGPT_PROVIDER = "chatgpt"
CHATGPT_BASE_URL = "https://api.openai.com/v1"


def _cmd_chatgpt_login(args: argparse.Namespace) -> int:
    """Sign in with ChatGPT in the browser (loopback callback), then save the "chatgpt" provider."""
    from harness import chatgpt_auth

    store = chatgpt_auth.Store()
    try:
        acct, first = chatgpt_auth.login(
            store,
            port=args.port,
            open_browser=(lambda url: None) if args.no_browser else None,
            notify=lambda text: tell(args, text),
            timeout=args.timeout,
        )
    except chatgpt_auth.AuthError as exc:
        return fail(args, str(exc), 1, reason="auth_error")
    model = args.model or ""
    if not model:
        # first listed model as the default, best effort: a failure here does not undo the sign-in
        try:
            listed = chatgpt_auth.list_models(store.access_token())
            model = listed[0]["slug"] if listed else ""
        except (chatgpt_auth.AuthError, OSError, ValueError, KeyError, IndexError, httpx.HTTPError, chatgpt_auth.HTTPStatusError):
            model = ""
    try:
        path, created = _chatgpt_provider_entry(args, model)
    except Exception as exc:  # validation failure: the sign-in stays, the config is visibly wrong
        return fail(args, f"signed in, but the provider could not be saved: {exc}", 1, reason="config_error")
    plan = bool(acct.get("plan_usage"))
    tell(args, f"signed in as {acct.get('email') or 'unknown'}, provider {CHATGPT_PROVIDER} saved to {path}")
    if not plan:
        tell(args, "warning: this sign-in does not draw on the ChatGPT plan usage (scope was not granted)")
    if is_json(args):
        emit_ok({
            "provider": CHATGPT_PROVIDER, "email": acct.get("email"), "plan_usage": plan,
            "first_sign_in": first, "model": model, "config": str(path), "created": created,
        })
    return 0


def _cmd_chatgpt_logout(args: argparse.Namespace) -> int:
    """Revoke the refresh token and clear the saved tokens; the provider entry stays in the config."""
    from harness import chatgpt_auth

    revoked = chatgpt_auth.logout(chatgpt_auth.Store())
    tell(args, "signed out" + ("" if revoked else " (the revocation was not confirmed, the local tokens are cleared)"))
    if is_json(args):
        emit_ok({"signed_in": False, "revoked": revoked})
    return 0


def _cmd_chatgpt_status(args: argparse.Namespace) -> int:
    """Whether a ChatGPT sign-in is saved; never prints a token."""
    from harness import chatgpt_auth

    info = chatgpt_auth.status(chatgpt_auth.Store())
    if info["signed_in"]:
        tell(args, f"signed in as {info['email'] or 'unknown'}, plan usage {'yes' if info['plan_usage'] else 'no'}, access token valid for {info['expires_in_s']} s")
    else:
        tell(args, "not signed in, run: harness chatgpt login")
    if is_json(args):
        emit_ok(info)
    return 0


def _cmd_chatgpt_models(args: argparse.Namespace) -> int:
    """Models the signed-in account may use."""
    from harness import chatgpt_auth

    try:
        token = chatgpt_auth.Store().access_token()
        listed = chatgpt_auth.list_models(token)
    except chatgpt_auth.NeedLogin as exc:
        return fail(args, str(exc), 2, reason="not_signed_in")
    except chatgpt_auth.AuthError as exc:
        return fail(args, str(exc), 1, reason="auth_error")
    except (httpx.HTTPError, ValueError, chatgpt_auth.HTTPStatusError):
        return fail(args, "the model list could not be fetched", 1, reason="unreachable")
    for item in listed:
        tell(args, f"{item['slug']}  {item['name']}")
    if is_json(args):
        emit_ok({"models": listed})
    return 0


def _cmd_guest_login(args: argparse.Namespace) -> int:
    """Guest mode: get a token and quota from the service, save it and the provider. Nothing to type."""
    from harness import gitprovision, guest

    root = Path(args.root).resolve()
    cfg_path = _config_file(args)
    url = (args.url or "").strip()
    if not url:
        if not cfg_path.exists():
            # first run before any project exists: user_root has no config.yaml yet, use the built-in service address
            url = gitprovision.DEFAULT_SERVICE_URL
        else:
            try:
                url = load_config(cfg_path).cloud.url
            except Exception:
                url = ""
        # a config written without cloud.url must not switch the guest off
        url = url or gitprovision.DEFAULT_SERVICE_URL
    if not url:
        return fail(args, "cloud.url is not set: the IsoCode service address is unknown", 2, reason="no_service")
    try:
        granted = guest.register(url, guest.device_id())
    except guest.GuestError as exc:
        return fail(args, str(exc), 1, reason=exc.code or "guest_error")
    write_secret(root, guest.TOKEN_ENV, granted["token"])
    model = args.model or guest.first_model(url)
    add = argparse.Namespace(
        root=args.root, config=args.config, name=guest.PROVIDER_NAME, base_url=url.rstrip("/"), protocol="openai",
        model=model, key_env=guest.TOKEN_ENV, key_stdin=False, max_concurrency=2,
        keep_others=bool(args.fallback) or args.keep_others, json=False,
    )
    import contextlib

    # provider add chats on stdout; under --json stdout must carry exactly one envelope
    with contextlib.redirect_stdout(sys.stderr) if is_json(args) else contextlib.nullcontext():
        code = _cmd_provider_add(add)
    if code != 0:
        return code
    if args.fallback:
        # the guest provider hands over to this one when the service is down or the quota is gone
        import yaml

        path = _config_file(args)
        data = _read_raw_config(path)
        for entry in data.get("providers", []):
            if entry.get("name") == guest.PROVIDER_NAME:
                entry["fallback"] = args.fallback
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    view = {k: v for k, v in granted.items() if k != "token"}
    tell(args, f"guest connected: {view.get('remaining')} of {view.get('total')} tokens left, model {model or 'default'}")
    if is_json(args):
        emit_ok({"provider": guest.PROVIDER_NAME, "model": model, "quota": view})
    return 0


def _cmd_guest_status(args: argparse.Namespace) -> int:
    from harness import gitprovision, guest

    root = Path(args.root).resolve()
    token = read_secrets(root).get(guest.TOKEN_ENV, "")
    if not token:
        return fail(args, "not signed in as a guest, run: harness guest login", 2, reason="no_guest")
    try:
        cfg_path = _config_file(args)
        url = args.url or (cfg_path.exists() and load_config(cfg_path).cloud.url) or gitprovision.DEFAULT_SERVICE_URL
        if not url:
            url = next(p.base_url for p in load_config(cfg_path).providers if p.name == guest.PROVIDER_NAME)
        view = guest.quota(url, token)
    except (guest.GuestError, StopIteration) as exc:
        return fail(args, str(exc) or "service address unknown", 1, reason=getattr(exc, "code", "") or "guest_error")
    tell(args, f"{view['state']}: {view['remaining']} of {view['total']} tokens left")
    if is_json(args):
        emit_ok({"quota": view})
    return 0


# показывается, когда сервис говорит, что пароль временный
_TEMP_PASSWORD_HINT = (
    "warning: the password is temporary, change it first: "
    "harness account password --password-stdin"
)


class _AccountParser(argparse.ArgumentParser):
    # argparse цитирует неизвестные токены argv в своих сообщениях, пароль, набранный флагом,
    # не должен оттуда вылезти
    def __init__(self, *args, **kwargs):
        # без поиска по префиксу: --password никогда не сойдёт за --password-stdin
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(*args, **kwargs)

    def parse_known_args(self, args=None, namespace=None):
        # неизвестные токены останавливаются здесь, верхний парсер напечатал бы их
        namespace, extras = super().parse_known_args(args, namespace)
        if extras:
            self.exit(2, f"{self.prog}: unknown option, see --help\n")
        return namespace, []

    def error(self, message: str):
        # "ignored explicit argument 'x'" цитирует само значение, оставляем только факт
        if "ignored explicit argument" in message:
            message = "this option takes no value"
        # "invalid choice: 'x'" и "invalid int value: 'x'" тоже цитируют введённое значение
        message = re.sub(r"(invalid (?:choice|int value|float value))[^:]*: '[^']*'", r"\1", message)
        super().error(message)


def _make_account_flags() -> argparse.ArgumentParser:
    # флаги, общие для всех команд аккаунта, родительский парсер как json_parser
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--root", default=".", help="project root, secrets go to its .harness/")
    parser.add_argument("--config", default=None, help="config path override")
    parser.add_argument("--url", default="", help="service address, default cloud.url")
    parser.add_argument(
        "--insecure", action="store_true", help="allow plain http outside localhost"
    )
    return parser


def _resolve_service_url(args: argparse.Namespace) -> str:
    # сначала --url, потом cloud.url, потом адрес, с которым сохранён провайдер аккаунта
    from harness import account

    url = (args.url or "").strip()
    if url:
        return url
    try:
        config = load_config(_config_file(args))
    except Exception:  # конфига ещё нет, тогда адрес задаёт только флаг
        return ""
    if config.cloud.url:
        return config.cloud.url
    return next((p.base_url for p in config.providers if p.name == account.PROVIDER_NAME), "")


def _resolve_session(root: Path) -> str:
    # сохранённая сессия, пустая строка, если вход на этой машине не выполнен
    from harness import account

    return read_secrets(root).get(account.SESSION_ENV, "")


def _coerce_stdin_line() -> str:
    # одна строка из stdin, уходит только перевод строки, пробелы внутри пароля остаются
    return sys.stdin.readline().removesuffix("\n").removesuffix("\r")


def _account_url_ok(args: argparse.Namespace, url: str) -> int:
    # отказы по использованию до любого запроса, 0 если адрес подходит
    from harness import account

    try:
        account.check_url(url, args.insecure)
    except account.AccountError as exc:
        return fail(args, str(exc), 2, reason=exc.code)
    return 0


def _account_fail(args: argparse.Namespace, exc: Exception) -> int:
    # код сервера становится reason как есть, retry_after добавляется, если сервер его прислал
    retry = getattr(exc, "retry_after", None)
    extra = {} if retry is None else {"retry_after": retry}
    return fail(args, str(exc), 1, reason=getattr(exc, "code", ""), **extra)


def _save_account(args: argparse.Namespace, url: str, granted: dict) -> int:
    # шлюзовой токен становится провайдером аккаунта, сессия уходит в файл секретов для владельца
    import contextlib

    import yaml

    from harness import account, guest

    root = Path(args.root).resolve()
    write_secret(root, account.TOKEN_ENV, granted["gateway_token"])
    write_secret(root, account.SESSION_ENV, granted["session"])
    model = guest.first_model(url)
    add = argparse.Namespace(
        root=args.root, config=args.config, name=account.PROVIDER_NAME, base_url=url.rstrip("/"),
        protocol="openai", model=model, key_env=account.TOKEN_ENV, key_stdin=False,
        max_concurrency=2, keep_others=True, json=False,
    )
    # provider add пишет в stdout; под --json в stdout должен быть ровно один конверт
    with contextlib.redirect_stdout(sys.stderr) if is_json(args) else contextlib.nullcontext():
        code = _cmd_provider_add(add)
    if code != 0:
        return code
    # гостевой провайдер передаёт работу провайдеру аккаунта, как guest login --fallback
    path = _config_file(args)
    data = _read_raw_config(path)
    guests = [
        entry for entry in data.get("providers", [])
        if isinstance(entry, dict) and entry.get("name") == guest.PROVIDER_NAME
    ]
    if guests:
        for entry in guests:
            entry["fallback"] = account.PROVIDER_NAME
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return 0


def _account_enter(args: argparse.Namespace, register: bool) -> int:
    """Регистрация или вход: шлюзовой токен становится провайдером аккаунта, сессия секретом."""
    from harness import account

    url = _resolve_service_url(args)
    refused = _account_url_ok(args, url)
    if refused:
        return refused
    password = _coerce_stdin_line()
    if not password:
        return fail(args, "--password-stdin given but stdin was empty", 2, reason="no_password")
    try:
        if register:
            granted = account.register(url, args.login, password)
        else:
            granted = account.login(url, args.login, password)
    except account.AccountError as exc:
        return _account_fail(args, exc)
    code = _save_account(args, url, granted)
    if code:
        if is_json(args):
            emit_fail("the session is saved, the provider is not, see stderr", reason="provider_failed")
        return code
    must_change = bool(granted.get("must_change_password"))
    login_name, role = granted.get("login", args.login), granted.get("role", "")
    tell(args, f"signed in as {login_name} ({role}), provider {account.PROVIDER_NAME} saved")
    if must_change:
        tell(args, _TEMP_PASSWORD_HINT)
    if is_json(args):
        emit_ok({
            "login": login_name, "role": role, "must_change_password": must_change,
            "provider": account.PROVIDER_NAME,
        })
    return 0


def _cmd_account_register(args: argparse.Namespace) -> int:
    return _account_enter(args, register=True)


def _cmd_account_login(args: argparse.Namespace) -> int:
    return _account_enter(args, register=False)


def _cmd_account_logout(args: argparse.Namespace) -> int:
    """Закрыть сессию на сервере и забыть её здесь, даже если сервер недоступен."""
    from harness import account

    root = Path(args.root).resolve()
    session = _resolve_session(root)
    warning = ""
    if session:
        url = _resolve_service_url(args)
        try:
            account.check_url(url, args.insecure)
            account.logout(url, session)
        except account.AccountError as exc:
            # локальная сессия удаляется в любом случае, на сервере она истечёт сама
            warning = f"the service did not confirm the logout: {exc}"
    account.drop_secret(root, account.SESSION_ENV)
    data: dict = {"signed_out": True}
    if warning:
        data["warning"] = warning
    tell(args, "signed out" + (f", {warning}" if warning else ""))
    if is_json(args):
        emit_ok(data)
    return 0


def _cmd_account_whoami(args: argparse.Namespace) -> int:
    """Логин, роль, флаг временного пароля и квота сохранённой сессии."""
    from harness import account

    session = _resolve_session(Path(args.root).resolve())
    if not session:
        return fail(args, "not signed in, run: harness account login", 2, reason="no_session")
    url = _resolve_service_url(args)
    refused = _account_url_ok(args, url)
    if refused:
        return refused
    try:
        view = account.whoami(url, session)
    except account.AccountError as exc:
        return _account_fail(args, exc)
    quota = view.get("quota") or {}
    must_change = bool(view.get("must_change_password"))
    tell(
        args,
        f"{view.get('login')} ({view.get('role')}): "
        f"{quota.get('remaining')} of {quota.get('total')} tokens left",
    )
    if must_change:
        tell(args, _TEMP_PASSWORD_HINT)
    if is_json(args):
        emit_ok({
            "login": view.get("login"), "role": view.get("role"),
            "must_change_password": must_change, "quota": quota,
        })
    return 0


def _cmd_account_password(args: argparse.Namespace) -> int:
    """Смена пароля: старый на первой строке stdin, новый на второй. Эта сессия остаётся живой."""
    from harness import account

    session = _resolve_session(Path(args.root).resolve())
    if not session:
        return fail(args, "not signed in, run: harness account login", 2, reason="no_session")
    url = _resolve_service_url(args)
    refused = _account_url_ok(args, url)
    if refused:
        return refused
    old = _coerce_stdin_line()
    new = _coerce_stdin_line()
    if not old or not new:
        return fail(
            args, "stdin needs the old password on line one and the new one on line two", 2,
            reason="no_password",
        )
    try:
        account.change_password(url, session, old, new)
    except account.AccountError as exc:
        return _account_fail(args, exc)
    tell(args, "password changed, the other sessions of this account are signed out")
    if is_json(args):
        emit_ok({})
    return 0


# управляющие символы в тексте тикетов: их пишут посторонние люди, в терминале они опасны
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def _cell(value: object) -> str:
    # текст для вывода: управляющие символы заменяются пробелом, переводы строк остаются
    return _CONTROL.sub(" ", str(value))


def _usage_fail(args: argparse.Namespace, exc: Exception) -> int:
    # отказ до любого запроса: exit 2, reason из локальной проверки
    return fail(args, str(exc), 2, reason=getattr(exc, "code", "") or "bad_request")


def _run_signed(args: argparse.Namespace, run) -> int:
    # команды с сохранённой сессией: вход, адрес, один вызов run(url, session), отказ сервера
    from harness import account

    session = _resolve_session(Path(args.root).resolve())
    if not session:
        return fail(args, "not signed in, run: harness account login", 2, reason="no_session")
    url = _resolve_service_url(args)
    refused = _account_url_ok(args, url)
    if refused:
        return refused
    try:
        return run(url, session)
    except account.AccountError as exc:
        return _account_fail(args, exc)


def _ticket_line(ticket: dict) -> str:
    # строка списка: номер, тип, статус, время обновления, логин и заголовок
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(ticket.get("updated_at") or 0))
    return (
        f"#{ticket.get('id')}  {ticket.get('kind')}  {ticket.get('status')}  {when}  "
        f"{_cell(ticket.get('login') or '-')}  {_cell(ticket.get('title', ''))}"
    )


def _print_ticket(ticket: dict) -> None:
    # тикет целиком: шапка, контакт, текст и переписка по порядку
    print(_ticket_line(ticket))
    print(f"contact: {_cell(ticket.get('contact') or '-')}")
    print(_cell(ticket.get("body", "")))
    for comment in ticket.get("comments", []):
        print(f"  {_cell(comment.get('author'))}: {_cell(comment.get('body', ''))}")


def _user_line(user: dict) -> str:
    # строка пользователя: id целиком, чтобы его можно было передать в role или disable
    return (
        f"{user.get('id')}  {_cell(user.get('login'))}  {user.get('role')}  "
        f"disabled={user.get('disabled')}  must_change={user.get('must_change')}"
    )


def _cmd_ticket_submit(args: argparse.Namespace) -> int:
    """Баг-репорт, вопрос или сброс пароля. Без сессии уходит только сброс, анонимно."""
    from harness import account

    session = _resolve_session(Path(args.root).resolve())
    try:
        fields = account.make_ticket(
            kind=args.kind, title=args.title, text=args.body, meta_raw=args.meta_json,
            contact=args.contact, login=args.login, signed_in=bool(session),
        )
    except account.AccountError as exc:
        return _usage_fail(args, exc)
    url = _resolve_service_url(args)
    refused = _account_url_ok(args, url)
    if refused:
        return refused
    try:
        data = account.submit_ticket(url, session, fields)
    except account.AccountError as exc:
        return _account_fail(args, exc)
    # анонимный ответ приходит без тикета: шлюз не показывает, есть ли такой логин
    ticket = data.get("ticket") if isinstance(data.get("ticket"), dict) else None
    tell(args, f"ticket #{ticket.get('id')} sent" if ticket else "request sent, the admin will review it")
    if is_json(args):
        emit_ok({"ticket": ticket} if ticket else {})
    return 0


def _cmd_ticket_list(args: argparse.Namespace) -> int:
    """Свои тикеты, новые первыми."""
    from harness import account

    def run(url: str, session: str) -> int:
        tickets = account.ticket_list(url, session).get("tickets", [])
        if is_json(args):
            emit_ok({"tickets": tickets})
        else:
            for ticket in tickets:
                print(_ticket_line(ticket))
        return 0

    return _run_signed(args, run)


def _cmd_ticket_show(args: argparse.Namespace) -> int:
    """Один свой тикет с комментариями."""
    from harness import account

    try:
        ticket_id = account.coerce_int(args.id, 1, account.TICKET_ID_MAX, "ticket id")
    except account.AccountError as exc:
        return _usage_fail(args, exc)

    def run(url: str, session: str) -> int:
        ticket = account.ticket_show(url, session, ticket_id).get("ticket")
        if is_json(args):
            emit_ok({"ticket": ticket})
        else:
            _print_ticket(ticket)
        return 0

    return _run_signed(args, run)


def _cmd_ticket_comment(args: argparse.Namespace) -> int:
    """Комментарий владельца в свой тикет, который не закрыт."""
    from harness import account

    try:
        ticket_id = account.coerce_int(args.id, 1, account.TICKET_ID_MAX, "ticket id")
        body = account.coerce_comment(args.body)
    except account.AccountError as exc:
        return _usage_fail(args, exc)

    def run(url: str, session: str) -> int:
        comment = account.ticket_comment(url, session, ticket_id, body).get("comment")
        tell(args, f"comment added to ticket #{ticket_id}")
        if is_json(args):
            emit_ok({"comment": comment})
        return 0

    return _run_signed(args, run)


def _cmd_admin_users(args: argparse.Namespace) -> int:
    """Все аккаунты с ролями и флагами."""
    from harness import account

    def run(url: str, session: str) -> int:
        users = account.admin_users(url, session)
        if is_json(args):
            emit_ok({"users": users})
        else:
            for user in users:
                print(_user_line(user))
        return 0

    return _run_signed(args, run)


def _cmd_admin_role(args: argparse.Namespace) -> int:
    """Роль user или admin. Последнего админа шлюз не понизит."""
    from harness import account

    try:
        user_id = account.coerce_user_id(args.id)
        role = account.coerce_choice(args.role, account.ROLES, "role")
    except account.AccountError as exc:
        return _usage_fail(args, exc)

    def run(url: str, session: str) -> int:
        account.admin_set_role(url, session, user_id, role)
        tell(args, f"role of {user_id} is now {role}")
        if is_json(args):
            emit_ok({})
        return 0

    return _run_signed(args, run)


def _cmd_admin_disable(args: argparse.Namespace) -> int:
    """Блокировка аккаунта, с --enable блокировка снимается."""
    from harness import account

    try:
        user_id = account.coerce_user_id(args.id)
    except account.AccountError as exc:
        return _usage_fail(args, exc)

    def run(url: str, session: str) -> int:
        account.admin_set_disabled(url, session, user_id, not args.enable)
        tell(args, f"{user_id} {'enabled' if args.enable else 'disabled'}")
        if is_json(args):
            emit_ok({})
        return 0

    return _run_signed(args, run)


def _cmd_admin_reset_password(args: argparse.Namespace) -> int:
    """Временный пароль: виден один раз, в файлы и журнал не пишется."""
    from harness import account

    try:
        user_id = account.coerce_user_id(args.id)
    except account.AccountError as exc:
        return _usage_fail(args, exc)
    warning = (
        "warning: the temp password is shown only now and is not saved anywhere, "
        "hand it over yourself, the user must change it before anything else"
    )

    def run(url: str, session: str) -> int:
        temp = account.admin_reset_password(url, session, user_id)
        if is_json(args):
            # предупреждение уходит на stderr, сам пароль только в конверте на stdout
            tell(args, warning)
            emit_ok({"temp_password": temp})
        else:
            print(f"temp password: {temp}")
            print(warning)
        return 0

    return _run_signed(args, run)


def _cmd_admin_tickets(args: argparse.Namespace) -> int:
    """Тикеты всех пользователей с фильтрами и счётчиками по статусам."""
    from harness import account

    try:
        query = account.make_ticket_filter(args.status, args.kind, args.limit, args.offset)
    except account.AccountError as exc:
        return _usage_fail(args, exc)

    def run(url: str, session: str) -> int:
        data = account.admin_tickets(url, session, query)
        tickets, counts = data.get("tickets", []), data.get("counts", {})
        if is_json(args):
            emit_ok({"tickets": tickets, "counts": counts})
        else:
            print("  ".join(f"{name} {n}" for name, n in counts.items()))
            for ticket in tickets:
                print(_ticket_line(ticket))
        return 0

    return _run_signed(args, run)


def _cmd_admin_ticket(args: argparse.Namespace) -> int:
    """Любой тикет с комментариями."""
    from harness import account

    try:
        ticket_id = account.coerce_int(args.id, 1, account.TICKET_ID_MAX, "ticket id")
    except account.AccountError as exc:
        return _usage_fail(args, exc)

    def run(url: str, session: str) -> int:
        ticket = account.admin_ticket(url, session, ticket_id).get("ticket")
        if is_json(args):
            emit_ok({"ticket": ticket})
        else:
            _print_ticket(ticket)
        return 0

    return _run_signed(args, run)


def _cmd_admin_ticket_comment(args: argparse.Namespace) -> int:
    """Ответ админа в любой тикет, в том числе закрытый."""
    from harness import account

    try:
        ticket_id = account.coerce_int(args.id, 1, account.TICKET_ID_MAX, "ticket id")
        body = account.coerce_comment(args.body)
    except account.AccountError as exc:
        return _usage_fail(args, exc)

    def run(url: str, session: str) -> int:
        comment = account.admin_ticket_comment(url, session, ticket_id, body).get("comment")
        tell(args, f"comment added to ticket #{ticket_id}")
        if is_json(args):
            emit_ok({"comment": comment})
        return 0

    return _run_signed(args, run)


def _cmd_admin_ticket_status(args: argparse.Namespace) -> int:
    """Смена статуса тикета. При closed шлюз записывает, какой админ его закрыл."""
    from harness import account

    try:
        ticket_id = account.coerce_int(args.id, 1, account.TICKET_ID_MAX, "ticket id")
        status = account.coerce_choice(args.status, account.TICKET_STATUSES, "status")
    except account.AccountError as exc:
        return _usage_fail(args, exc)

    def run(url: str, session: str) -> int:
        account.admin_ticket_status(url, session, ticket_id, status)
        tell(args, f"ticket #{ticket_id} is now {status}")
        if is_json(args):
            emit_ok({})
        return 0

    return _run_signed(args, run)


def _cmd_provider_list(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    path = _config_file(args)
    config = load_config(path) if path.is_file() else HarnessConfig()
    stored = read_secrets(root)
    from harness import chatgpt_auth

    chatgpt_signed_in = chatgpt_auth.Store().has_login()
    rows = [
        {
            "name": p.name,
            "base_url": p.base_url,
            "protocol_type": p.protocol_type,
            "is_active": p.is_active,
            "default_model": p.default_model,
            "max_concurrency": p.max_concurrency,
            "fallback": p.fallback,
            # a chatgpt provider has no key, its credential is the sign-in
            "has_key": bool(p.api_key) or (p.protocol_type == "chatgpt" and chatgpt_signed_in),
            "key_in_file": any(name in stored for name in _env_names(path, p.name)),
        }
        for p in config.providers
    ]
    for row in rows:
        tell(args, f"{row['name']}: {row['base_url']} ({row['protocol_type']}) model={row['default_model'] or '-'} key={'yes' if row['has_key'] else 'no'}")
    if is_json(args):
        emit_ok({"providers": rows})  # keys themselves never leave the core
    return 0


def _models_fail(args: argparse.Namespace, exc: models.ModelsError, code: int = 2) -> int:
    # отказ модуля models: reason из кода, текст уже без введённых значений и ключей
    return fail(args, exc.message, code, reason=exc.code)


def _cmd_models_list(args: argparse.Namespace) -> int:
    """Models per provider, probed in parallel under --timeout; a dead or hung provider only fills its own row."""
    try:
        config = models.load_for_cli(_config_file(args))
    except models.ModelsError as exc:
        return _models_fail(args, exc)
    if args.provider:
        # один провайдер берём даже неактивный, для проверки перед включением
        chosen = [p for p in config.providers if p.name == args.provider]
        if not chosen:
            return fail(args, f"no provider named {args.provider!r} in config", 2, reason="unknown_provider")
    else:
        chosen = config.active_providers()
    if not 0 < args.timeout <= 120:
        return fail(args, "--timeout must be above 0 and at most 120 seconds", 2, reason="bad_request")
    rows = models.list_rows(config, chosen, args.timeout)
    for row in rows:
        # человеку: одна строка на провайдера, подсказки и отказы видны сразу
        head = f"{row['name']} ({row['protocol']}){' primary' if row['primary'] else ''}"
        if row["source"] == "none":
            tail = f"{row['reason']}: {row['error']}"
        else:
            tail = f"{row['source']}, {len(row['models'])} models"
        tell(args, f"{head}: {tail}")
    if is_json(args):
        emit_ok({"providers": rows})
    return 0


def _cmd_models_pull(args: argparse.Namespace) -> int:
    """Pull an ollama model with progress; under --json stdout is ndjson and its last line is the envelope."""
    if not models.PULL_NAME.fullmatch(args.model):
        return fail(args, "model name: 1 to 128 chars of letters, digits and . _ : / -", 2, reason="bad_request")
    try:
        config = models.load_for_cli(_config_file(args))
    except models.ModelsError as exc:
        return _models_fail(args, exc)
    provider = next((p for p in config.providers if p.name == args.provider), None)
    if provider is None:
        return fail(args, f"no provider named {args.provider!r} in config", 2, reason="unknown_provider")
    if provider.protocol_type != "ollama":
        return fail(args, "pull works only for ollama providers", 2, reason="unsupported")
    refusal = models.check_url(provider.base_url)
    if refusal:
        return fail(args, refusal, 2, reason="bad_url")

    def on_event(event: dict) -> None:
        # json: строка ndjson на stdout; текст: строка для человека, тоже на stdout
        if is_json(args):
            print(json.dumps(event, ensure_ascii=False), flush=True)
        else:
            print(f"{event['status']} {event['completed']}/{event['total']}", flush=True)

    result = models.pull_model(provider.base_url, args.model, on_event)
    if not result["ok"]:
        return fail(args, result["error"], 1, reason=result["reason"])
    if is_json(args):
        emit_ok({"model": args.model})
    else:
        print(f"pulled {args.model}")
    return 0


def _cmd_provider_test(args: argparse.Namespace) -> int:
    """Check a provider without saving anything: by saved name, or by address with the key on stdin."""
    if bool(args.name) == bool(args.base_url):
        return fail(args, "give either --name or --base-url", 2, reason="bad_request")
    if args.name:
        if args.protocol or args.key_stdin:
            return fail(args, "--name uses the saved settings, drop --protocol and --key-stdin", 2, reason="bad_request")
        try:
            config = models.load_for_cli(_config_file(args))
        except models.ModelsError as exc:
            return _models_fail(args, exc)
        saved = next((p for p in config.providers if p.name == args.name), None)
        if saved is None:
            return fail(args, f"no provider named {args.name!r} in config", 2, reason="unknown_provider")
        name, protocol, base_url, api_key = saved.name, saved.protocol_type, saved.base_url, saved.api_key
        model = args.model or saved.default_model
    else:
        if not args.protocol:
            return fail(args, "--protocol is needed with --base-url", 2, reason="bad_request")
        api_key = ""
        if args.key_stdin:
            # ключ только из stdin, в argv он не попадает
            api_key = sys.stdin.readline().strip()
            if not api_key:
                return fail(args, "--key-stdin given but stdin was empty", 2, reason="bad_request")
        name, protocol, base_url, model = "test", args.protocol, args.base_url.strip(), args.model
    result = models.provider_test(protocol, base_url, api_key, name, model, probe=args.probe)
    if not result["ok"]:
        # bad_url это ошибка использования (код 2), остальные отказы провайдера (код 1)
        code = 2 if result["reason"] == "bad_url" else 1
        return fail(args, result["error"], code, reason=result["reason"])
    tell(args, f"reachable, {result['source']}, {result['models_count']} models")
    if "probe" in result:
        verdict = "ok" if result["probe"]["ok"] else f"failed: {result['probe']['error']}"
        tell(args, f"probe {verdict}")
    if is_json(args):
        emit(result)
    return 0


def _cmd_provider_set(args: argparse.Namespace) -> int:
    """Change only the given fields of a saved provider; the config is checked before the old file is replaced."""
    import os

    import yaml

    root = Path(args.root).resolve()
    path = _config_file(args)
    key = ""
    if args.key_stdin:
        key = sys.stdin.readline().strip()
        if not key:
            return fail(args, "--key-stdin given but stdin was empty", 2, reason="bad_request")
    try:
        data = _read_raw_config(path)
    except yaml.YAMLError:
        return fail(args, "config.yaml is not valid yaml, fix it by hand", 2, reason="bad_config")
    providers = data.get("providers") or []
    try:
        env_name = models.edit_provider(
            providers, args.name, model=args.model, active=args.active, primary=args.primary,
            max_concurrency=args.max_concurrency, fallback=args.fallback, no_fallback=args.no_fallback,
            base_url=args.base_url, key=bool(key),
        )
        data["providers"] = providers
        tmp, config = models.stage_config(path, data)
    except models.ModelsError as exc:
        return _models_fail(args, exc)
    try:
        # секрет пишется после проверки конфига: при отказе старый ключ остаётся на месте
        if key:
            write_secret(root, env_name, key)
        os.replace(tmp, path)
    except (OSError, ValueError) as exc:
        return fail(args, f"provider not saved: {exc}", 1, reason="write_failed")
    finally:
        tmp.unlink(missing_ok=True)
    entry = next(p for p in config.providers if p.name == args.name)
    first_active = next((p.name for p in config.providers if p.is_active), "")
    view = {
        "name": args.name,
        "is_active": entry.is_active,
        "primary": first_active == args.name,
        "default_model": entry.default_model,
        "max_concurrency": entry.max_concurrency,
        "fallback": entry.fallback,
        "key_saved": bool(key),
    }
    tell(args, f"provider {args.name} saved" + (f", key in {SECRETS_HINT}" if key else ""))
    if is_json(args):
        emit_ok(view)
    return 0


def _cmd_provider_remove(args: argparse.Namespace) -> int:
    """Delete a provider: fallbacks pointing to it are cleared, a key only this provider used is deleted."""
    import os

    import yaml

    from harness import account

    root = Path(args.root).resolve()
    path = _config_file(args)
    try:
        data = _read_raw_config(path)
    except yaml.YAMLError:
        return fail(args, "config.yaml is not valid yaml, fix it by hand", 2, reason="bad_config")
    providers = data.get("providers") or []
    try:
        removed, cleared = models.remove_provider(providers, args.name)
        orphans = models.unused_env_refs(providers, removed)
        data["providers"] = providers
        tmp, config = models.stage_config(path, data)
    except models.ModelsError as exc:
        return _models_fail(args, exc)
    try:
        os.replace(tmp, path)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        return fail(args, f"provider not removed: {exc}", 1, reason="write_failed")
    # секреты стираем после замены конфига: лишний секрет безвреден, а потерянный ключ нет
    for ref in orphans:
        try:
            account.drop_secret(root, ref)
        except OSError as exc:
            tell(args, f"secret {ref} not removed: {exc}")
    tell(args, f"provider {args.name} removed")
    if is_json(args):
        emit_ok({"removed": args.name, "fallbacks_cleared": cleared, "active_left": len(config.active_providers())})
    return 0


def _env_names(path: Path, provider: str) -> list[str]:
    import re

    for entry in _read_raw_config(path).get("providers", []):
        if isinstance(entry, dict) and entry.get("name") == provider:
            return re.findall(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}", str(entry.get("api_key", "")))
    return []


def _cmd_preflight(args: argparse.Namespace) -> int:
    """Check the machine before the first task: platform, git, disk, files, sandbox, network, clock."""
    from harness.preflight import run_preflight, summarize

    rows = run_preflight(
        Path(args.root).resolve(),
        Path(args.config) if args.config else None,
        offline=bool(args.offline),
        timeout_s=float(args.timeout),
        scope=args.scope,
    )
    report = summarize(rows)
    marks = {"ok": "ok  ", "info": "info", "warn": "warn", "fail": "FAIL"}
    for row in rows:
        tell(args, f"{marks.get(row.status, row.status)} {row.title}: {row.detail}" + (f"  -> {row.hint}" if row.hint and row.status in ("warn", "fail") else ""))
    if is_json(args):
        emit({k: v for k, v in report.items()})
    return 0 if report["ok"] else 1


def _git_service_url(args: argparse.Namespace) -> str:
    from harness import gitprovision

    if getattr(args, "url", None):
        return args.url
    config_path = Path(args.config) if getattr(args, "config", None) else default_config_path(getattr(args, "root", "."))
    try:
        config = load_config(config_path) if config_path.is_file() else HarnessConfig()
    except Exception:  # a broken config must not stop the download of the tool that fixes the machine
        config = HarnessConfig()
    return config.cloud.url or gitprovision.DEFAULT_SERVICE_URL


def _cmd_git_status(args: argparse.Namespace) -> int:
    """Where git comes from, its version and the identity commits would use."""
    from harness import gitident, gitprovision

    found = gitprovision.find_git()
    data: dict = {"found": found is not None, "source": found.source if found else "none", "path": found.path if found else "",
                  "version": "", "supported": gitprovision.is_supported(), "identity": {"name": "", "email": "", "set": False}}
    if found:
        data["version"] = gitprovision.git_version(found.path)
        try:
            ident = gitident.show(None)
            data["identity"] = {"name": ident["name"], "email": ident["email"], "set": ident["set"]}
        except gitident.IdentityError:
            pass
    if is_json(args):
        emit_ok(data)
    else:
        print(f"git: {data['path'] or 'не найден'} ({data['source']}) {data['version']}")
    return 0


def _cmd_git_install(args: argparse.Namespace) -> int:
    """Fetch portable git from the gateway. Under --json: ndjson progress lines, then the usual envelope."""
    from harness import gitprovision

    last = {"t": 0.0, "stage": ""}

    def progress(done: int, total: int, stage: str) -> None:
        # throttled: a fast link would otherwise print thousands of lines; stage changes and the end always pass
        now = time.monotonic()
        if now - last["t"] < 0.1 and stage == last["stage"] and done < total:
            return
        last["t"], last["stage"] = now, stage
        if is_json(args):
            print(json.dumps({"event": "progress", "stage": stage, "done": done, "total": total}), flush=True)
        else:
            print(f"\r{stage}: {done // 1024} / {total // 1024} КБ", end="", flush=True, file=sys.stderr)

    try:
        exe = gitprovision.install(_git_service_url(args), progress)
    except gitprovision.GitProvisionError as exc:
        return fail(args, str(exc), 1)
    gitprovision.activate_portable()
    version = gitprovision.git_version(str(exe))
    if is_json(args):
        emit_ok({"path": str(exe), "version": version})
    else:
        print(f"\nустановлено: {exe} {version}")
    return 0


def _cmd_git_identity_set(args: argparse.Namespace) -> int:
    from harness import gitident

    try:
        result = gitident.set_identity(args.name, args.email, args.scope, args.root if args.scope == "repo" else None)
    except gitident.IdentityError as exc:
        return fail(args, str(exc), 1)
    if is_json(args):
        emit_ok(result)
    else:
        print(f"сохранено: {result['name']} <{result['email']}>")
    return 0


def _cmd_git_identity_show(args: argparse.Namespace) -> int:
    from harness import gitident

    try:
        result = gitident.show(args.root)
    except gitident.IdentityError as exc:
        return fail(args, str(exc), 1)
    if is_json(args):
        emit_ok(result)
    else:
        print(f"{result['name'] or '-'} <{result['email'] or '-'}>")
    return 0


def _project_step_sink(args: argparse.Namespace):
    # ndjson progress lines before the closing envelope, the same convention as `git install`
    def sink(step: str, ok: bool) -> None:
        if is_json(args):
            print(json.dumps({"event": "step", "step": step, "ok": ok}), flush=True)
        else:
            print(f"{step}: {'ok' if ok else 'fail'}", file=sys.stderr)

    return sink


def _project_run(args: argparse.Namespace, action) -> int:
    # one place for the expected failures of every `project` command: message, code and the hints the dialog needs
    from harness.projects import ProjectError

    try:
        data = action()
    except ProjectError as exc:
        if is_json(args):
            emit_fail(exc.message, code=exc.code, **exc.extra)
        else:
            print(exc.message)
        return 1
    if is_json(args):
        emit_ok(data)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


def _cmd_project_list(args: argparse.Namespace) -> int:
    from harness import projects

    return _project_run(args, projects.list_projects)


def _cmd_project_suggest(args: argparse.Namespace) -> int:
    from harness import projects

    return _project_run(args, lambda: projects.suggest(args.name))


def _cmd_project_probe(args: argparse.Namespace) -> int:
    from harness import projects

    return _project_run(args, lambda: projects.probe(args.path))


def _cmd_project_create(args: argparse.Namespace) -> int:
    from harness import projects

    sink = _project_step_sink(args)
    return _project_run(args, lambda: {"project": projects.create(args.name, args.path, not args.no_git, sink)})


def _cmd_project_open(args: argparse.Namespace) -> int:
    from harness import projects

    sink = _project_step_sink(args)
    return _project_run(args, lambda: {"project": projects.open_project(args.path, args.id, args.name, sink)})


def _cmd_project_forget(args: argparse.Namespace) -> int:
    from harness import projects

    return _project_run(args, lambda: {"project": projects.forget(args.id)})


def _cmd_project_relocate(args: argparse.Namespace) -> int:
    from harness import projects

    return _project_run(args, lambda: {"project": projects.relocate(args.id, args.path)})


def _cmd_task_show(args: argparse.Namespace) -> int:
    """Return the small public task snapshot used by the desktop board."""
    root = Path(args.root).resolve()
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    config = load_config(config_path) if config_path.is_file() else HarnessConfig()
    db_path = Path(args.db) if args.db else root / config.database.path
    init_db(db_path)
    try:
        task = fetch_task(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc.args[0]) if exc.args else str(exc), 2)
    try:
        pr = fetch_pr(db_path, args.task)
    except KeyError:
        pr = {}
    snapshot = {
        "id": str(task["id"]),
        "title": str(task["title"]),
        "status": str(task["status"]),
        "branch_name": str(task["branch_name"]),
        "worktree_path": task.get("worktree_path"),
        "created_at": task.get("created_at"),
        "completed_at": task.get("completed_at"),
        "reviewer_verdict": pr.get("reviewer_verdict"),
        "merged_at": pr.get("merged_at"),
    }
    if is_json(args):
        emit_ok({"task": snapshot})
        return 0
    tell(args, f"{snapshot['id']} · {snapshot['status']} · {snapshot['title']}")
    tell(args, f"branch: {snapshot['branch_name']}")
    if snapshot["reviewer_verdict"]:
        tell(args, f"verdict: {snapshot['reviewer_verdict']}")
    return 0


def _cmd_clarify(args: argparse.Namespace) -> int:
    # stepwise interview loop, persists every turn, ends with SPEC.md + task graph
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    if not config_path.is_file():
        return fail(args, f"no config at {config_path}, run `harness init` first", 2)
    config = load_config(config_path)
    db_path = Path(args.db) if args.db else Path(args.root) / config.database.path
    init_db(db_path)

    if is_json(args) and not args.title:
        # sidecar never prompts, missing title falls back instead of reading stdin
        args.title = "untitled"
    title = args.title or input("project title: ").strip() or "untitled"
    goal = args.goal or title
    max_steps = int(args.max_steps)

    gateway = None
    provider_name = args.provider or ""
    if not args.offline:
        active = config.active_providers()
        if not active and not provider_name:
            tell(args, "no active providers, falling back to offline questions")
            args.offline = True
        else:
            provider_name = provider_name or active[0].name
            gateway = build_gateway(config, args.root)

    engine = ClarifierEngine(
        gateway=gateway,  # type: ignore[arg-type]
        provider_name=provider_name,
        model=resolve_model(config, provider_name, args.model),
        max_steps=max_steps,
        offline=bool(args.offline),
    )
    scripted = [a.strip() for a in (args.answers or "").split(";")] if args.answers else []
    # json mode never prompts, empty answers just mean zero steps
    scripted_mode = bool(args.answers) or is_json(args)

    task_id, branch = create_task(str(db_path), title)
    tell(args, f"task {task_id} ({branch}), goal: {goal}")
    turns: list[ConversationTurn] = []
    for _ in range(max_steps):
        question = engine.next_question(goal, turns)
        if question is None:
            break
        save_question(str(db_path), task_id, question.step_index, question.question_text, question.reasoning, question.options)
        if scripted_mode:
            # ci run, never prompt, stop cleanly when answers run out
            if not scripted:
                break
            answer = scripted.pop(0)
            tell(args, f"[step {question.step_index}] {question.question_text} -> {answer}")
        else:
            answer = ask_one(question)
        if not answer:
            tell(args, "empty answer, stopping interview")
            save_answer(str(db_path), task_id, question.step_index, "")
            break
        save_answer(str(db_path), task_id, question.step_index, answer)
        turns.append(
            ConversationTurn(
                step_index=question.step_index,
                question_text=question.question_text,
                reasoning=question.reasoning,
                options=question.options,
                answer_text=answer,
            )
        )

    history = load_history(str(db_path), task_id) or turns
    spec = engine.build_spec(title, goal, history)
    if not args.yes and not scripted_mode and not confirm_spec(spec.spec_markdown):
        tell(args, "spec rejected, answers kept in db, rerun to continue")
        return 1
    out_dir = Path(args.root) / ".harness" / "tasks" / task_id
    spec_path, tree_path = write_spec_files(out_dir, spec)
    finish_task(str(db_path), task_id, spec)
    tell(args, f"spec ready: {spec_path}")
    tell(args, f"tasks ready: {tree_path} ({len(spec.task_tree)} nodes)")
    if is_json(args):
        emit_ok(
            {
                "task_id": task_id,
                "branch": branch,
                "spec_path": str(spec_path),
                "tree_path": str(tree_path),
                "nodes": len(spec.task_tree),
                "steps": len(history),
            }
        )
    return 0


def _repo_or_error(root: Path, args: argparse.Namespace) -> GitBus | None:
    # single gate so every git command fails with the same hint
    bus = GitBus(root)
    if not bus.is_repo():
        fail(args, f"not a git repo: {root}", 2)
        return None
    return bus


def _db_for(root: Path, args: argparse.Namespace, config) -> Path:
    # honor --db override, otherwise the configured relative path
    return Path(args.db) if args.db else root / config.database.path


def _cmd_gitbus_checkout(args: argparse.Namespace) -> int:
    # create branch + worktree for a task, flip it to IN_SANDBOX
    root = Path(args.root).resolve()
    bus = _repo_or_error(root, args)
    if bus is None:
        return 2
    config = load_config(Path(args.config) if args.config else default_config_path(args.root))
    db_path = _db_for(root, args, config)
    try:
        task = fetch_task(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc.args[0]) if exc.args else str(exc), 2)
    branch = str(task["branch_name"])
    base = config.project.default_branch
    try:
        if not bus.branch_exists(base):
            base = "HEAD"
        bus.create_branch(branch, base)
    except GitError as exc:
        return fail(args, str(exc), 1)
    worktree = root / config.sandbox.worktrees_dir / args.task
    try:
        # reuse when a previous checkout left the tree behind
        listed = [entry.get("worktree", "") for entry in bus.worktree_list()]
        if str(worktree) not in listed and not worktree.exists():
            bus.worktree_add(worktree, branch)
    except GitError as exc:
        return fail(args, str(exc), 1)
    mark_in_sandbox(db_path, args.task, str(worktree))
    tell(args, f"checked out {branch} at {worktree}")
    if is_json(args):
        emit_ok({"branch": branch, "worktree": str(worktree)})
    return 0


def _cmd_gitbus_commit(args: argparse.Namespace) -> int:
    # stage everything in the worktree and cut one atomic commit
    root = Path(args.root).resolve()
    bus = _repo_or_error(root, args)
    if bus is None:
        return 2
    config = load_config(Path(args.config) if args.config else default_config_path(args.root))
    db_path = _db_for(root, args, config)
    try:
        task = fetch_task(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc.args[0]) if exc.args else str(exc), 2)
    if not task["worktree_path"]:
        return fail(args, "no worktree, run `harness gitbus checkout` first", 2)
    worktree = Path(str(task["worktree_path"]))
    message = build_commit_message(args.message, agent=args.agent, task_id=args.task)
    try:
        bus.add_all(worktree)
        if not bus.status_short(worktree):
            tell(args, "worktree clean, nothing to commit")
            if is_json(args):
                emit_ok({"sha": None, "clean": True})
            return 0
        sha = bus.commit(worktree, message)
    except GitError as exc:
        return fail(args, str(exc), 1)
    tell(args, f"committed {sha[:8]}")
    if is_json(args):
        emit_ok({"sha": sha})
    return 0


def _cmd_gitbus_remove(args: argparse.Namespace) -> int:
    # drop the worktree entry, task returns to the ready queue
    root = Path(args.root).resolve()
    bus = _repo_or_error(root, args)
    if bus is None:
        return 2
    config = load_config(Path(args.config) if args.config else default_config_path(args.root))
    db_path = _db_for(root, args, config)
    try:
        task = fetch_task(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc.args[0]) if exc.args else str(exc), 2)
    if not task["worktree_path"]:
        tell(args, "no worktree attached")
        if is_json(args):
            emit_ok({})
        return 0
    try:
        bus.worktree_remove(task["worktree_path"], force=args.force)
    except GitError as exc:
        return fail(args, str(exc), 1)
    mark_ready(db_path, args.task)
    tell(args, f"removed worktree for {args.task}")
    if is_json(args):
        emit_ok({})
    return 0


def _cmd_sandbox_exec(args: argparse.Namespace) -> int:
    # one-shot command inside the sandbox, backend from config unless overridden
    root = Path(args.root).resolve()
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    # a one-off command needs no initialized project, defaults are enough
    config = load_config(config_path) if config_path.is_file() else HarnessConfig()
    db_path = _db_for(root, args, config)
    if args.task:
        try:
            task = fetch_task(db_path, args.task)
        except KeyError as exc:
            return fail(args, str(exc.args[0]) if exc.args else str(exc), 2)
        if not task["worktree_path"]:
            return fail(args, "no worktree, run `harness gitbus checkout` first", 2)
        workdir = Path(str(task["worktree_path"]))
    else:
        workdir = Path(args.path).resolve() if args.path else root
    cmd = [c for c in (args.cmd or []) if c != "--"]
    if not cmd:
        return fail(args, "nothing to run, pass a command after --", 2)
    backend = args.backend or config.sandbox.backend
    try:
        resolved = resolve_backend(backend)
    except RuntimeError as exc:
        return fail(args, str(exc), 2)
    if resolved == "local":
        tell(args, "warn: local fallback, no container isolation (install docker for zero-trust)")
    runner = build_runner(resolved, workdir, image=config.sandbox.image, network=config.sandbox.network, limits=limits_from(config))
    try:
        runner.start()
        result = runner.exec(cmd, timeout_s=args.timeout)
    except (RuntimeError, GitError, subprocess.SubprocessError) as exc:
        return fail(args, f"sandbox failed: {exc}", 1)
    finally:
        try:
            runner.stop()
        except Exception:
            pass
    if is_json(args):
        # command failure is data, ok stays true, exit_code carries it
        emit_ok(result.model_dump(include={"exit_code", "stdout", "stderr", "duration_ms"}))
        return 0
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    print(f"exit={result.exit_code} in {result.duration_ms}ms")
    return 0 if result.ok else 1


def _sandbox_image_context(args: argparse.Namespace):
    root = Path(args.root).resolve()
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    config = load_config(config_path) if config_path.is_file() else HarnessConfig()
    # images are only for container runtimes; the built-in sandbox needs none
    return config.sandbox, detect_runtime() or None


def _cmd_sandbox_limits(args: argparse.Namespace) -> int:
    """Show or change the resource caps of the sandbox (cpus, memory, processes, pip in the built-in sandbox)."""
    import yaml

    from harness.config import SandboxConfig

    path = _config_file(args)
    data = _read_raw_config(path)
    section = dict(data.get("sandbox") or {})
    changes = {
        "cpus": args.cpus, "memory_mb": args.memory_mb, "pids": args.pids,
        "wasi_pip": None if args.pip is None else args.pip == "on",
    }
    changes = {k: v for k, v in changes.items() if v is not None}
    if changes:
        try:
            SandboxConfig(**{**section, **changes})
        except ValueError as exc:
            first = exc.errors()[0] if hasattr(exc, "errors") else {"loc": ["?"], "msg": str(exc)}
            return fail(args, f"bad value for {first['loc'][0]}: {first['msg']}", 2)
        section.update(changes)
        data["sandbox"] = section
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    config = load_config(path) if path.is_file() else HarnessConfig()
    lim = limits_from(config)
    result = {"cpus": lim.cpus, "memory_mb": lim.memory_mb, "pids": lim.pids, "wasi_pip": lim.wasi_pip, "changed": sorted(changes)}
    if is_json(args):
        emit_ok(result)
        return 0
    tell(args, f"cpus {lim.cpus:g}, memory {lim.memory_mb} MB, processes {lim.pids}, pip in the built-in sandbox {'on' if lim.wasi_pip else 'off'}")
    return 0


def _cmd_sandbox_status(args: argparse.Namespace) -> int:
    """Which isolation will run commands, and why (docker, built-in wasm, or none)."""
    from harness.sandbox.wasi import SUPPORTED, find_assets, wasi_available

    config_path = Path(args.config) if args.config else default_config_path(args.root)
    config = load_config(config_path) if config_path.is_file() else HarnessConfig()
    docker = detect_runtime() or None
    wasi = wasi_available()
    try:
        active: str | None = resolve_backend(args.backend or config.sandbox.backend)
    except RuntimeError:
        active = None
    note = {
        "docker": f"container runtime {active}",
        "podman": f"container runtime {active}",
        "wasi": "built-in WebAssembly sandbox: python and pytest, no network",
        "local": "no isolation (explicitly chosen)",
    }.get(active or "", "nothing available: install Docker/Podman or add the built-in sandbox files")
    tell(args, f"sandbox: {active or 'none'}: {note}")
    if is_json(args):
        emit_ok(
            {
                "active": active,
                "configured": config.sandbox.backend,
                "docker": docker,
                "wasi": wasi,
                "wasi_assets": str(find_assets()) if wasi else None,
                "wasi_commands": list(SUPPORTED),
                "limits": {
                    "cpus": config.sandbox.cpus, "memory_mb": config.sandbox.memory_mb,
                    "pids": config.sandbox.pids, "wasi_pip": config.sandbox.wasi_pip,
                },
                "note": note,
            }
        )
    return 0 if active else 1


def _cmd_sandbox_image_status(args: argparse.Namespace) -> int:
    from harness.sandbox.image import host_arch, image_present

    sandbox, runtime = _sandbox_image_context(args)
    present = image_present(runtime, sandbox.image) if runtime else None
    tell(args, f"image {sandbox.image}: " + ("present" if present else "missing" if runtime else "no container runtime"))
    if is_json(args):
        emit_ok({"image": sandbox.image, "present": present, "runtime": runtime, "arch": host_arch(), "image_url": sandbox.image_url})
    return 0 if present else 1


def _cmd_sandbox_image_pull(args: argparse.Namespace) -> int:
    from harness.sandbox.image import ImageError, pull_image

    sandbox, runtime = _sandbox_image_context(args)
    if runtime is None:
        return fail(args, "no docker/podman runtime to load the image into", 2)
    url = args.url or sandbox.image_url
    if not url:
        return fail(args, "no image url: pass --url or set sandbox.image_url in config.yaml", 2)
    try:
        info = pull_image(url, runtime, pinned_sha256=args.sha256 or sandbox.image_sha256)
    except ImageError as exc:
        return fail(args, str(exc), 1)
    tell(args, f"loaded {info['name']}:{info['tag']} ({info['arch']}, {info['bytes'] // 1024} KiB)")
    if is_json(args):
        emit_ok(info)
    return 0


def _cmd_worker_run(args: argparse.Namespace) -> int:
    # walk the task graph, verify each node in the sandbox, commit atomically
    root = Path(args.root).resolve()
    bus = _repo_or_error(root, args)
    if bus is None:
        return 2
    config = load_config(Path(args.config) if args.config else default_config_path(args.root))
    db_path = _db_for(root, args, config)
    init_db(db_path)
    try:
        task = fetch_task(db_path, args.task)
        spec, nodes = load_nodes_from_db(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc.args[0]) if exc.args else str(exc), 2)
    if not nodes:
        return fail(args, "empty task graph, run `harness clarify` first", 2)
    if not task["worktree_path"] or not Path(str(task["worktree_path"])).is_dir():
        return fail(args, "no worktree, run `harness gitbus checkout` first", 2)
    worktree = Path(str(task["worktree_path"]))
    backend = args.backend or config.sandbox.backend
    try:
        resolved = resolve_backend(backend)
    except RuntimeError as exc:
        return fail(args, str(exc), 2)
    if resolved == "local":
        tell(args, "warn: local fallback, no container isolation (install docker for zero-trust)")
    gateway = None
    provider_name = args.provider or ""
    if not args.offline:
        active = config.active_providers()
        if active:
            provider_name = provider_name or active[0].name
            gateway = build_gateway(config, root)
        else:
            tell(args, "no active providers, worker falls back to offline stubs")
            args.offline = True
    runner = build_runner(resolved, worktree, image=config.sandbox.image, network=config.sandbox.network, limits=limits_from(config))
    loop = WorkerLoop(
        sandbox=runner,
        gitbus=bus,
        worktree=worktree,
        gateway=gateway,  # type: ignore[arg-type]
        provider_name=provider_name,
        model=resolve_model(config, provider_name, args.model),
        offline=bool(args.offline),
        max_attempts=int(args.max_attempts),
    )
    try:
        runner.start()
        outcomes = loop.run_all(nodes, args.task, spec, db_path)
    except WorkerError as exc:
        if is_json(args):
            emit_fail(f"worker failed: {exc}", node=exc.node_id)
        else:
            print(f"worker failed: {exc}")
        return 1
    except (RuntimeError, GitError) as exc:
        return fail(args, f"worker failed: {exc}", 1)
    finally:
        try:
            runner.stop()
        except Exception:
            pass
    for outcome in outcomes:
        mark = "skipped" if outcome.skipped else outcome.sha[:8]
        tell(args, f"{outcome.node_id} -> {mark}")
    if is_json(args):
        emit_ok({"commits": [WorkerCommit(node=o.node_id, sha=o.sha, skipped=o.skipped).model_dump() for o in outcomes]})
    return 0


def _cmd_worker_fix(args: argparse.Namespace) -> int:
    # fixup rounds: review notes back into the sandbox until APPROVED or cap
    root = Path(args.root).resolve()
    bus = _repo_or_error(root, args)
    if bus is None:
        return 2
    config = load_config(Path(args.config) if args.config else default_config_path(args.root))
    db_path = _db_for(root, args, config)
    init_db(db_path)
    try:
        task = fetch_task(db_path, args.task)
        pr = fetch_pr(db_path, args.task)
        spec, _ = load_nodes_from_db(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc.args[0]) if exc.args else str(exc), 2)
    import json as _json

    try:
        critique = _json.loads(pr.get("reviewer_critique") or "[]")
    except (ValueError, TypeError):
        critique = []
    if pr.get("reviewer_verdict") != "CHANGES_REQUESTED" or not critique:
        return fail(args, "nothing to fix, verdict is not CHANGES_REQUESTED", 1)
    if not task["worktree_path"] or not Path(str(task["worktree_path"])).is_dir():
        return fail(args, "no worktree, run `harness gitbus checkout` first", 2)
    worktree = Path(str(task["worktree_path"]))
    branch = str(task["branch_name"])
    target = str(pr.get("target_branch", config.project.default_branch))
    gateway = None
    provider_name = args.provider or ""
    if args.offline:
        return fail(args, "offline mode cannot address review notes, need an llm", 1)
    active = config.active_providers()
    if not active:
        return fail(args, "no active providers for the fix loop", 1)
    provider_name = provider_name or active[0].name
    gateway = build_gateway(config, root)
    backend = args.backend or config.sandbox.backend
    try:
        resolved = resolve_backend(backend)
    except RuntimeError as exc:
        return fail(args, str(exc), 2)
    runner = build_runner(resolved, worktree, image=config.sandbox.image, network=config.sandbox.network, limits=limits_from(config))
    loop = WorkerLoop(
        sandbox=runner, gitbus=bus, worktree=worktree, gateway=gateway,  # type: ignore[arg-type]
        provider_name=provider_name, model=resolve_model(config, provider_name, args.model),
        offline=False, max_attempts=int(args.max_attempts),
    )
    engine = ReviewerEngine(hub=default_hub(), gateway=gateway, provider_name=provider_name, model=resolve_model(config, provider_name, args.model))
    shas: list[str] = []
    verdict = "CHANGES_REQUESTED"
    max_rounds = int(args.max_rounds)
    try:
        runner.start()
        for round_no in range(1, max_rounds + 1):
            # review first: a previous fixup may already be enough, no model call needed
            report = engine.review(args.task, root, branch, target, worktree, offline=bool(args.offline_llm))
            verdict = report.verdict
            critique = report.critique
            reviewed_sha = bus._run("rev-parse", branch, cwd=root).strip()
            set_verdict(db_path, args.task, verdict, critique, reviewed_sha)
            create_or_update_pr(db_path, args.task, branch, target, report.diff_stat)
            write_manifest(root, build_manifest(bus, root, args.task, branch, target, verdict=verdict, critique=critique))
            tell(args, f"round {round_no}: verdict {verdict}")
            if verdict == "APPROVED":
                break
            diff = bus.diff_full(root, target, branch)
            try:
                sha = loop.fix_review(args.task, spec, critique, diff)
                shas.append(sha)
                tell(args, f"round {round_no}: fixup {sha[:8]}")
            except WorkerError as exc:
                return fail(args, f"worker failed: {exc}", 1, node=exc.node_id)
    finally:
        try:
            runner.stop()
        except Exception:
            pass
    payload = {"rounds": len(shas), "verdict": verdict, "shas": shas}
    if is_json(args):
        emit_ok(payload)
    else:
        tell(args, f"verdict: {verdict} after {len(shas)} fixup round(s)")
    return 0 if verdict == "APPROVED" else 1


def build_parser() -> argparse.ArgumentParser:
    # keep cli declarative, handlers above do the real work
    parser = _AccountParser(prog="harness", description="agent git harness")
    jp = json_parser()
    # все группы и команды на одном классе: неизвестный токен и его значение не попадают в stderr
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_AccountParser)

    init_p = sub.add_parser("init", help="create config.yaml and init sqlite db", parents=[jp])
    init_p.add_argument("--root", default=".", help="project root")
    init_p.add_argument("--config", default=None, help="config path override")
    init_p.add_argument("--db", default=None, help="db path override")
    init_p.add_argument("--force", action="store_true", help="overwrite existing config")
    init_p.set_defaults(func=_cmd_init)

    doctor_p = sub.add_parser("doctor", help="check env, db and provider liveness", parents=[jp])
    doctor_p.add_argument("--root", default=".", help="project root")
    doctor_p.add_argument("--config", default=None, help="config path override")
    doctor_p.add_argument("--db", default=None, help="db path override")
    doctor_p.set_defaults(func=_cmd_doctor)

    events_p = sub.add_parser("events", help="show redacted task execution events", parents=[jp])
    events_p.add_argument("--root", default=".", help="project root")
    events_p.add_argument("--config", default=None, help="config path override")
    events_p.add_argument("--db", default=None, help="db path override")
    events_p.add_argument("--task", required=True, help="task id")
    events_p.add_argument("--limit", type=int, default=100, help="maximum events")
    events_p.set_defaults(func=_cmd_events)

    memory_p = sub.add_parser("memory", help="dialog index and saved memory")
    memory_sub = memory_p.add_subparsers(dest="memory_cmd", required=True)
    search_p = memory_sub.add_parser("search", help="full-text search over past dialog turns", parents=[jp])
    search_p.add_argument("query")
    search_p.add_argument("--task", default=None, help="limit to one task id")
    search_p.add_argument("--limit", type=int, default=20)
    search_p.add_argument("--root", default=".", help="project root")
    search_p.add_argument("--config", default=None, help="config path override")
    search_p.add_argument("--db", default=None, help="db path override")
    search_p.set_defaults(func=_cmd_memory_search)
    register_memory_commands(memory_sub, jp)

    pre_p = sub.add_parser("preflight", help="check this machine before the first task", parents=[jp])
    pre_p.add_argument("--root", default=".", help="project root")
    pre_p.add_argument("--config", default=None, help="config path override")
    pre_p.add_argument("--scope", default="all", choices=["all", "system", "project"], help="system: the machine only, before a project exists")
    pre_p.add_argument("--offline", action="store_true", help="skip every network probe")
    pre_p.add_argument("--timeout", type=float, default=4.0, help="seconds per network probe")
    pre_p.set_defaults(func=_cmd_preflight)

    stream_p = sub.add_parser("stream", help="task timeline as ui events (ndjson under --json)", parents=[jp])
    stream_p.add_argument("--root", default=".", help="project root")
    stream_p.add_argument("--config", default=None, help="config path override")
    stream_p.add_argument("--db", default=None, help="db path override")
    stream_p.add_argument("--task", required=True, help="task id")
    stream_p.add_argument("--follow", action="store_true", help="keep tailing until the next turn_finished")
    stream_p.add_argument("--new", action="store_true", help="skip history, only events recorded from now on")
    stream_p.add_argument("--timeout", type=float, default=3600, help="follow gives up after this many seconds")
    stream_p.set_defaults(func=_cmd_stream)

    provider_p = sub.add_parser("provider", help="model providers saved in config.yaml")
    provider_sub = provider_p.add_subparsers(dest="provider_cmd", required=True)
    padd = provider_sub.add_parser("add", help="save a provider, key via --key-stdin", parents=[jp])
    padd.add_argument("--root", default=".", help="project root")
    padd.add_argument("--config", default=None, help="config path override")
    padd.add_argument("--name", required=True, help="provider id")
    padd.add_argument("--base-url", required=True, help="endpoint root, e.g. https://host; a root that already names its version (https://host/v1beta/openai) is kept as is")
    padd.add_argument("--protocol", default="openai", choices=["openai", "anthropic", "ollama", "openai-responses", "chatgpt"])
    padd.add_argument("--model", default="", help="default model id")
    padd.add_argument("--key-env", default="", help="env var name that holds the key (default NAME_API_KEY)")
    padd.add_argument("--key-stdin", action="store_true", help="read the key from the first stdin line")
    padd.add_argument("--max-concurrency", type=int, default=3, choices=range(1, 33), metavar="1-32",
                      help="parallel requests this provider tolerates, shared by all harness processes")
    padd.add_argument("--keep-others", action="store_true", help="do not switch other providers off")
    padd.set_defaults(func=_cmd_provider_add)
    plist = provider_sub.add_parser("list", help="providers without their keys", parents=[jp])
    plist.add_argument("--root", default=".", help="project root")
    plist.add_argument("--config", default=None, help="config path override")
    plist.set_defaults(func=_cmd_provider_list)
    ptest = provider_sub.add_parser("test", help="check a provider without saving it: model list, optional probe", parents=[jp])
    ptest.add_argument("--root", default=".", help="project root")
    ptest.add_argument("--config", default=None, help="config path override")
    ptest.add_argument("--name", default="", help="saved provider to check, its key comes from the config")
    ptest.add_argument("--base-url", default="", help="address to check, instead of --name")
    ptest.add_argument("--protocol", default=None, choices=["openai", "anthropic", "ollama", "openai-responses", "chatgpt"], help="protocol for --base-url")
    ptest.add_argument("--key-stdin", action="store_true", help="read the key from the first stdin line")
    ptest.add_argument("--model", default="", help="model for the probe, default the saved one or the first listed")
    ptest.add_argument("--probe", action="store_true", help="send one short ping to the model")
    ptest.set_defaults(func=_cmd_provider_test)
    pset = provider_sub.add_parser("set", help="change only the given fields of a saved provider", parents=[jp])
    pset.add_argument("--root", default=".", help="project root")
    pset.add_argument("--config", default=None, help="config path override")
    pset.add_argument("--name", required=True, help="provider id")
    pset.add_argument("--model", default=None, help="default model id")
    state = pset.add_mutually_exclusive_group()
    state.add_argument("--active", dest="active", action="store_true", default=None, help="switch the provider on")
    state.add_argument("--inactive", dest="active", action="store_false", default=None, help="switch the provider off")
    pset.add_argument("--primary", action="store_true", help="move it to the front and switch it on")
    pset.add_argument("--max-concurrency", type=int, default=None, help="parallel requests, 1 to 32")
    link = pset.add_mutually_exclusive_group()
    link.add_argument("--fallback", default=None, help="provider to hand over to when this one fails")
    link.add_argument("--no-fallback", dest="no_fallback", action="store_true", help="clear the fallback")
    pset.add_argument("--base-url", default=None, help="new endpoint root")
    pset.add_argument("--key-stdin", action="store_true", help="read the new key from the first stdin line")
    pset.set_defaults(func=_cmd_provider_set)
    prem = provider_sub.add_parser("remove", help="delete a provider, clear fallbacks to it, drop keys nobody else uses", parents=[jp])
    prem.add_argument("--root", default=".", help="project root")
    prem.add_argument("--config", default=None, help="config path override")
    prem.add_argument("--name", required=True, help="provider id")
    prem.set_defaults(func=_cmd_provider_remove)

    models_p = sub.add_parser("models", help="models of the providers: list them, pull an ollama model")
    models_sub = models_p.add_subparsers(dest="models_cmd", required=True)
    mlist = models_sub.add_parser("list", help="models per provider with their source: live, hint or none", parents=[jp])
    mlist.add_argument("--root", default=".", help="project root")
    mlist.add_argument("--config", default=None, help="config path override")
    mlist.add_argument("--provider", default="", help="one provider, active or not; default every active one")
    mlist.add_argument("--timeout", type=float, default=8.0, help="seconds per provider, default 8")
    mlist.set_defaults(func=_cmd_models_list)
    mpull = models_sub.add_parser("pull", help="download an ollama model, progress as ndjson under --json", parents=[jp])
    mpull.add_argument("--root", default=".", help="project root")
    mpull.add_argument("--config", default=None, help="config path override")
    mpull.add_argument("--provider", required=True, help="ollama provider from config")
    mpull.add_argument("--model", required=True, help="model name, e.g. qwen2.5:7b")
    mpull.set_defaults(func=_cmd_models_pull)

    chatgpt_p = sub.add_parser("chatgpt", help="sign in with ChatGPT: use your plan usage as a provider")
    chatgpt_sub = chatgpt_p.add_subparsers(dest="chatgpt_cmd", required=True, parser_class=_AccountParser)
    cglogin = chatgpt_sub.add_parser("login", help="browser sign-in, saves the chatgpt provider", parents=[jp])
    cglogin.add_argument("--root", default=".", help="project root")
    cglogin.add_argument("--config", default=None, help="config path override")
    cglogin.add_argument("--no-browser", action="store_true", help="only print the sign-in url, do not open a browser")
    cglogin.add_argument("--port", type=int, default=1455, help="loopback port for the callback, default 1455 (another free one is used if it is taken)")
    cglogin.add_argument("--timeout", type=float, default=600, help="seconds to wait for the browser, default 600")
    cglogin.add_argument("--model", default="", help="default model id, default the first model the account lists")
    cglogin.add_argument("--primary", action="store_true", help="move the chatgpt provider to the front")
    cglogin.set_defaults(func=_cmd_chatgpt_login)
    cglogout = chatgpt_sub.add_parser("logout", help="revoke the refresh token and clear the saved tokens", parents=[jp])
    cglogout.set_defaults(func=_cmd_chatgpt_logout)
    cgstatus = chatgpt_sub.add_parser("status", help="sign-in state, never the tokens", parents=[jp])
    cgstatus.set_defaults(func=_cmd_chatgpt_status)
    cgmodels = chatgpt_sub.add_parser("models", help="models this account may use", parents=[jp])
    cgmodels.set_defaults(func=_cmd_chatgpt_models)

    guest_p = sub.add_parser("guest", help="guest mode: free quota from the IsoCode service, no key needed")
    guest_sub = guest_p.add_subparsers(dest="guest_cmd", required=True)
    glogin = guest_sub.add_parser("login", help="get this machine's guest token and save the provider", parents=[jp])
    glogin.add_argument("--root", default=".", help="project root")
    glogin.add_argument("--config", default=None, help="config path override")
    glogin.add_argument("--url", default="", help="service address, default cloud.url from config")
    glogin.add_argument("--model", default="", help="default model, default the first one the service offers")
    glogin.add_argument("--fallback", default="", help="provider to hand over to when the service is down or out of quota")
    glogin.add_argument("--keep-others", action="store_true", help="do not switch other providers off")
    glogin.set_defaults(func=_cmd_guest_login)
    gstatus = guest_sub.add_parser("status", help="remaining guest quota", parents=[jp])
    gstatus.add_argument("--root", default=".", help="project root")
    gstatus.add_argument("--config", default=None, help="config path override")
    gstatus.add_argument("--url", default="", help="service address override")
    gstatus.set_defaults(func=_cmd_guest_status)

    account_p = sub.add_parser("account", help="accounts on the IsoCode service: register, login, logout, whoami, password")
    account_sub = account_p.add_subparsers(dest="account_cmd", required=True, parser_class=_AccountParser)
    acc_flags = _make_account_flags()
    areg = account_sub.add_parser("register", help="create an account and sign in", parents=[jp, acc_flags])
    areg.add_argument("--login", required=True, help="login, the service normalises it")
    areg.add_argument("--password-stdin", action="store_true", required=True, help="read the password from the first stdin line")
    areg.set_defaults(func=_cmd_account_register)
    alogin = account_sub.add_parser("login", help="sign in, save the gateway token and the session", parents=[jp, acc_flags])
    alogin.add_argument("--login", required=True, help="login, the service normalises it")
    alogin.add_argument("--password-stdin", action="store_true", required=True, help="read the password from the first stdin line")
    alogin.set_defaults(func=_cmd_account_login)
    alogout = account_sub.add_parser("logout", help="close the session, the gateway token stays", parents=[jp, acc_flags])
    alogout.set_defaults(func=_cmd_account_logout)
    awhoami = account_sub.add_parser("whoami", help="login, role and quota of the saved session", parents=[jp, acc_flags])
    awhoami.set_defaults(func=_cmd_account_whoami)
    apass = account_sub.add_parser("password", help="change the password: old and new on two stdin lines", parents=[jp, acc_flags])
    apass.add_argument("--password-stdin", action="store_true", required=True, help="old password on line one, new on line two")
    apass.set_defaults(func=_cmd_account_password)

    # тикеты и администрирование: тот же парсер, что у account, чтобы неизвестный флаг не эхал значения
    ticket_p = sub.add_parser("ticket", help="bug reports, questions and password reset requests on the IsoCode service")
    ticket_sub = ticket_p.add_subparsers(dest="ticket_cmd", required=True, parser_class=_AccountParser)
    tsubmit = ticket_sub.add_parser("submit", help="send a bug report, a question or a password reset request", parents=[jp, acc_flags])
    tsubmit.add_argument("--kind", required=True, help="bug, question or password_reset")
    tsubmit.add_argument("--title", required=True, help="up to 120 chars")
    tsubmit.add_argument("--body", required=True, help="up to 4000 chars")
    tsubmit.add_argument("--contact", default=None, help="how to reach you, required for password_reset")
    tsubmit.add_argument("--login", default=None, help="account login, required for a password reset without a session")
    tsubmit.add_argument("--meta-json", default=None, help="json object up to 1000 bytes, version and platform are added")
    tsubmit.set_defaults(func=_cmd_ticket_submit)
    tlist = ticket_sub.add_parser("list", help="your tickets, newest first", parents=[jp, acc_flags])
    tlist.set_defaults(func=_cmd_ticket_list)
    tshow = ticket_sub.add_parser("show", help="one of your tickets with its comments", parents=[jp, acc_flags])
    tshow.add_argument("--id", required=True, help="ticket number")
    tshow.set_defaults(func=_cmd_ticket_show)
    tcomment = ticket_sub.add_parser("comment", help="comment on your open ticket", parents=[jp, acc_flags])
    tcomment.add_argument("--id", required=True, help="ticket number")
    tcomment.add_argument("--body", required=True, help="up to 2000 chars")
    tcomment.set_defaults(func=_cmd_ticket_comment)

    admin_p = sub.add_parser("admin", help="moderation for admins: users, roles, blocks, password resets, tickets")
    admin_sub = admin_p.add_subparsers(dest="admin_cmd", required=True, parser_class=_AccountParser)
    ausers = admin_sub.add_parser("users", help="all accounts with role and flags", parents=[jp, acc_flags])
    ausers.set_defaults(func=_cmd_admin_users)
    arole = admin_sub.add_parser("role", help="set the role of an account", parents=[jp, acc_flags])
    arole.add_argument("--id", required=True, help="user id from admin users")
    arole.add_argument("--role", required=True, help="user or admin")
    arole.set_defaults(func=_cmd_admin_role)
    adisable = admin_sub.add_parser("disable", help="block an account, --enable unblocks it", parents=[jp, acc_flags])
    adisable.add_argument("--id", required=True, help="user id from admin users")
    adisable.add_argument("--enable", action="store_true", help="unblock instead of block")
    adisable.set_defaults(func=_cmd_admin_disable)
    areset = admin_sub.add_parser("reset-password", help="one-time temp password for an account", parents=[jp, acc_flags])
    areset.add_argument("--id", required=True, help="user id from admin users")
    areset.set_defaults(func=_cmd_admin_reset_password)
    atickets = admin_sub.add_parser("tickets", help="tickets of all users, with filters", parents=[jp, acc_flags])
    atickets.add_argument("--status", default=None, help="open, in_progress or closed")
    atickets.add_argument("--kind", default=None, help="bug, question or password_reset")
    atickets.add_argument("--limit", default=None, help="1 to 200, the service default is 50")
    atickets.add_argument("--offset", default=None, help="0 or more")
    atickets.set_defaults(func=_cmd_admin_tickets)
    aticket = admin_sub.add_parser("ticket", help="one ticket with its comments", parents=[jp, acc_flags])
    aticket.add_argument("--id", required=True, help="ticket number")
    aticket.set_defaults(func=_cmd_admin_ticket)
    acomment = admin_sub.add_parser("ticket-comment", help="reply to any ticket, closed ones too", parents=[jp, acc_flags])
    acomment.add_argument("--id", required=True, help="ticket number")
    acomment.add_argument("--body", required=True, help="up to 2000 chars")
    acomment.set_defaults(func=_cmd_admin_ticket_comment)
    astatus = admin_sub.add_parser("ticket-status", help="set a ticket to open, in_progress or closed", parents=[jp, acc_flags])
    astatus.add_argument("--id", required=True, help="ticket number")
    astatus.add_argument("--status", required=True, help="open, in_progress or closed")
    astatus.set_defaults(func=_cmd_admin_ticket_status)

    git_p = sub.add_parser("git", help="git on this machine: status, portable install, commit identity")
    git_sub = git_p.add_subparsers(dest="git_cmd", required=True)
    gst = git_sub.add_parser("status", help="where git comes from, version, identity", parents=[jp])
    gst.set_defaults(func=_cmd_git_status)
    gin = git_sub.add_parser("install", help="download portable git into ~/.harness/git (no admin rights)", parents=[jp])
    gin.add_argument("--url", default=None, help="gateway root override (default: cloud.url, then the built-in address)")
    gin.add_argument("--root", default=".", help="project root, only to find config.yaml")
    gin.add_argument("--config", default=None, help="config path override")
    gin.set_defaults(func=_cmd_git_install)
    gid = git_sub.add_parser("identity", help="user.name and user.email for commits")
    gid_sub = gid.add_subparsers(dest="identity_cmd", required=True)
    gset = gid_sub.add_parser("set", help="save name and e-mail", parents=[jp])
    gset.add_argument("--name", required=True)
    gset.add_argument("--email", required=True)
    gset.add_argument("--scope", default="global", choices=["global", "repo"])
    gset.add_argument("--root", default=None, help="repository folder, required for --scope repo")
    gset.set_defaults(func=_cmd_git_identity_set)
    gshow = gid_sub.add_parser("show", help="current identity", parents=[jp])
    gshow.add_argument("--root", default=None, help="repository folder for the repo view")
    gshow.set_defaults(func=_cmd_git_identity_show)

    project_p = sub.add_parser("project", help="projects shown in the app: list, create, open, forget")
    project_sub = project_p.add_subparsers(dest="project_cmd", required=True)
    plst = project_sub.add_parser("list", help="registered projects, most recently opened first", parents=[jp])
    plst.set_defaults(func=_cmd_project_list)
    psug = project_sub.add_parser("suggest", help="folder name and default path for a project name", parents=[jp])
    psug.add_argument("--name", required=True)
    psug.set_defaults(func=_cmd_project_suggest)
    pprobe = project_sub.add_parser("probe", help="what is at a path: empty, repository, no rights...", parents=[jp])
    pprobe.add_argument("--path", required=True)
    pprobe.set_defaults(func=_cmd_project_probe)
    pcreate = project_sub.add_parser("create", help="new folder (if missing), repository, config, registry entry", parents=[jp])
    pcreate.add_argument("--name", required=True, help="project name, up to 120 characters")
    pcreate.add_argument("--path", default=None, help="folder, default ~/IsoCode/<folder name>")
    pcreate.add_argument("--no-git", action="store_true", help="do not initialise a repository")
    pcreate.set_defaults(func=_cmd_project_create)
    popen = project_sub.add_parser("open", help="open a registered project (--id) or adopt a folder (--path)", parents=[jp])
    popen.add_argument("--id", default=None, help="id from `project list`")
    popen.add_argument("--path", default=None, help="an existing folder; without a repository one is created first")
    popen.add_argument("--name", default=None, help="name for the list, default the folder name")
    popen.set_defaults(func=_cmd_project_open)
    pforget = project_sub.add_parser("forget", help="remove a project from the list, the folder stays", parents=[jp])
    pforget.add_argument("--id", required=True)
    pforget.set_defaults(func=_cmd_project_forget)
    prel = project_sub.add_parser("relocate", help="point a project at the new place of its folder", parents=[jp])
    prel.add_argument("--id", required=True)
    prel.add_argument("--path", required=True)
    prel.set_defaults(func=_cmd_project_relocate)

    task_p = sub.add_parser("task", help="inspect a task snapshot")
    task_sub = task_p.add_subparsers(dest="task_cmd", required=True)
    task_show_p = task_sub.add_parser("show", help="show public task state", parents=[jp])
    task_show_p.add_argument("--root", default=".", help="project root")
    task_show_p.add_argument("--config", default=None, help="config path override")
    task_show_p.add_argument("--db", default=None, help="db path override")
    task_show_p.add_argument("--task", required=True, help="task id")
    task_show_p.set_defaults(func=_cmd_task_show)

    clarify_p = sub.add_parser("clarify", help="run stepwise interview and build SPEC.md", parents=[jp])
    clarify_p.add_argument("--root", default=".", help="project root")
    clarify_p.add_argument("--config", default=None, help="config path override")
    clarify_p.add_argument("--db", default=None, help="db path override")
    clarify_p.add_argument("--title", default="", help="short project title")
    clarify_p.add_argument("--goal", default="", help="one-line goal, defaults to title")
    clarify_p.add_argument("--provider", default="", help="provider name from config")
    clarify_p.add_argument("--model", default="default", help="model id for questions")
    clarify_p.add_argument("--max-steps", default=6, help="hard cap for questions")
    clarify_p.add_argument("--offline", action="store_true", help="skip llm, use local questions")
    clarify_p.add_argument("--answers", default="", help="scripted answers joined by ; for ci")
    clarify_p.add_argument("--yes", action="store_true", help="skip final confirm")
    clarify_p.set_defaults(func=_cmd_clarify)

    gitbus_p = sub.add_parser("gitbus", help="branch and worktree coordination")
    gitbus_sub = gitbus_p.add_subparsers(dest="gitbus_cmd", required=True)

    checkout_p = gitbus_sub.add_parser("checkout", help="create branch + worktree for a task", parents=[jp])
    checkout_p.add_argument("--root", default=".", help="repo root")
    checkout_p.add_argument("--config", default=None, help="config path override")
    checkout_p.add_argument("--db", default=None, help="db path override")
    checkout_p.add_argument("--task", required=True, help="task id from clarify")
    checkout_p.set_defaults(func=_cmd_gitbus_checkout)

    commit_p = gitbus_sub.add_parser("commit", help="atomic commit of the task worktree", parents=[jp])
    commit_p.add_argument("--root", default=".", help="repo root")
    commit_p.add_argument("--config", default=None, help="config path override")
    commit_p.add_argument("--db", default=None, help="db path override")
    commit_p.add_argument("--task", required=True, help="task id")
    commit_p.add_argument("--message", "-m", required=True, help="commit subject line")
    commit_p.add_argument("--agent", default="worker", help="trailer agent name")
    commit_p.set_defaults(func=_cmd_gitbus_commit)

    remove_p = gitbus_sub.add_parser("remove", help="drop the task worktree", parents=[jp])
    remove_p.add_argument("--root", default=".", help="repo root")
    remove_p.add_argument("--config", default=None, help="config path override")
    remove_p.add_argument("--db", default=None, help="db path override")
    remove_p.add_argument("--task", required=True, help="task id")
    remove_p.add_argument("--force", action="store_true", help="drop dirty trees")
    remove_p.set_defaults(func=_cmd_gitbus_remove)

    sandbox_p = sub.add_parser("sandbox", help="isolated command execution")
    sandbox_sub = sandbox_p.add_subparsers(dest="sandbox_cmd", required=True)
    exec_p = sandbox_sub.add_parser("exec", help="run one command in the sandbox", parents=[jp])
    exec_p.add_argument("--root", default=".", help="repo root")
    exec_p.add_argument("--config", default=None, help="config path override")
    exec_p.add_argument("--db", default=None, help="db path override")
    exec_p.add_argument("--task", default="", help="task id (uses its worktree)")
    exec_p.add_argument("--path", default="", help="direct workdir when no task given")
    exec_p.add_argument("--backend", default="", help="auto, docker, wasi, local or vm")
    exec_p.add_argument("--timeout", type=float, default=120.0, help="exec timeout seconds")
    exec_p.add_argument("cmd", nargs=argparse.REMAINDER, help="command after --")
    exec_p.set_defaults(func=_cmd_sandbox_exec)

    probe_p = sandbox_sub.add_parser("probe", help="detect VM accelerators and limits", parents=[jp])
    probe_p.add_argument("--home", default="", help="harness home, default ~/.harness")
    probe_p.set_defaults(func=_cmd_sandbox_probe)

    install_p = sandbox_sub.add_parser("install", help="install the vm guest image from a manifest url or bundle", parents=[jp])
    install_p.add_argument("--source", required=True, help="manifest.json url, file or bundle directory")
    install_p.add_argument("--arch", default="", help="x86_64 or aarch64, default: this machine")
    install_p.add_argument("--home", default="", help="harness home, default ~/.harness")
    install_p.set_defaults(func=_cmd_sandbox_install)

    slim = sandbox_sub.add_parser("limits", help="show or set cpu, memory and process caps of the sandbox", parents=[jp])
    slim.add_argument("--root", default=".", help="repo root")
    slim.add_argument("--config", default=None, help="config path override")
    slim.add_argument("--cpus", type=float, default=None, help="cpu cores (docker --cpus, vm vcpus)")
    slim.add_argument("--memory-mb", dest="memory_mb", type=int, default=None, help="memory cap in MB")
    slim.add_argument("--pids", type=int, default=None, help="process cap (docker --pids-limit)")
    slim.add_argument("--pip", choices=("on", "off"), default=None, help="pip install of pure-python packages in the built-in sandbox")
    slim.set_defaults(func=_cmd_sandbox_limits)

    sstat = sandbox_sub.add_parser("status", help="which isolation runs commands", parents=[jp])
    sstat.add_argument("--root", default=".", help="repo root")
    sstat.add_argument("--config", default=None, help="config path override")
    sstat.add_argument("--db", default=None, help="unused, flag symmetry")
    sstat.add_argument("--backend", default="", help="auto, docker, wasi or local")
    sstat.set_defaults(func=_cmd_sandbox_status)

    image_p = sandbox_sub.add_parser("image", help="sandbox image: status and pull")
    image_sub = image_p.add_subparsers(dest="image_cmd", required=True)
    for name, handler, helptext in (
        ("status", _cmd_sandbox_image_status, "is the configured image loaded"),
        ("pull", _cmd_sandbox_image_pull, "download, verify and load the image"),
    ):
        one = image_sub.add_parser(name, help=helptext, parents=[jp])
        one.add_argument("--root", default=".", help="repo root")
        one.add_argument("--config", default=None, help="config path override")
        one.add_argument("--db", default=None, help="unused, kept for flag symmetry")
        one.add_argument("--backend", default="", help="auto or docker")
        if name == "pull":
            one.add_argument("--url", default="", help="manifest url, defaults to sandbox.image_url")
            one.add_argument("--sha256", default="", help="pin the tarball digest")
        one.set_defaults(func=handler)

    worker_p = sub.add_parser("worker", help="autonomous task graph execution")
    worker_sub = worker_p.add_subparsers(dest="worker_cmd", required=True)
    run_p = worker_sub.add_parser("run", help="execute all nodes with verify + commit", parents=[jp])
    run_p.add_argument("--root", default=".", help="repo root")
    run_p.add_argument("--config", default=None, help="config path override")
    run_p.add_argument("--db", default=None, help="db path override")
    run_p.add_argument("--task", required=True, help="task id")
    run_p.add_argument("--provider", default="", help="provider name from config")
    run_p.add_argument("--model", default="default", help="model id for patches")
    run_p.add_argument("--backend", default="", help="auto, docker, wasi, local or vm")
    run_p.add_argument("--offline", action="store_true", help="template stubs, no llm")
    run_p.add_argument("--max-attempts", default=3, help="self-heal retries per node")
    run_p.set_defaults(func=_cmd_worker_run)

    fix_p = worker_sub.add_parser("fix", help="address review notes, re-verify, re-review", parents=[jp])
    fix_p.add_argument("--root", default=".", help="repo root")
    fix_p.add_argument("--config", default=None, help="config path override")
    fix_p.add_argument("--db", default=None, help="db path override")
    fix_p.add_argument("--task", required=True, help="task id")
    fix_p.add_argument("--provider", default="", help="provider name from config")
    fix_p.add_argument("--model", default="default", help="model id for patches")
    fix_p.add_argument("--backend", default="", help="auto, docker, wasi, local or vm")
    fix_p.add_argument("--offline", action="store_true", help="refuse, fix needs an llm")
    fix_p.add_argument("--offline-llm", action="store_true", help="rules-only re-review, no llm audit")
    fix_p.add_argument("--max-attempts", default=3, help="self-heal retries per round")
    fix_p.add_argument("--max-rounds", default=2, help="fix-review rounds before giving up")
    fix_p.set_defaults(func=_cmd_worker_fix)

    register_pr_commands(sub, jp)
    register_review_commands(sub, jp)
    register_chat_command(sub, jp)
    register_mcp_commands(sub, jp)
    register_skill_commands(sub, jp)
    register_plugin_commands(sub, jp)
    register_chats_commands(sub, jp)
    register_misc_commands(sub, jp)
    return parser


def main(argv: list[str] | None = None) -> int:
    # single exit point so tests can call me without subprocess
    if (sys.argv[1:] if argv is None else argv)[:1] == ["codemode-worker"]:
        # hidden: how a packaged build starts a code mode script, see harness.tools.codemode.run_worker
        from harness.tools.codemode import run_worker

        return run_worker()
    for stream in (sys.stdout, sys.stderr, sys.stdin):
        # json carries cyrillic; a Windows pipe would otherwise use the ANSI code page and fail on it
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except (OSError, ValueError):
                pass
    # no system git: the portable one (if installed) joins PATH, so every subprocess call below finds it
    from harness import gitprovision

    gitprovision.activate_portable()
    parser = build_parser()
    args = parser.parse_args(argv)
    import yaml
    from pydantic import ValidationError

    try:
        return int(args.func(args))
    except yaml.YAMLError as exc:
        # a hand-edited config.yaml with a typo: one envelope instead of a traceback, for every command
        where = getattr(exc, "problem_mark", None)
        at = f" (line {where.line + 1})" if where is not None else ""
        return fail(args, f"config.yaml is not valid yaml{at}, fix it by hand", 2, reason="bad_config")
    except ValidationError as exc:
        first = exc.errors()[0] if exc.errors() else {}
        field_path = ".".join(str(p) for p in first.get("loc", ()))
        return fail(args, f"config.yaml is invalid: {field_path}: {first.get('msg', exc)}", 2, reason="bad_config")


if __name__ == "__main__":
    sys.exit(main())
