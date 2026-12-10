"""the interactive terminal of harness chat: input reading, commands, turns and rendering, without a real model."""

from __future__ import annotations

import io
import threading
import time

from harness.providers.base import ProviderError
from harness.tools.inputs import InputError
from harness.tools.loop import ChatStopped
from harness.tools.repl import (
    ReplHooks,
    Term,
    help_text,
    make_terminal_observer,
    read_message,
    run_plain,
    run_terminal,
    run_turn,
    short_args,
)


def _reader(*lines: str):
    # feeds the given lines to the repl like a person typing them, then ends the input
    queue = list(lines)

    def read(prompt: str) -> str:
        if not queue:
            raise EOFError
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    return read


def _hooks(turn=None, **extra) -> tuple[ReplHooks, list[str]]:
    seen: list[str] = []

    def default_turn(text: str) -> str:
        seen.append(text)
        return f"echo {text}"

    def command(name: str, rest: str) -> str | None:
        return f"cmd {name} {rest}".strip() if name in ("help", "model") else None

    hooks = ReplHooks(
        turn=turn or default_turn, command=command, complete_slash=lambda: ["help", "model"],
        complete_file=lambda q: [], status=lambda s: "STATUS", cancel=threading.Event(), **extra,
    )
    return hooks, seen


def _term() -> tuple[Term, io.StringIO]:
    out = io.StringIO()
    return Term(out, color=False), out


def test_a_backslash_continues_the_line_and_triple_quotes_open_a_block() -> None:
    term, _ = _term()
    assert read_message(term, _reader("first \\", "second")) == "first \nsecond"
    assert read_message(term, _reader('"""', "a", "", "b", '"""')) == "a\n\nb"
    assert read_message(term, _reader()) is None


def test_terminal_loop_runs_commands_turns_and_leaves_on_exit() -> None:
    term, out = _term()
    hooks, seen = _hooks()
    run_terminal(term, hooks, _reader("/model x", "", "hello", "/exit", "never read"))
    text = out.getvalue()
    assert "cmd model x" in text and "echo hello" in text and "STATUS" in text
    assert seen == ["hello"]


def test_unknown_slash_and_skills_go_to_the_turn_where_expand_input_decides() -> None:
    term, _ = _term()
    hooks, seen = _hooks()
    run_terminal(term, hooks, _reader("/skill:x do it", "/frob"))
    assert seen == ["/skill:x do it", "/frob"]


def test_ctrl_c_at_the_prompt_drops_the_line_and_the_chat_goes_on() -> None:
    term, out = _term()
    hooks, seen = _hooks()
    run_terminal(term, hooks, _reader(KeyboardInterrupt(), "after"))
    assert seen == ["after"] and "Ctrl+D or /exit" in out.getvalue()


def test_broken_utf8_from_the_terminal_does_not_end_the_chat() -> None:
    term, out = _term()
    hooks, seen = _hooks()
    run_terminal(term, hooks, _reader(UnicodeDecodeError("utf-8", b"\xf0\x9f", 0, 2, "cut"), "after"))
    assert seen == ["after"] and "broken utf-8" in out.getvalue()


def test_a_refused_turn_is_shown_and_the_chat_stays() -> None:
    def turn(text: str) -> str:
        if text == "bad":
            raise InputError("unknown command /bad")
        if text == "down":
            raise ProviderError("p", "http 429: limit")
        return "fine"

    term, out = _term()
    hooks, _ = _hooks(turn=turn)
    run_terminal(term, hooks, _reader("bad", "down", "ok"))
    text = out.getvalue()
    assert "unknown command /bad" in text and "429" in text and "fine" in text
    # the status line belongs to real answers only
    assert text.count("STATUS") == 1


def test_a_stop_from_the_worker_is_reported_without_status() -> None:
    def turn(text: str) -> str:
        raise ChatStopped("stopped by the person")

    term, out = _term()
    hooks, _ = _hooks(turn=turn)
    run_turn(term, hooks, "go")
    assert "[stopped]" in out.getvalue() and "STATUS" not in out.getvalue()


def test_ctrl_c_during_a_turn_sets_the_stop_switch(monkeypatch) -> None:
    # the main thread gets the interrupt while it waits; the worker sees the switch and ends the turn
    hooks, _ = _hooks()

    def turn(text: str) -> str:
        if not hooks.cancel.wait(5):
            return "not stopped"
        raise ChatStopped("stopped by the person")

    hooks.turn = turn
    term, out = _term()
    original = threading.Thread.join
    fired = {"done": False}

    def join(self, timeout=None):
        # the first wait of the main thread is interrupted once, like a Ctrl+C
        if self.name != "MainThread" and not fired["done"] and timeout == 0.1:
            fired["done"] = True
            raise KeyboardInterrupt
        return original(self, timeout)

    monkeypatch.setattr(threading.Thread, "join", join)
    started = time.monotonic()
    run_turn(term, hooks, "go")
    assert hooks.cancel.is_set() and "[stopped]" in out.getvalue()
    assert time.monotonic() - started < 3


def test_plain_mode_keeps_the_line_protocol() -> None:
    hooks, seen = _hooks()
    written: list[str] = []
    run_plain(hooks, written.append, _reader("hi", "/help", "/quit", "never"))
    assert written == ["echo hi", "cmd help"] and seen == ["hi"]


def test_observer_draws_tools_agents_and_failures() -> None:
    term, out = _term()
    on = make_terminal_observer(term)
    on("tool_call_started", {"tool": "read_file", "args": '{"path": "a.py"}'})
    on("tool_call_finished", {"tool": "read_file", "ok": False, "error": "no such file"})
    on("text_delta", {"text": "let me look", "final": False})
    on("text_delta", {"text": "the answer", "final": True})
    on("agent_started", {"agent_id": "a1", "kind": "explore", "description": "find tests"})
    on("tool_call_started", {"tool": "grep", "args": "{}", "agent_id": "a1"})
    on("agent_finished", {"agent_id": "a1", "ok": True, "tool_calls": 3, "seconds": 1.5})
    term.idle()
    text = out.getvalue()
    assert '● read_file path="a.py"' in text and "✗ no such file" in text and "let me look" in text
    assert "the answer" not in text, "the final answer is printed once by the turn, not twice"
    assert "↳ agent explore: find tests" in text and "    ● grep" in text and "3 calls" in text


def test_colors_follow_no_color_and_short_args_fit_one_row(monkeypatch) -> None:
    monkeypatch.setenv("NO_COLOR", "1")

    class Tty(io.StringIO):
        def isatty(self) -> bool:
            return True

    assert Term(Tty()).color is False
    monkeypatch.delenv("NO_COLOR")
    monkeypatch.setenv("TERM", "xterm")
    assert Term(Tty()).color is True
    assert short_args('{"path": "a", "n": 2}') == 'path="a" n=2'
    assert len(short_args('{"content": "' + "x" * 500 + '"}')) == 120
    assert short_args("not json\n  at all") == "not json at all"


def test_help_lists_builtins_and_the_persons_commands() -> None:
    text = help_text([("deploy", "ship it")])
    assert "/model [name]" in text and "/deploy" in text and "ship it" in text and "Ctrl+C" in text
