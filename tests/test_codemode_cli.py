"""code mode through the cli: --code-mode, the config value, /code-mode in the repl and the event stream."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_tools_events import _finish, _Gateway, _In, _Out, _project, _start  # noqa: F401

from harness.cli import main
from harness.providers.base import ChatRequest, ChatResponse
from harness.tools import cli as chat_cli


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "home"))


class _Record:
    def __init__(self) -> None:
        self.requests: list[ChatRequest] = []

    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        self.requests.append(request)
        return ChatResponse(text="ok", model="m", prompt_tokens=7, completion_tokens=3)


def _names(request: ChatRequest) -> set[str]:
    return {t.name for t in request.tools}


def _run(tmp_path: Path, monkeypatch, *extra: str, config: str = "") -> _Record:
    root = _project(tmp_path)
    if config:
        (root / "config.yaml").write_text((root / "config.yaml").read_text() + config)
    gw = _Record()
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: gw)
    assert main(["chat", "hi", "--root", str(root), "--mode", "direct", "--tools", "native", "--json", *extra]) == 0
    return gw


def test_default_is_off_and_the_flag_turns_it_on(tmp_path: Path, monkeypatch) -> None:
    off = _run(tmp_path, monkeypatch).requests[0]
    assert "run_script" not in _names(off) and "read_file" in _names(off) and "code mode" not in off.messages[0].content
    (tmp_path / "b").mkdir()
    on = _run(tmp_path / "b", monkeypatch, "--code-mode", "on")
    assert _names(on.requests[0]) == {"run_script", "ask_user", "agent_run"}


def test_the_flag_beats_the_config_in_both_directions(tmp_path: Path, monkeypatch) -> None:
    config = "chat:\n  code_mode: true\n  code_mode_max_calls: 7\n  code_mode_timeout_s: 33\n"
    from_config = _run(tmp_path, monkeypatch, config=config).requests[0]
    assert "run_script" in _names(from_config)
    assert "33 s, 7 tool calls" in from_config.messages[0].content
    (tmp_path / "b").mkdir()
    forced_off = _run(tmp_path / "b", monkeypatch, "--code-mode", "off", config=config).requests[0]
    assert "run_script" not in _names(forced_off) and "read_file" in _names(forced_off)


def test_repl_command_switches_on_the_fly(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    gw = _Record()
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: gw)
    lines = iter(["one", "/code-mode", "two", "/code-mode off", "three", "/code-mode maybe", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(lines))
    assert main(["chat", "--root", str(root), "--mode", "direct", "--tools", "native"]) == 0
    seen = ["run_script" in _names(r) for r in gw.requests]
    assert seen == [False, True, False]
    out = capsys.readouterr().out
    assert "code mode on" in out and "code mode off" in out and "usage: /code-mode on|off" in out


def test_events_flag_toggle_and_the_notice_when_the_sandbox_cannot(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway(*[ChatResponse(text="ok", model="chat-model", prompt_tokens=5, completion_tokens=1) for _ in range(3)])
    fake_in, out, thread, result, root = _start(tmp_path, monkeypatch, gw, "--tools", "native")
    assert out.wait("chat_started")["code_mode"] is False
    mark = out.pos()
    fake_in.push(cmd="set_code_mode", on=True)
    assert out.wait("code_mode_changed", mark)["on"] is True
    mark = out.pos()
    fake_in.push(cmd="send", text="hi")
    out.wait("turn_finished", mark)
    assert "run_script" in {t.name for t in gw.requests[-1].tools}
    # strict mode on a sandbox with no interactive channel: code mode goes off by itself, with the reason
    class _Wasi:
        name = "wasi"

        def start(self) -> None: ...
        def stop(self) -> None: ...

    monkeypatch.setattr(chat_cli, "build_runner", lambda *a, **k: _Wasi())
    mark = out.pos()
    fake_in.push(cmd="set_mode", mode="strict")
    changed = out.wait("code_mode_changed", mark)
    assert changed["on"] is False and "wasi" in changed["reason"]
    fake_in.push(cmd="set_code_mode", on=True)
    refused = out.wait("code_mode_changed", mark + 2, on=False)
    assert "wasi" in refused["reason"]
    fake_in.push(cmd="set_code_mode", on="yes")
    assert "needs on" in out.wait("notice", mark, level="error")["message"]
    assert _finish(fake_in, thread, result) == 0


def test_events_slash_code_mode_toggles_without_a_model_turn(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway()
    fake_in, out, thread, result, root = _start(tmp_path, monkeypatch, gw, "--tools", "native")
    out.wait("chat_started")
    mark = out.pos()
    fake_in.push(cmd="send", text="/code-mode on")
    assert out.wait("code_mode_changed", mark)["on"] is True
    done = out.wait("turn_finished", mark)
    assert done["status"] == "ok" and gw.requests == []
    mark = out.pos()
    fake_in.push(cmd="send", text="/code-mode")
    assert out.wait("code_mode_changed", mark)["on"] is False
    assert _finish(fake_in, thread, result) == 0


def test_events_start_with_the_flag(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway()
    fake_in, out, thread, result, root = _start(tmp_path, monkeypatch, gw, "--tools", "native", "--code-mode", "on")
    assert out.wait("chat_started")["code_mode"] is True
    assert _finish(fake_in, thread, result) == 0
