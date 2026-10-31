"""harness chat: talk to a model that can read, edit and run things in the project folder."""

from __future__ import annotations

import argparse
from pathlib import Path

from harness.config import HarnessConfig, default_config_path, load_config, resolve_model
from harness.jsonout import emit_ok, fail, is_json, tell
from harness.providers.gateway import build_gateway
from harness.sandbox.runner import LocalSandbox, build_runner, resolve_backend
from harness.tools.fs import register_fs
from harness.tools.loop import MAX_STEPS, ChatLoop, ChatLoopError
from harness.tools.registry import Registry, ToolContext
from harness.tools.shell import register_shell
from harness.tools.store import OutputStore

MODES = ("strict", "direct")


def _make_runner(args: argparse.Namespace, config: HarnessConfig, root: Path):
    # strict runs commands in the configured sandbox, direct runs them locally in the project folder
    if args.mode == "direct":
        return LocalSandbox(root)
    backend = args.backend or config.sandbox.backend
    return build_runner(resolve_backend(backend), root, image=config.sandbox.image, network=config.sandbox.network)


def cmd_chat(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    if not config_path.is_file():
        return fail(args, f"no config at {config_path}, run `harness init` first", 2)
    config = load_config(config_path)
    active = config.active_providers()
    if not active:
        return fail(args, "no active providers, add one with `harness provider set`", 1)
    provider = args.provider or active[0].name
    try:
        runner = _make_runner(args, config, root)
        runner.start()
    except RuntimeError as exc:
        return fail(args, f"{exc}; or pass --mode direct to run commands without isolation", 2)
    registry = Registry(ToolContext(root=root, store=OutputStore(root / ".harness" / "outputs"), runner=runner))
    register_fs(registry)
    register_shell(registry)
    loop = ChatLoop(
        gateway=build_gateway(config, root), provider=provider,
        model=resolve_model(config, provider, args.model), registry=registry, max_steps=int(args.max_steps),
    )
    if args.mode == "direct":
        tell(args, "mode direct: commands run on this machine without isolation")
    replies: list[str] = []
    try:
        if args.message:
            replies.append(loop.send(args.message))
            tell(args, replies[-1])
        else:
            # repl: an empty line is skipped, /exit or end of input leaves
            while True:
                try:
                    text = input("> ").strip()
                except EOFError:
                    break
                if text == "/exit":
                    break
                if text:
                    replies.append(loop.send(text))
                    tell(args, replies[-1])
    except ChatLoopError as exc:
        return fail(args, str(exc), 1)
    finally:
        try:
            runner.stop()
        except Exception:
            pass
    if is_json(args):
        emit_ok({"replies": replies, "prompt_tokens": loop.prompt_tokens, "completion_tokens": loop.completion_tokens})
    return 0


def register_chat_command(sub, json_parent=None) -> None:
    parents = [json_parent] if json_parent is not None else []
    chat_p = sub.add_parser("chat", help="chat with a model that can use file and shell tools", parents=parents)
    chat_p.add_argument("message", nargs="?", default="", help="one message; without it an interactive prompt opens")
    chat_p.add_argument("--root", default=".", help="project root, the jail for all file tools")
    chat_p.add_argument("--config", default=None)
    chat_p.add_argument("--provider", default="")
    chat_p.add_argument("--model", default="default")
    chat_p.add_argument("--mode", choices=MODES, default="strict", help="strict: sandboxed commands, direct: local")
    chat_p.add_argument("--backend", default="", help="sandbox backend override for strict mode")
    chat_p.add_argument("--max-steps", default=MAX_STEPS, type=int)
    chat_p.set_defaults(func=cmd_chat)
