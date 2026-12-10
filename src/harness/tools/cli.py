"""harness chat: talk to a model that can read, edit and run things in the project folder."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

from harness.config import HarnessConfig, default_config_path, load_config, resolve_model
from harness.jsonout import emit_ok, fail, is_json, tell
from harness.mcp.servers import McpManager, add_server, list_raw, load_all_specs, remove_server, set_server_enabled
from harness.providers.base import ProviderError
from harness.providers.gateway import build_gateway
from harness.skills import SkillManager
from harness.sandbox.runner import LocalSandbox, build_runner, limits_from, resolve_backend
from harness.tools.chats import ChatStore, normalize, register_chats
from harness.tools.context import DEFAULT_WINDOW
from harness.tools.agents import register_agents
from harness.tools.diagnostics import register_diagnostics

from harness.tools.codemode import register_codemode
from harness.tools.files import complete_files
from harness.tools.fs import register_fs
from harness.gitprovision import harness_home
from harness.tools.git import register_git
from harness.tools.inputs import InputError, expand_input, load_commands
from harness.tools.interact import register_interact
from harness.tools.jobs import register_jobs
from harness.tools.patch import register_patch
from harness.tools.paths import register_paths
from harness.tools.loop import MAX_STEPS, ChatLoop, ChatLoopError
from harness.tools.mcp_tools import register_mcp
from harness.tools.memory import SCOPES, MemoryStore
from harness.tools.registry import Registry, ToolContext
from harness.tools.repl import COMMANDS as REPL_COMMANDS
from harness.tools.repl import help_text as repl_help
from harness.tools.repl import ReplHooks, Term, make_terminal_observer, run_plain, run_terminal, short_tokens
from harness.tools.session import ChatSession
from harness.tools.share import register_share
from harness.tools.shell import register_shell
from harness.tools.skill_tools import register_skills
from harness.tools.store import OutputStore
from harness.tools.web import register_web

MODES = ("strict", "direct")


def memory_stores(root: Path) -> dict[str, MemoryStore]:
    # global memory follows the person across projects, project memory stays inside the folder
    from harness.projects import user_root

    return {
        "global": MemoryStore(user_root() / "memory" / "global.json", "global"),
        "project": MemoryStore(root / ".harness" / "memory" / "project.json", "project"),
    }


def skill_manager(root: Path) -> SkillManager:
    # user skills follow the person, project skills live in the ignored .harness folder, never in tracked files
    from harness.projects import user_root

    from harness.plugins import plugin_skill_roots
    from harness.skills import standard_roots

    home = user_root()
    return SkillManager(home / "skills", root / ".harness" / "skills", home / "skills-state.json",
                        standard_roots(home, root, plugin_skill_roots()))


def command_dirs(root: Path) -> list[Path]:
    from harness.projects import user_root

    return [user_root() / "commands", root / ".harness" / "commands"]


def _ask_terminal(questions: list[dict[str, Any]]) -> dict[str, str] | None:
    # plain numbered prompt, enter on an empty line skips; end of input skips everything
    answers: dict[str, str] = {}
    try:
        for q in questions:
            print(f"? {q['prompt']}")
            options = q.get("options", [])
            for i, opt in enumerate(options, 1):
                print(f"  {i}. {opt['label']}")
            hint = "number or your own text" if options and q.get("allow_other", True) else "number" if options else "text"
            raw = input(f"  ({hint}) > ").strip()
            if not raw:
                continue
            chosen = options[int(raw) - 1]["value"] if raw.isdigit() and 1 <= int(raw) <= len(options) else raw
            answers[q["id"]] = chosen
    except EOFError:
        return None
    return answers or None


def resolve_window(requested: int, config: HarnessConfig, provider: str) -> int:
    # --context-window wins, then the provider's own setting, then the default guess
    if requested > 0:
        return requested
    configured = next((p.context_window for p in config.providers if p.name == provider), 0)
    return configured or DEFAULT_WINDOW


def _compact_state_path() -> Path:
    from harness.projects import user_root

    return user_root() / "compact.json"


def load_compact_target() -> tuple[str, str] | None:
    # the model that writes summaries is chosen once and remembered across sessions
    try:
        data = json.loads(_compact_state_path().read_text(encoding="utf-8"))
        return (str(data["provider"]), str(data["model"]))
    except (OSError, ValueError, KeyError):
        return None


def save_compact_target(provider: str, model: str) -> None:
    path = _compact_state_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"provider": provider, "model": model}, indent=1), encoding="utf-8")


def make_compact_chooser(gateway: Any, provider: str, model: str):
    # the first compaction stops and asks which model writes the summary: a cheap one is enough for that job
    def choose() -> tuple[str, str] | None:
        try:
            others = [m for m in gateway.available_models(provider) if m != model][:7]
        except Exception:
            others = []
        options = [model, *others]
        width = max(40, min(shutil.get_terminal_size((80, 24)).columns, 100))
        bar = "+" + "-" * (width - 2) + "+"

        def line(text: str) -> str:
            return "| " + text[: width - 4].ljust(width - 4) + " |"

        print("\n".join([
            bar, line("Context compaction"), line(""),
            line("The conversation is long, older messages will become a short summary."),
            line("Choose the model that writes it. A cheaper model is fine for this."),
            line("The choice is saved, change it later with /compact-model."), line(""),
            *[line(f"{i}. {m}" + ("   (same as the chat, default)" if i == 1 else "")) for i, m in enumerate(options, 1)],
            bar,
        ]))
        # a typo asks again instead of silently saving the default; Enter is the default on purpose,
        # and after three wrong answers (a script feeding junk) the default stands
        for _ in range(3):
            try:
                raw = input(f"model [1-{len(options)}, enter = 1] > ").strip()
            except (EOFError, KeyboardInterrupt):
                return None
            if not raw:
                return (provider, options[0])
            if raw.isdigit() and 1 <= int(raw) <= len(options):
                return (provider, options[int(raw) - 1])
            print(f"type a number from 1 to {len(options)}, or press Enter for 1")
        return (provider, options[0])

    return choose


def _observer(args: argparse.Namespace):
    # snippets and the todo list reach the terminal, under --json they go to stderr so stdout stays one object
    def on_event(kind: str, payload: dict[str, Any]) -> None:
        if kind == "tool_call_started":
            tell(args, f"> {payload['tool']} {payload['args']}")
        elif kind == "tool_call_finished" and not payload["ok"]:
            tell(args, f"  failed: {payload['error']}")
        elif kind == "snippet":
            nums = payload["numbers"]
            tell(args, f"--- {payload['title']} [{payload['kind']}] {payload['source']}:{nums[0]}-{nums[-1]}")
            for line in payload["lines"]:
                tell(args, line)
        elif kind == "compaction":
            tell(args, f"[{'auto ' if payload['auto'] else ''}compacted: ~{payload['before']} -> ~{payload['after']} tokens, {payload['model']}]")
        elif kind == "history_failed":
            tell(args, f"[the chat is not being saved: {payload['error']}]")
        elif kind == "compaction_failed":
            tell(args, f"[compaction failed: {payload['error']}]")
        elif kind == "todo":
            tell(args, "todo: " + "; ".join(f"[{i['status']}] {i['content']}" for i in payload["items"]))

    return on_event


def _make_runner(args: argparse.Namespace, config: HarnessConfig, root: Path):
    # strict runs commands in the configured sandbox, direct runs them locally in the project folder
    if args.mode == "direct":
        return LocalSandbox(root)
    backend = args.backend or config.sandbox.backend
    # raises early with the reason when nothing isolated is available; build_runner gets the preference itself,
    # so auto may still pick the wasm sandbox when docker is there but its image is not
    resolve_backend(backend)
    return build_runner(
        backend, root, image=config.sandbox.image, network=config.sandbox.network, limits=limits_from(config),
    )


def resolve_native(choice: str, config: HarnessConfig, provider: str) -> bool:
    # auto: native where the wire format supports it (openai, anthropic, responses), text blocks everywhere else
    if choice != "auto":
        return choice == "native"
    protocol = next((p.protocol_type for p in config.providers if p.name == provider), "")
    return protocol in ("openai", "anthropic", "openai-responses", "chatgpt")


def web_enabled(choice: str, mode: str, config: HarnessConfig) -> bool:
    # web_fetch runs on the host, so it would step around a sandbox that has the network switched off
    if choice != "auto":
        return choice == "on"
    return mode == "direct" or config.sandbox.network != "none"


def cmd_chat(args: argparse.Namespace) -> int:
    if args.events:
        # the desktop ui talks to one long-lived chat through ndjson: machine output only, failures included
        args.json = True
    root = Path(args.root).resolve()
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    if not config_path.is_file():
        return fail(args, f"no config at {config_path}, run `harness init` first", 2)
    config = load_config(config_path)
    active = config.active_providers()
    if not active:
        return fail(args, "no active providers, add one with `harness provider set`", 1)
    provider = args.provider or active[0].name
    if provider not in {p.name for p in config.providers}:
        known = ", ".join(p.name for p in config.providers)
        return fail(args, f"no provider named {provider!r} in the config, known: {known}", 2)
    provider_cfg = next((p for p in config.providers if p.name == provider), None)
    raw_mult = float(getattr(args, "multiplier", 0.0) or 0.0)
    if raw_mult < 0 or not math.isfinite(raw_mult) or raw_mult > 100:
        return fail(args, "--multiplier must be a finite number in (0, 100]", 2, reason="bad_request")
    eff_effort = str(getattr(args, "reasoning_effort", "") or "").strip()
    interactive = sys.stdin.isatty() and not is_json(args)
    # --max-agents beats the config value
    max_agents = args.max_agents if args.max_agents is not None else config.agents.max_parallel
    if not 1 <= max_agents <= 16:
        return fail(args, "--max-agents must be 1..16", 2)
    if args.context_window < 0 or 0 < args.context_window < 1000 or args.context_window > 10_000_000:
        return fail(args, "--context-window must be 0 (the provider's own) or 1000..10000000 tokens", 2)
    # --code-mode beats the config value; off unless somebody asked for it
    code_mode = config.chat.code_mode if args.code_mode is None else args.code_mode == "on"

    def make_runner(mode: str):
        return _make_runner(argparse.Namespace(**{**vars(args), "mode": mode}), config, root)

    def assemble(observer, ask, choose) -> ChatSession:
        runner = make_runner(args.mode)
        runner.start()
        registry = Registry(ToolContext(
            root=root, store=OutputStore(root / ".harness" / "outputs"), runner=runner,
            memory=memory_stores(root), ask=ask,
        ))
        register_fs(registry)
        register_patch(registry)
        register_paths(registry)
        register_shell(registry)
        register_diagnostics(registry)
        register_git(registry)
        jobs = register_jobs(registry)
        if web_enabled(args.web, args.mode, config):
            register_web(registry)
        register_interact(registry)
        register_agents(registry)
        # run_script itself is added only when code mode is switched on, so a chat without it keeps its tools and prompt
        register_codemode(registry, config.chat.code_mode_timeout_s, config.chat.code_mode_max_calls)

        register_share(registry)
        # external servers are optional: no mcp.json means no mcp tools, a broken entry only warns
        specs, mcp_warnings = load_all_specs(project_root=root)
        for warning in mcp_warnings:
            tell(args, f"mcp warning: {warning}")
        manager = McpManager(specs)
        if specs:
            register_mcp(registry, manager)
        # the chat is also saved in the project database so later chats can search it, --history off skips that
        chats = ChatStore(root / config.database.path) if args.history == "on" else None
        session_id = chats.new_session() if chats else ""
        if chats and chats.sessions(1):
            register_chats(registry, chats, session_id)
        if session_id:
            tell(args, f"[{session_id}]")
        skills = skill_manager(root)
        if any(s.status == "on" for s in skills.skills):
            register_skills(registry, skills)
        commands = load_commands(command_dirs(root))
        # commands of enabled plugins are namespaced "plugin:command", so they never collide with the person's own
        from harness.plugins import plugin_commands

        commands.update(plugin_commands())
        loop = ChatLoop(
            gateway=build_gateway(config, root), provider=provider,
            model=resolve_model(config, provider, args.model), registry=registry, max_steps=int(args.max_steps),
            observer=observer, native=resolve_native(args.tools, config, provider), skills=skills,
            window=resolve_window(args.context_window, config, provider), auto_compact=args.auto_compact == "on",
            mcp=manager, compact_target=load_compact_target(), save_compact_target=save_compact_target,
            chats=chats, session=session_id, choose_compact_target=choose, max_agents=max_agents,
            model_multiplier=raw_mult if raw_mult > 0 else 1.0,
            model_multipliers={} if raw_mult > 0 else dict(provider_cfg.model_multipliers if provider_cfg else {}),
            reasoning_effort=eff_effort,
        )
        session = ChatSession(loop, registry, runner, jobs, manager, skills, commands, chats, session_id, provider, args.mode)
        if getattr(runner, "note", ""):
            session.notices.append(runner.note)
        if code_mode:
            reason = loop.set_code_mode(True)
            if reason:
                session.notices.append(reason)
        return session

    no_isolation = "; or pass --mode direct to run commands without isolation"
    if args.events:
        from harness.tools.events import run_events

        try:
            return run_events(assemble, make_runner)
        except RuntimeError as exc:
            return fail(args, f"{exc}{no_isolation}", 2)
    # a person at a terminal gets the full repl: colors, spinner, Tab, history, Ctrl+C that stops a turn
    # both ends must be a terminal: a CI runner can report a tty on stdout alone, and a pipe wants plain lines
    term = Term() if interactive and sys.stdout.isatty() else None
    observer = make_terminal_observer(term) if term is not None else _observer(args)

    def ask(questions: list[dict[str, Any]]) -> dict[str, str] | None:
        # the spinner must not draw over the question the person is answering
        if term is None:
            return _ask_terminal(questions)
        term.pause()
        try:
            return _ask_terminal(questions)
        finally:
            term.resume()

    try:
        session = assemble(observer, ask if interactive else None, None)
    except RuntimeError as exc:
        return fail(args, f"{exc}{no_isolation}", 2)
    loop, registry, skills, commands = session.loop, session.registry, session.skills, session.commands
    for note in session.notices:
        tell(args, f"[{note}]")
    if interactive:
        loop.choose_compact_target = make_compact_chooser(loop.gateway, provider, loop.model)
    if args.mode == "direct":
        tell(args, "mode direct: commands run on this machine without isolation")
    replies: list[str] = []
    cancel = threading.Event()
    loop.cancel = cancel

    def turn(text: str) -> str:
        # /skill:name, /command and @file become the text the model gets, the typed text stays what was typed
        expanded, notes = expand_input(text, registry.ctx, skills, commands)
        for note in notes:
            if term is not None:
                term.line(f"  [{note}]", "dim")
            else:
                tell(args, f"[{note}]")
        replies.append(loop.send(text, expanded if expanded != text else None))
        return replies[-1]

    def command(name: str, rest: str) -> str | None:
        # built-ins of the repl; None hands the text on to expand_input (skills, the person's commands, typos)
        if name == "help":
            return repl_help([(n, d or "command") for n, (d, _) in sorted(commands.items())])
        if name == "model":
            if rest:
                loop.model = resolve_model(config, provider, rest)
            return f"model: {provider}/{loop.model}"
        if name == "tools":
            return ", ".join(registry.names())
        if name == "context":
            return loop.context_report().render()
        if name == "compact":
            try:
                return loop.compact(rest)
            except ChatLoopError as exc:
                return str(exc)
        if name == "compact-model":
            loop.compact_target = None
            loop.choose_compact_target = make_compact_chooser(loop.gateway, provider, loop.model)
            return "compaction model: {}/{}".format(*loop._target())
        if name == "clear":
            # the saved copy in the project database stays, only what the model reads is dropped
            loop.history.clear()
            loop.typed.clear()
            loop.measured = 0
            return "conversation cleared, the model starts from scratch"
        if name == "skills":
            _print_skills(args, skills)
            return ""
        if name == "code-mode":
            want = rest or ("off" if loop.code_mode else "on")
            if want not in ("on", "off"):
                return "usage: /code-mode on|off"
            reason = loop.set_code_mode(want == "on")
            return f"[{reason}]" if reason else f"code mode {want}"
        if name == "usage":
            kinds: dict[str, list[int]] = {}
            for row in loop.usage_log:
                bucket = kinds.setdefault(row.get("kind", "chat"), [0, 0, 0])
                bucket[0] += 1
                bucket[1] += row.get("input", 0)
                bucket[2] += row.get("output", 0)
            rows = [f"tokens: in {loop.prompt_tokens}, out {loop.completion_tokens}"]
            rows += [f"  {kind}: {n} calls, in {i}, out {o}" for kind, (n, i, o) in sorted(kinds.items())]
            return "\n".join(rows)
        return None

    def slash_names() -> list[str]:
        names = [n for n, _, _ in REPL_COMMANDS] + ["quit"]
        names += [f"skill:{s.name}" for s in skills.skills if s.status == "on"]
        return names + sorted(commands)

    spent = {"in": 0, "out": 0}

    def status(seconds: float) -> str:
        # one dim line after every answer: what it cost and how full the context is
        report = loop.context_report()
        pct = 100 * report.used / report.window if report.window else 0
        line = (f"{loop.model} · {seconds:.1f}s · in {short_tokens(loop.prompt_tokens - spent['in'])} "
                f"out {short_tokens(loop.completion_tokens - spent['out'])} · context {pct:.0f}%")
        spent["in"], spent["out"] = loop.prompt_tokens, loop.completion_tokens
        return line

    hooks = ReplHooks(
        turn=turn, command=command, complete_slash=slash_names,
        complete_file=lambda q: [f["path"] for f in complete_files(root, q)], status=status, cancel=cancel,
        history_path=harness_home() / "chat_history",
        banner=[f"isocode chat · {provider}/{loop.model} · {args.mode} · {root}",
                "/help lists commands · Tab completes /commands and @files · Ctrl+C stops an answer · Ctrl+D leaves"],
    )

    try:
        if args.message:
            if term is not None:
                term.busy("thinking")
            try:
                reply = turn(args.message)
            finally:
                if term is not None:
                    term.idle()
            tell(args, reply)
        elif interactive:
            run_terminal(term or Term(color=False), hooks)
        else:
            run_plain(hooks, lambda text: tell(args, text))
    except InputError as exc:
        return fail(args, str(exc), 2)
    except (ChatLoopError, ProviderError) as exc:
        return fail(args, str(exc), 1)
    finally:
        session.close()
    if is_json(args):
        emit_ok({"replies": replies, "prompt_tokens": loop.prompt_tokens, "completion_tokens": loop.completion_tokens,
                 "weighted_tokens": loop.weighted_tokens, "cost_multiplier": loop.multiplier_for(loop.model),
                 "context": loop.context_report().as_dict(), "chat": session.session_id})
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
    chat_p.add_argument("--tools", choices=("auto", "native", "text"), default="auto",
                        help="auto: native tool calls for openai and anthropic providers, text blocks otherwise")
    chat_p.add_argument("--web", choices=("auto", "on", "off"), default="auto",
                        help="web_fetch and web_search: auto is on in direct mode and where the sandbox network is not none")
    chat_p.add_argument("--context-window", default=0, type=int, help="tokens the model reads at once, default from the provider config")
    chat_p.add_argument("--multiplier", default=0.0, type=float, help="cost multiplier for weighted token accounting (0: from provider config)")
    chat_p.add_argument("--reasoning-effort", default="", help="reasoning effort hint (none, low, medium, high, max, xhigh)")
    chat_p.add_argument("--auto-compact", choices=("on", "off"), default="on")
    chat_p.add_argument("--history", choices=("on", "off"), default="on", help="save this chat in the project database for chat_search")
    chat_p.add_argument("--max-steps", default=MAX_STEPS, type=int)
    chat_p.add_argument("--max-agents", default=None, type=int, metavar="N",
                        help="sub-agents running at once, 1..16, default from agents.max_parallel in the config (3)")
    chat_p.add_argument("--code-mode", choices=("on", "off"), default=None, dest="code_mode",
                        help="code mode: the model writes python scripts that call the tools, default from chat.code_mode in the config (off)")
    chat_p.add_argument("--events", action="store_true",
                        help="ndjson events on stdout and json commands on stdin, for the desktop ui (docs/UI_EVENTS.md)")
    chat_p.set_defaults(func=cmd_chat)


def _store_for(args: argparse.Namespace, entry_id: str) -> MemoryStore:
    # the id prefix names the scope: g1 is global, p3 is project
    scope = {"g": "global", "p": "project"}.get(entry_id[:1])
    if scope is None:
        raise KeyError(f"bad memory id: {entry_id}, expected g<N> or p<N>")
    return memory_stores(Path(args.root).resolve())[scope]


def cmd_memory_list(args: argparse.Namespace) -> int:
    stores = memory_stores(Path(args.root).resolve())
    rows = [e for s in SCOPES if args.scope in ("all", s) for e in stores[s].list(enabled_only=not args.all)]
    if is_json(args):
        emit_ok({"entries": [e.__dict__ for e in rows]})
        return 0
    for e in rows:
        tag = "user" if e.source == "user_said" else "inferred"
        tell(args, f"{e.id} [{e.scope}, {tag}{'' if e.enabled else ', off'}] {e.text}")
        if e.quote:
            tell(args, f"     you said: \"{e.quote}\"")
    return 0


def cmd_memory_add(args: argparse.Namespace) -> int:
    # an entry typed by the person is their own words, no quote needed
    store = memory_stores(Path(args.root).resolve())[args.scope]
    try:
        entry = store.add(args.text, "user_said")
    except ValueError as exc:
        return fail(args, str(exc), 2)
    if is_json(args):
        emit_ok({"entry": entry.__dict__})
    else:
        tell(args, f"added {entry.id}")
    return 0


def cmd_memory_change(args: argparse.Namespace) -> int:
    # edit, on, off and rm share one path: find the store by id prefix, apply, report
    try:
        store = _store_for(args, args.id)
        if args.action == "rm":
            store.delete(args.id)
            entry = None
        else:
            entry = store.update(args.id, text=getattr(args, "text", None), enabled={"on": True, "off": False}.get(args.action))
    except (KeyError, ValueError) as exc:
        return fail(args, str(exc.args[0]), 2)
    if is_json(args):
        emit_ok({"entry": entry.__dict__ if entry else None, "removed": args.id if entry is None else ""})
    else:
        tell(args, f"{args.action} {args.id}: done")
    return 0


def register_memory_commands(memory_sub, json_parent=None) -> None:
    # the person's side of memory: list it, add to it, fix it, switch entries off or delete them
    parents = [json_parent] if json_parent is not None else []

    def base(name: str, help_text: str) -> argparse.ArgumentParser:
        p = memory_sub.add_parser(name, help=help_text, parents=parents)
        p.add_argument("--root", default=".", help="project root, project memory lives there")
        return p

    list_p = base("list", "show saved memory with where each entry came from")
    list_p.add_argument("--scope", choices=("all", *SCOPES), default="all")
    list_p.add_argument("--all", action="store_true", help="include switched off entries")
    list_p.set_defaults(func=cmd_memory_list)
    add_p = base("add", "add an entry in your own words")
    add_p.add_argument("--scope", choices=SCOPES, required=True)
    add_p.add_argument("--text", required=True)
    add_p.set_defaults(func=cmd_memory_add)
    for action, help_text in (("edit", "change an entry text"), ("on", "switch an entry on"),
                              ("off", "switch an entry off"), ("rm", "delete an entry")):
        p = base(action, help_text)
        p.add_argument("id", help="g<N> for global, p<N> for project")
        if action == "edit":
            p.add_argument("--text", required=True)
        p.set_defaults(func=cmd_memory_change, action=action)


def cmd_mcp_check(args: argparse.Namespace) -> int:
    # needs no config and no db: only $HARNESS_HOME/mcp.json, so it works in any folder
    from harness.mcp.servers import mcp_config_path, probe_servers

    rows, warnings = probe_servers(project_root=Path(args.root))
    for warning in warnings:
        tell(args, f"warning: {warning}")
    if not rows:
        tell(args, f"no mcp servers configured in {mcp_config_path()}")
    for row in rows:
        detail = f", {row['tools']} tools" if row["tools"] is not None else ""
        tell(args, f"{row['name']}: {row['state']}{detail}{' - ' + row['error'] if row['error'] else ''}")
    if is_json(args):
        emit_ok({"servers": rows, "warnings": warnings})
    # a server that is down is the whole point of asking, so here it does turn the exit code red
    return 1 if any(r["state"] == "down" for r in rows) else 0


def cmd_mcp_edit(args: argparse.Namespace) -> int:
    # list, add, remove, on and off all work on the user-level mcp.json and never start a server
    try:
        if args.mcp_action == "add" and args.from_catalog:
            return _mcp_add_catalog(args)
        if args.mcp_action == "add":
            if not args.name:
                return fail(args, "give a server NAME or use --from-catalog ID", 2)
            env = _pairs(args, "--env", args.env)
            headers = _pairs(args, "--header", args.header)
            if env is None or headers is None:
                return 2
            if bool(args.command) == bool(args.url):
                return fail(args, "give exactly one of --command (stdio) and --url (http)", 2)
            add_server(args.name, args.command, list(args.arg), env, float(args.timeout),
                       url=args.url, headers=headers, kind=args.type)
        elif args.mcp_action == "remove":
            remove_server(args.name)
        elif args.mcp_action in ("on", "off"):
            set_server_enabled(args.name, args.mcp_action == "on")
        # a broken mcp.json is the person's file to fix: say where, do not crash on the listing either
        rows = list_raw()
    except (ValueError, KeyError) as exc:
        return fail(args, str(exc.args[0]), 2)
    project = _project_info(args) if args.mcp_action == "list" else None
    if is_json(args):
        emit_ok({"servers": rows, **({"project": project} if project else {})})
    else:
        for r in rows:
            where = r["url"] if r["transport"] != "stdio" else f"{r['command']} {' '.join(r['args'])}"
            tell(args, f"{r['name']}: {'on' if r['enabled'] else 'off'}, {where}".rstrip())
        if not rows:
            tell(args, "no mcp servers configured")
        if project:
            tell(args, f"project {project['path']}: {project['state']}, servers {', '.join(project['servers']) or 'none'}")
    return 0


def _mcp_add_catalog(args: argparse.Namespace) -> int:
    # a catalog entry is written as is; a missing tool or secret only warns, the file is still valid
    from harness.mcp.catalog import add_from_catalog

    if args.name and args.name_flag and args.name != args.name_flag:
        return fail(args, "give the name once: NAME or --name", 2)
    if args.command or args.url or args.header or args.arg or args.env or args.type:
        return fail(args, "--from-catalog takes no --command, --url, --header, --arg, --env or --type", 2)
    try:
        result = add_from_catalog(args.from_catalog, args.name_flag or args.name)
    except (ValueError, KeyError) as exc:
        return fail(args, str(exc.args[0]), 2)
    rows = list_raw()
    if is_json(args):
        emit_ok({"added": {"id": result["id"], "name": result["name"]}, "warnings": result["warnings"], "servers": rows})
    else:
        tell(args, f"added {result['name']} from the catalog ({result['id']})")
        for warning in result["warnings"]:
            tell(args, f"warning: {warning}")
    return 0


def cmd_mcp_catalog(args: argparse.Namespace) -> int:
    # nothing is started: the catalog, what this machine has for it and what mcp.json already holds
    from harness.mcp.catalog import catalog_rows

    rows = catalog_rows()
    if is_json(args):
        emit_ok({"catalog": rows})
        return 0
    for row in rows:
        state = "added" if row["added"] else "ready" if row["available"] else f"needs {', '.join(row['missing'])}"
        tell(args, f"{row['id']}: {state} ({row['transport']}), {row['description']}")
        for secret in row["secrets"]:
            tell(args, f"  {secret['var']}: {'set' if secret['set'] else 'not set'}, {secret['hint']}")
    return 0


def _pairs(args: argparse.Namespace, flag: str, items: list[str]) -> dict[str, str] | None:
    out: dict[str, str] = {}
    for pair in items:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            fail(args, f"{flag} expects KEY=VALUE, got {key or pair!r}", 2)
            return None
        out[key] = value
    return out


def _project_info(args: argparse.Namespace) -> dict[str, Any] | None:
    # the project .mcp.json next to --root: its trust state and server names, nothing is started
    from harness.mcp.trust import trust_state

    state = trust_state(args.root)
    if state["state"] == "no_file":
        return None
    try:
        names = sorted((json.loads(Path(state["path"]).read_text(encoding="utf-8")).get("mcpServers") or {}))
    except (ValueError, OSError, AttributeError):
        names = []
    return {"root": state["root"], "path": state["path"], "state": state["state"], "servers": names}


def cmd_mcp_import(args: argparse.Namespace) -> int:
    from harness.mcp.importer import import_servers

    try:
        result = import_servers(args.source, Path(args.project) if args.project else None, args.dry_run, args.replace)
    except ValueError as exc:
        return fail(args, str(exc), 2)
    if is_json(args):
        emit_ok(result)
    else:
        verb = "would import" if args.dry_run else "imported"
        tell(args, f"{verb}: {', '.join(result['imported'] + result['replaced']) or 'nothing'}")
        for item in result["skipped"]:
            tell(args, f"skipped {item['name']}: {item['reason']}")
        for warning in result["warnings"]:
            tell(args, f"warning: {warning}")
    return 0


def cmd_mcp_trust(args: argparse.Namespace) -> int:
    from harness.mcp.trust import trust_project, untrust_project

    try:
        if args.mcp_action == "trust":
            state = trust_project(args.root_path)
        else:
            removed = untrust_project(args.root_path)
            state = {"root": str(Path(args.root_path).resolve()), "state": "untrusted" if removed else "unknown"}
            if not removed:
                return fail(args, f"{state['root']} was not trusted", 2)
    except ValueError as exc:
        return fail(args, str(exc), 2)
    if is_json(args):
        emit_ok({"project": {k: state[k] for k in ("root", "state")}})
    else:
        tell(args, f"{state['root']}: {state['state']}")
    return 0


def cmd_compact_model(args: argparse.Namespace) -> int:
    # the model that writes the compaction summary, chosen once and kept in $HARNESS_HOME/compact.json
    if args.compact_action == "set":
        if args.clear:
            _compact_state_path().unlink(missing_ok=True)
        elif args.provider and args.model:
            save_compact_target(args.provider, args.model)
        else:
            return fail(args, "set needs --provider and --model, or --clear", 2)
    target = load_compact_target()
    value = {"provider": target[0], "model": target[1]} if target else None
    if is_json(args):
        emit_ok({"compact_model": value})
    else:
        tell(args, f"{value['provider']}/{value['model']}" if value else "same as the chat")
    return 0


def cmd_files(args: argparse.Namespace) -> int:
    from harness.tools.files import FileOpenError, complete_files, open_project_file

    action = getattr(args, "files_action", None)
    if action:
        try:
            info = open_project_file(Path(args.root), args.path, action)
        except FileOpenError as exc:
            return fail(args, str(exc), 2)
        if is_json(args):
            emit_ok(info)
        else:
            tell(args, f"{info['action']}: {info['path']} ({info['opener']})")
        return 0

    items = complete_files(Path(args.root), args.query, args.limit)
    if is_json(args):
        emit_ok({"items": items})
    else:
        for item in items:
            tell(args, item["path"])
    return 0


def register_misc_commands(sub, json_parent=None) -> None:
    parents = [json_parent] if json_parent is not None else []
    cm = sub.add_parser("compact-model", help="the model that writes compaction summaries", parents=parents)
    cm_sub = cm.add_subparsers(dest="compact_action", required=True)
    get_p = cm_sub.add_parser("get", help="show the saved choice", parents=parents)
    get_p.set_defaults(func=cmd_compact_model)
    set_p = cm_sub.add_parser("set", help="save a choice, or --clear to use the chat model again", parents=parents)
    set_p.add_argument("--provider", default="")
    set_p.add_argument("--model", default="")
    set_p.add_argument("--clear", action="store_true")
    set_p.set_defaults(func=cmd_compact_model)
    files_p = sub.add_parser("files", help="project file names that match a query, for @mention completion", parents=parents)
    files_p.add_argument("--root", default=".")
    files_p.add_argument("--query", default="")
    files_p.add_argument("--limit", type=int, default=20)
    files_p.set_defaults(func=cmd_files)
    # open and reveal reuse --root: SUPPRESS keeps a --root given before the action from being reset
    files_sub = files_p.add_subparsers(dest="files_action", metavar="{open,reveal}")
    for name, text in (("open", "open a project file in the system app"), ("reveal", "show a project file in the file manager")):
        p = files_sub.add_parser(name, help=text, parents=parents)
        p.add_argument("path", metavar="PATH", help="path relative to the project root")
        p.add_argument("--root", default=argparse.SUPPRESS)
        p.set_defaults(func=cmd_files)


def register_mcp_commands(sub, json_parent=None) -> None:
    parents = [json_parent] if json_parent is not None else []
    mcp_p = sub.add_parser("mcp", help="external mcp servers from $HARNESS_HOME/mcp.json")
    mcp_sub = mcp_p.add_subparsers(dest="mcp_cmd", required=True)
    check_p = mcp_sub.add_parser("check", help="start every enabled server once and list its tools", parents=parents)
    check_p.add_argument("--root", default=".", help="project folder whose trusted .mcp.json is included")
    check_p.set_defaults(func=cmd_mcp_check)
    list_p = mcp_sub.add_parser("list", help="configured servers as written in mcp.json, nothing is started", parents=parents)
    list_p.add_argument("--root", default=".", help="project folder whose .mcp.json trust state is shown")
    list_p.set_defaults(func=cmd_mcp_edit, mcp_action="list")
    add_p = mcp_sub.add_parser("add", help="add a stdio or http server to mcp.json", parents=parents)
    add_p.add_argument("name", nargs="?", default="")
    add_p.add_argument("--from-catalog", default="", metavar="ID", help="add a ready-made server, see: harness mcp catalog")
    add_p.add_argument("--name", dest="name_flag", default="", help="name in mcp.json for --from-catalog, default is the catalog id")
    add_p.add_argument("--command", default="", help="program to start, for example npx (stdio)")
    add_p.add_argument("--url", default="", help="streamable http endpoint, instead of --command")
    add_p.add_argument("--header", action="append", default=[], help="KEY=VALUE for --url, a secret must be written like Bearer ${TOKEN}")
    add_p.add_argument("--type", default="", choices=["", "stdio", "http", "sse"], help="transport, guessed from --command or --url")
    add_p.add_argument("--arg", action="append", default=[], help="one argument, repeat for several")
    add_p.add_argument("--env", action="append", default=[], help="KEY=VALUE, a value like ${VAR} reads your shell")
    add_p.add_argument("--timeout", type=float, default=30)
    add_p.set_defaults(func=cmd_mcp_edit, mcp_action="add")
    catalog_p = mcp_sub.add_parser("catalog", help="ready-made servers and what this machine needs for them", parents=parents)
    catalog_p.set_defaults(func=cmd_mcp_catalog)
    import_p = mcp_sub.add_parser("import", help="copy servers from Claude Code or Codex into mcp.json", parents=parents)
    import_p.add_argument("source", choices=["claude", "codex"])
    import_p.add_argument("--project", default="", help="also take the servers of this project (claude only)")
    import_p.add_argument("--dry-run", action="store_true", help="show what would be copied, write nothing")
    import_p.add_argument("--replace", action="store_true", help="overwrite servers that already exist")
    import_p.set_defaults(func=cmd_mcp_import)
    for action in ("trust", "untrust"):
        p = mcp_sub.add_parser(action, help=f"{action} the .mcp.json of a project folder", parents=parents)
        p.add_argument("root_path", metavar="ROOT")
        p.set_defaults(func=cmd_mcp_trust, mcp_action=action)
    for action in ("remove", "on", "off"):
        p = mcp_sub.add_parser(action, help=f"{action} a server in mcp.json", parents=parents)
        p.add_argument("name")
        p.set_defaults(func=cmd_mcp_edit, mcp_action=action)


def _skill_row(skill) -> dict[str, Any]:
    return {"name": skill.name, "status": skill.status, "source": skill.source, "auto": skill.auto,
            "description": skill.description, "path": str(skill.path), "error": skill.error,
            "listing_tokens": skill.listing_tokens, "body_tokens": skill.body_tokens,
            "root": skill.root, "plugin": skill.plugin, "user_invocable": skill.user_invocable,
            "allowed_tools": skill.extra.get("allowed-tools"), "model": skill.extra.get("model"),
            "argument_hint": skill.extra.get("argument-hint")}


def _print_skills(args: argparse.Namespace, manager: SkillManager) -> None:
    if not manager.skills:
        tell(args, "no skills found, see harness skill roots")
    for s in manager.skills:
        extra = f" - {s.error}" if s.error else ""
        manual = "" if s.auto else ", manual only"
        tell(args, f"{s.name} [{s.status}{manual}] {s.source}, ~{s.listing_tokens} tokens listed, ~{s.body_tokens} when loaded{extra}")


def cmd_skill(args: argparse.Namespace) -> int:
    manager = skill_manager(Path(args.root).resolve())
    if args.skill_cmd == "list":
        if is_json(args):
            emit_ok({"skills": [_skill_row(s) for s in manager.skills]})
        else:
            _print_skills(args, manager)
        return 0
    if args.skill_cmd == "check":
        bad = [s for s in manager.skills if s.status == "invalid"]
        if is_json(args):
            # ok mirrors the exit code: a check that found invalid skills did not pass
            emit_ok({"skills": [_skill_row(s) for s in manager.skills], "invalid": len(bad), **({"ok": False} if bad else {})})
        else:
            _print_skills(args, manager)
        return 1 if bad else 0
    if args.skill_cmd == "roots":
        return _cmd_skill_roots(args, manager)
    try:
        if args.skill_cmd == "show":
            skill = manager.get(args.name)
            text = manager.load(args.name, by_person=True) if skill.status == "on" else skill.description
            if is_json(args):
                emit_ok({"skill": _skill_row(skill), "text": text})
            else:
                tell(args, text)
        else:
            manager.set_enabled(args.name, args.skill_cmd == "on")
            if is_json(args):
                emit_ok({"skill": _skill_row(manager.get(args.name))})
            else:
                tell(args, f"{args.skill_cmd} {args.name}: done")
    except (KeyError, ValueError) as exc:
        return fail(args, str(exc.args[0]), 2)
    return 0


def _cmd_skill_roots(args: argparse.Namespace, manager: SkillManager) -> int:
    # roots list shows every folder skills are read from, on and off switch one by id
    if args.action:
        if not args.id:
            return fail(args, f"roots {args.action} needs a root id", 2)
        try:
            manager.set_root_enabled(args.id, args.action == "on")
        except KeyError as exc:
            return fail(args, str(exc.args[0]), 2)
    rows = manager.root_rows()
    if is_json(args):
        emit_ok({"roots": rows})
    else:
        for r in rows:
            found = "" if r["exists"] else ", folder missing"
            tell(args, f"{r['id']} [{'on' if r['enabled'] else 'off'}] {r['skills']} skills, {r['path']}{found}")
    return 0


def register_skill_commands(sub, json_parent=None) -> None:
    parents = [json_parent] if json_parent is not None else []
    skill_p = sub.add_parser("skill", help="skills: SKILL.md folders the model can load on demand")
    skill_sub = skill_p.add_subparsers(dest="skill_cmd", required=True)
    for name, help_text, needs_name in (("list", "skills with status and token cost", False),
                                        ("check", "validate every skill, exit 1 if one is invalid", False),
                                        ("show", "print one skill as the model gets it", True),
                                        ("on", "switch a skill on", True), ("off", "switch a skill off", True)):
        p = skill_sub.add_parser(name, help=help_text, parents=parents)
        p.add_argument("--root", default=".", help="project root, project skills live in <root>/.harness/skills")
        if needs_name:
            p.add_argument("name")
        p.set_defaults(func=cmd_skill)
    roots_p = skill_sub.add_parser("roots", help="folders skills are read from: list them, or switch one on or off", parents=parents)
    roots_p.add_argument("--root", default=".", help="project root, project skills live in <root>/.harness/skills")
    roots_p.add_argument("action", nargs="?", choices=["on", "off"])
    roots_p.add_argument("id", nargs="?", help="root id from the list, for example claude")
    roots_p.set_defaults(func=cmd_skill)


def _chat_store(args: argparse.Namespace) -> ChatStore:
    root = Path(args.root).resolve()
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    config = load_config(config_path) if config_path.is_file() else HarnessConfig()
    return ChatStore(Path(args.db) if args.db else root / config.database.path)


def cmd_chats(args: argparse.Namespace) -> int:
    store = _chat_store(args)
    try:
        if args.chats_cmd == "list":
            rows = store.sessions(args.limit)
            if is_json(args):
                emit_ok({"chats": rows})
            for r in rows:
                tell(args, f"{r['id']} {str(r['started'])[:16]} {r['messages']} messages  {r['title']}")
            if not rows:
                tell(args, "no saved chats in this project")
        elif args.chats_cmd == "search":
            hits = store.search(args.query, limit=args.limit)
            if is_json(args):
                emit_ok({"hits": hits})
            for h in hits:
                tell(args, f"{h['chat']} {str(h['when'])[:16]} {h['role']}: {h['snippet'][:160]} (line {h['line']})")
            if not hits:
                tell(args, "no past chats match")
        elif args.chats_cmd == "show":
            session = normalize(args.id)
            lines, _ = store.transcript(session)
            if not lines:
                return fail(args, f"unknown chat {session}", 2)
            a, _, b = args.lines.partition("-")
            if not (a.isdigit() and b.isdigit() and 1 <= int(a) <= int(b)):
                return fail(args, "--lines must look like 1-120", 2)
            shown = lines[int(a) - 1:int(b)]
            if is_json(args):
                emit_ok({"chat": session, "total_lines": len(lines), "from": int(a), "lines": shown})
            else:
                for n, line in enumerate(shown, int(a)):
                    tell(args, f"{n}: {line}")
        else:
            session = normalize(args.id)
            removed = store.delete(session)
            if not removed:
                return fail(args, f"unknown chat {session}", 2)
            if is_json(args):
                emit_ok({"removed": session, "messages": removed})
            else:
                tell(args, f"removed {session} ({removed} messages)")
    except ValueError as exc:
        return fail(args, str(exc), 2)
    return 0


def register_chats_commands(sub, json_parent=None) -> None:
    parents = [json_parent] if json_parent is not None else []
    chats_p = sub.add_parser("chats", help="chats saved in this project")
    chats_sub = chats_p.add_subparsers(dest="chats_cmd", required=True)
    for name, help_text in (("list", "saved chats, newest first"), ("search", "search saved chats by words"),
                            ("show", "print a saved chat with line numbers"), ("rm", "delete one saved chat")):
        p = chats_sub.add_parser(name, help=help_text, parents=parents)
        p.add_argument("--root", default=".")
        p.add_argument("--config", default=None)
        p.add_argument("--db", default=None)
        if name == "search":
            p.add_argument("query")
        if name in ("show", "rm"):
            p.add_argument("id", help="chat:xxxxxxxx")
        if name == "show":
            p.add_argument("--lines", default="1-120")
        if name in ("list", "search"):
            p.add_argument("--limit", type=int, default=30 if name == "list" else 8)
        p.set_defaults(func=cmd_chats)
