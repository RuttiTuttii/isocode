"""interactive terminal for harness chat: line editing, history, completion, slash commands, a live status while the model works.

the plain path (stdin is a pipe) keeps the old contract: one line per message, "> " prompt, /exit or end of input leaves.
the terminal path adds readline, colors (off with NO_COLOR or TERM=dumb), a spinner with the elapsed time, Ctrl+C that
stops the running turn instead of killing the chat, multi-line input and a one-line status after every answer.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TextIO

from harness.providers.base import ProviderError
from harness.tools.inputs import InputError
from harness.tools.loop import ChatLoopError, ChatStopped

try:  # readline is missing on windows and in some embedded pythons, the chat works without it
    import readline
except ImportError:  # pragma: no cover - depends on the platform
    readline = None  # type: ignore[assignment]

HISTORY_LIMIT = 1000
SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
ARGS_CHARS = 120

# name, arguments, what it does; the order is the order of /help
COMMANDS: tuple[tuple[str, str, str], ...] = (
    ("help", "", "this list"),
    ("model", "[name]", "show the model or switch to another one of this provider"),
    ("tools", "", "list the tools the model can call"),
    ("context", "", "show what fills the context window"),
    ("compact", "[focus]", "summarize the older messages"),
    ("compact-model", "", "choose the model that writes the summary"),
    ("clear", "", "forget the conversation, keep the saved chat"),
    ("skills", "", "list the skills"),
    ("code-mode", "[on|off]", "let the model work through python scripts"),
    ("usage", "", "tokens spent in this chat"),
    ("exit", "", "leave (also /quit, Ctrl+D)"),
)

STYLES = {
    "dim": "2", "bold": "1", "red": "31", "green": "32", "yellow": "33", "blue": "34", "magenta": "35", "cyan": "36",
}


def use_color(stream: TextIO) -> bool:
    # https://no-color.org: any non-empty NO_COLOR turns colors off
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def short_tokens(n: int) -> str:
    return f"{n / 1000:.1f}k" if n >= 1000 else str(n)


def short_args(args: str) -> str:
    # one line of arguments: the json of the call without braces, cut to fit a terminal row
    text = args.strip()
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            text = " ".join(f"{k}={json.dumps(v, ensure_ascii=False)}" for k, v in data.items())
    except ValueError:
        pass
    text = " ".join(text.split())
    return text if len(text) <= ARGS_CHARS else text[: ARGS_CHARS - 1] + "…"


class Term:
    """one writer for the chat output: keeps lines whole across threads and draws the spinner under them."""

    def __init__(self, out: TextIO | None = None, color: bool | None = None):
        self.out = out or sys.stdout
        self.color = use_color(self.out) if color is None else color
        self._lock = threading.RLock()
        self._status = ""
        self._started = 0.0
        self._paused = 0
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def paint(self, text: str, *styles: str) -> str:
        if not self.color or not styles:
            return text
        codes = ";".join(STYLES[s] for s in styles)
        return f"\033[{codes}m{text}\033[0m"

    def prompt(self, text: str, *styles: str) -> str:
        # readline counts the escape codes as printed width unless they sit between \001 and \002
        if not self.color or not styles:
            return text
        codes = ";".join(STYLES[s] for s in styles)
        return f"\001\033[{codes}m\002{text}\001\033[0m\002"

    def _clear(self) -> None:
        if self.color and self._status:
            self.out.write("\r\033[K")

    def line(self, text: str = "", *styles: str) -> None:
        with self._lock:
            self._clear()
            self.out.write(self.paint(text, *styles) + "\n")
            self._draw()
            self.out.flush()

    def _draw(self) -> None:
        if not (self.color and self._status) or self._paused:
            return
        elapsed = time.monotonic() - self._started
        frame = SPINNER[int(elapsed * 10) % len(SPINNER)]
        self.out.write("\r\033[K" + self.paint(f"{frame} {self._status} {elapsed:.0f}s · Ctrl+C stops", "dim"))
        self.out.flush()

    def busy(self, status: str) -> None:
        # the spinner only exists on a color terminal, a pipe or a dumb terminal gets plain lines
        with self._lock:
            if not self._status:
                self._started = time.monotonic()
            self._status = status
        if self.color and self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._spin, daemon=True)
            self._thread.start()

    def idle(self) -> None:
        with self._lock:
            self._clear()
            self._status = ""
            self.out.flush()
        if self._thread is not None:
            self._stop.set()
            self._thread.join(timeout=1)
            self._thread = None

    def pause(self) -> None:
        # while the person types an answer to ask_user the spinner must not draw over the prompt
        with self._lock:
            self._clear()
            self._paused += 1
            self.out.flush()

    def resume(self) -> None:
        with self._lock:
            self._paused = max(0, self._paused - 1)

    def _spin(self) -> None:
        while not self._stop.wait(0.1):
            with self._lock:
                if self._status and not self._paused:
                    self._draw()


def make_terminal_observer(term: Term) -> Callable[[str, dict[str, Any]], None]:
    """renders loop events as terminal lines; sub-agent events are indented under their agent."""

    def on_event(kind: str, payload: dict[str, Any]) -> None:
        pad = "    " if payload.get("agent_id") and kind not in ("agent_started", "agent_finished") else "  "
        if kind == "tool_call_started":
            term.line(f"{pad}● {payload['tool']} " + term.paint(short_args(str(payload.get("args", ""))), "dim"), "cyan")
            term.busy(f"{payload['tool']}")
        elif kind == "tool_call_finished":
            if not payload.get("ok"):
                term.line(f"{pad}  ✗ {payload.get('error', '')}", "red")
            term.busy("thinking")
        elif kind == "text_delta" and not payload.get("final") and not payload.get("agent_id"):
            # what the model says between tool calls; the final answer is printed once the turn ends
            for row in str(payload.get("text", "")).splitlines():
                term.line(f"  {row}", "dim")
        elif kind == "agent_started":
            term.line(f"  ↳ agent {payload.get('kind', '')}: {payload.get('description', '')}", "magenta")
        elif kind == "agent_finished":
            state = "done" if payload.get("ok") else f"failed: {payload.get('error', '')}"
            term.line(f"  ↳ agent {payload.get('agent_id', '')} {state}, {payload.get('tool_calls', 0)} calls, "
                      f"{payload.get('seconds', 0)} s", "magenta" if payload.get("ok") else "red")
        elif kind == "script_started":
            term.line(f"  ⧉ script, {payload.get('tools', 0)} tools available", "blue")
            for row in str(payload.get("code", "")).splitlines()[:12]:
                term.line(f"    {row}", "dim")
        elif kind == "script_finished":
            state = "ok" if payload.get("ok") else f"failed: {payload.get('error', '')}"
            term.line(f"  ⧉ script {state}, {payload.get('tool_calls', 0)} calls, {payload.get('seconds', 0)} s",
                      "blue" if payload.get("ok") else "red")
        elif kind == "snippet":
            nums = payload["numbers"]
            term.line(f"  ┌ {payload['title']} [{payload['kind']}] {payload['source']}:{nums[0]}-{nums[-1]}", "yellow")
            for row in payload["lines"]:
                term.line(f"  │ {row}")
            term.line("  └", "yellow")
        elif kind == "compaction":
            term.line(f"  [{'auto ' if payload['auto'] else ''}compacted: ~{short_tokens(payload['before'])} -> "
                      f"~{short_tokens(payload['after'])} tokens, {payload['model']}]", "dim")
        elif kind == "compaction_failed":
            term.line(f"  [compaction failed: {payload['error']}]", "red")
        elif kind == "history_failed":
            term.line(f"  [the chat is not being saved: {payload['error']}]", "yellow")
        elif kind == "todo":
            for item in payload["items"]:
                mark = {"done": "✓", "in_progress": "▸"}.get(item.get("status", ""), "○")
                term.line(f"  {mark} {item['content']}", "green" if mark == "✓" else "")
        elif kind == "file_shared":
            term.line(f"  ⇩ file: {payload.get('path', payload.get('name', ''))}", "green")

    return on_event


@dataclass
class ReplHooks:
    """what the repl needs from cmd_chat; kept as callables so tests can drive it without a real chat."""

    turn: Callable[[str], str]
    command: Callable[[str, str], str | None]
    complete_slash: Callable[[], list[str]]
    complete_file: Callable[[str], list[str]]
    status: Callable[[float], str]
    cancel: threading.Event
    history_path: Path | None = None
    banner: list[str] = field(default_factory=list)


def _setup_readline(hooks: ReplHooks) -> None:
    if readline is None:
        return
    # libedit (macOS) and gnu readline take different bindings
    if "libedit" in (readline.__doc__ or ""):
        readline.parse_and_bind("bind ^I rl_complete")
    else:
        readline.parse_and_bind("tab: complete")
    readline.set_completer_delims(" \t\n")
    matches: list[str] = []

    def complete(text: str, state: int) -> str | None:
        if state == 0:
            matches.clear()
            if text.startswith("/"):
                matches.extend(f"/{n}" for n in hooks.complete_slash() if f"/{n}".startswith(text))
            elif text.startswith("@"):
                matches.extend("@" + p for p in hooks.complete_file(text[1:]))
        return matches[state] if state < len(matches) else None

    readline.set_completer(complete)
    if hooks.history_path is not None:
        try:
            readline.read_history_file(hooks.history_path)
        except OSError:
            pass
        readline.set_history_length(HISTORY_LIMIT)


def _save_history(hooks: ReplHooks) -> None:
    if readline is None or hooks.history_path is None:
        return
    try:
        hooks.history_path.parent.mkdir(parents=True, exist_ok=True)
        readline.write_history_file(hooks.history_path)
    except OSError:
        pass


def read_message(term: Term, read: Callable[[str], str]) -> str | None:
    """one message: a line ending with a backslash continues, a line of three quotes opens a block until the next one.
    returns None at end of input."""
    try:
        first = read(term.prompt("› ", "bold", "green"))
    except EOFError:
        return None
    if first.strip() == '"""':
        rows: list[str] = []
        while True:
            try:
                row = read(term.prompt("… ", "dim"))
            except EOFError:
                break
            if row.strip() == '"""':
                break
            rows.append(row)
        return "\n".join(rows)
    rows = [first]
    while rows[-1].endswith("\\"):
        rows[-1] = rows[-1][:-1]
        try:
            rows.append(read(term.prompt("… ", "dim")))
        except EOFError:
            break
    return "\n".join(rows)


def run_turn(term: Term, hooks: ReplHooks, text: str) -> None:
    """the turn runs in a worker thread so Ctrl+C reaches the main thread: first press stops at the next safe point,
    a second press leaves the chat."""
    result: dict[str, Any] = {}
    hooks.cancel.clear()

    def work() -> None:
        try:
            result["reply"] = hooks.turn(text)
        except BaseException as exc:  # handed to the main thread as is
            result["error"] = exc

    started = time.monotonic()
    term.busy("thinking")
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    stopping = False
    while worker.is_alive():
        try:
            worker.join(0.1)
        except KeyboardInterrupt:
            if stopping:
                term.idle()
                raise
            stopping = True
            hooks.cancel.set()
            term.line("  stopping after the current step, Ctrl+C again leaves the chat", "yellow")
            term.busy("stopping")
    term.idle()
    error = result.get("error")
    if isinstance(error, ChatStopped):
        term.line("  [stopped]", "yellow")
    elif isinstance(error, (InputError, ProviderError, ChatLoopError)):
        # a refused request (limit, key, outage) or a bad /command ends this turn, not the chat
        term.line(f"  {error}", "red")
    elif error is not None:
        raise error
    else:
        term.line()
        term.line(result.get("reply", ""))
        # cost and context only after a real answer, a stopped or refused turn has nothing to report
        term.line(hooks.status(time.monotonic() - started), "dim")


def run_terminal(term: Term, hooks: ReplHooks, read: Callable[[str], str] | None = None) -> None:
    """the interactive loop for a person at a terminal."""
    # input is looked up at call time, so a patched builtins.input (tests) is the one that reads
    read = read or (lambda prompt: input(prompt))
    _setup_readline(hooks)
    for row in hooks.banner:
        term.line(row, "dim")
    try:
        while True:
            try:
                text = read_message(term, read)
            except UnicodeDecodeError:
                # a terminal that erased half of a multi-byte character hands over broken bytes
                term.line("could not read that line (broken utf-8), type it again", "yellow")
                continue
            except KeyboardInterrupt:
                # Ctrl+C at the prompt drops the line, leaving takes /exit or Ctrl+D
                term.line()
                term.line("(Ctrl+D or /exit leaves)", "dim")
                continue
            if text is None:
                term.line()
                break
            text = text.strip()
            if not text:
                continue
            if text.startswith("/") and not text.startswith("/skill:"):
                name, _, rest = text[1:].partition(" ")
                if name in ("exit", "quit"):
                    break
                answer = hooks.command(name, rest.strip())
                if answer is not None:
                    term.line(answer)
                    continue
            run_turn(term, hooks, text)
    except KeyboardInterrupt:
        term.line()
    finally:
        _save_history(hooks)


def run_plain(hooks: ReplHooks, write: Callable[[str], None], read: Callable[[str], str] | None = None) -> None:
    """the old line protocol for pipes and scripts: one line per message, same commands, no colors."""
    read = read or (lambda prompt: input(prompt))
    while True:
        try:
            text = read("> ").strip()
        except EOFError:
            break
        if text in ("/exit", "/quit"):
            break
        if not text:
            continue
        if text.startswith("/") and not text.startswith("/skill:"):
            name, _, rest = text[1:].partition(" ")
            answer = hooks.command(name, rest.strip())
            if answer is not None:
                write(answer)
                continue
        try:
            write(hooks.turn(text))
        except (InputError, ProviderError, ChatLoopError) as exc:
            write(str(exc))


def help_text(extra: list[tuple[str, str]]) -> str:
    rows = [f"  /{name}{' ' + args if args else ''}".ljust(26) + text for name, args, text in COMMANDS]
    rows += [f"  /{name}".ljust(26) + text for name, text in extra]
    rows += [
        "",
        "  /skill:name     load a skill into this message",
        "  @path           attach a file (Tab completes paths and commands)",
        "  line ending with \\ continues on the next line, \"\"\" opens a multi-line block",
        "  Ctrl+C stops the running answer, Ctrl+D leaves",
    ]
    return "\n".join(rows)
