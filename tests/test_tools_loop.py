"""chat loop tests with a scripted gateway, no network and no real model."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.providers.base import ChatRequest, ChatResponse
from harness.tools.fs import register_fs
from harness.tools.loop import ChatLoop, ChatLoopError
from harness.tools.registry import Registry, ToolContext
from harness.tools.store import OutputStore


class _Script:
    # plays canned model answers and remembers every request it was sent
    def __init__(self, *answers: str):
        self.answers = list(answers)
        self.requests: list[ChatRequest] = []

    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        self.requests.append(request.model_copy(deep=True))
        return ChatResponse(text=self.answers.pop(0), model="m", prompt_tokens=10, completion_tokens=5)


def _tool(name: str, **args) -> str:
    import json

    return f"```tool\n{json.dumps({'tool': name, 'args': args})}\n```"


def _loop(tmp_path: Path, script: _Script, **kw) -> ChatLoop:
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_fs(reg)
    return ChatLoop(gateway=script, provider="p", model="m", registry=reg, **kw)


def test_plain_answer_ends_the_turn(tmp_path: Path) -> None:
    script = _Script("hello")
    loop = _loop(tmp_path, script)
    assert loop.send("hi") == "hello"
    assert (loop.prompt_tokens, loop.completion_tokens) == (10, 5)
    system = script.requests[0].messages[0]
    assert system.role == "system" and "read_file(path, lines?)" in system.content


def test_tool_result_is_fed_back_as_a_user_message(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("secret-free text\n")
    script = _Script(_tool("read_file", path="a.txt"), "the file says: secret-free text")
    loop = _loop(tmp_path, script)
    assert loop.send("what is in a.txt?").startswith("the file says")
    fed_back = script.requests[1].messages[-1]
    assert fed_back.role == "user" and "[tool read_file: ok]" in fed_back.content and "secret-free text" in fed_back.content
    roles = [m.role for m in script.requests[1].messages]
    assert roles == ["system", "user", "assistant", "user"]


def test_two_step_task_edits_a_file(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")
    script = _Script(
        _tool("read_file", path="a.py"),
        _tool("edit_file", path="a.py", old="x = 1", new="x = 2"),
        "done",
    )
    assert _loop(tmp_path, script).send("bump x") == "done"
    assert (tmp_path / "a.py").read_text() == "x = 2\n"


def test_tool_errors_go_back_to_the_model_not_to_the_caller(tmp_path: Path) -> None:
    script = _Script(_tool("read_file", path="../etc/passwd"), "i cannot read that")
    loop = _loop(tmp_path, script)
    assert loop.send("read it") == "i cannot read that"
    assert "[tool read_file: error]" in script.requests[1].messages[-1].content


def test_broken_format_is_reported_and_recovered(tmp_path: Path) -> None:
    script = _Script("```tool\n{oops}\n```", _tool("list_dir"), "ok")
    loop = _loop(tmp_path, script)
    assert loop.send("go") == "ok"
    assert "[format error]" in script.requests[1].messages[-1].content


def test_endless_format_errors_stop_the_loop(tmp_path: Path) -> None:
    script = _Script(*["```tool\n{oops}\n```"] * 3)
    with pytest.raises(ChatLoopError, match="tool format"):
        _loop(tmp_path, script).send("go")


def test_step_limit_stops_a_looping_model(tmp_path: Path) -> None:
    script = _Script(*[_tool("list_dir")] * 5)
    with pytest.raises(ChatLoopError, match="step limit"):
        _loop(tmp_path, script, max_steps=3).send("go")
    assert len(script.requests) == 3


def test_observer_gets_usage_and_tool_events_and_may_crash(tmp_path: Path) -> None:
    seen: list[str] = []

    def observer(kind: str, payload: dict) -> None:
        seen.append(kind)
        raise RuntimeError("listener bug")

    script = _Script(_tool("list_dir"), "fine")
    loop = _loop(tmp_path, script, observer=observer)
    assert loop.send("go") == "fine"
    assert seen == ["usage", "tool_call_started", "tool_call_finished", "usage"]


def test_huge_result_is_cut_in_the_history(tmp_path: Path) -> None:
    (tmp_path / "big.txt").write_text("\n".join("x" * 200 for _ in range(1500)))
    script = _Script(_tool("read_file", path="big.txt"), "seen")
    loop = _loop(tmp_path, script)
    loop.send("read")
    assert "[cut at 30000 chars" in script.requests[1].messages[-1].content
