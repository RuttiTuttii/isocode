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
    assert system.role == "system" and "read_file(path, lines?, offset?, limit?)" in system.content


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
    assert seen == ["usage", "tool_call_started", "tool_call_finished", "usage", "text_delta"]


def test_huge_result_is_cut_in_the_history(tmp_path: Path) -> None:
    (tmp_path / "big.txt").write_text("\n".join("x" * 200 for _ in range(1500)))
    script = _Script(_tool("read_file", path="big.txt"), "seen")
    loop = _loop(tmp_path, script)
    loop.send("read")
    assert "[cut at 30000 chars" in script.requests[1].messages[-1].content


# native tool calling: structured calls in, tool messages out, same registry and same safety rules
from harness.providers.base import ToolCallRequest  # noqa: E402
from harness.tools.interact import register_interact  # noqa: E402


class _NativeScript:
    def __init__(self, *turns: ChatResponse):
        self.turns = list(turns)
        self.requests: list[ChatRequest] = []

    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        self.requests.append(request.model_copy(deep=True))
        return self.turns.pop(0)


def _turn(text: str = "", *calls: ToolCallRequest) -> ChatResponse:
    return ChatResponse(text=text, tool_calls=list(calls), model="m", prompt_tokens=10, completion_tokens=5)


def _native(tmp_path: Path, script: _NativeScript, **kw) -> ChatLoop:
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_fs(reg)
    register_interact(reg)
    return ChatLoop(gateway=script, provider="p", model="m", registry=reg, native=True, **kw)


def test_native_turn_runs_calls_and_answers_each_by_id(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("alpha\n")
    script = _NativeScript(
        _turn("looking", ToolCallRequest(id="c1", name="read_file", args={"path": "a.txt"}),
              ToolCallRequest(id="c2", name="list_dir")),
        _turn("it says alpha"),
    )
    loop = _native(tmp_path, script)
    assert loop.send("what is in a.txt?") == "it says alpha"
    first, second = script.requests
    assert first.tools and {t.name for t in first.tools} >= {"read_file", "list_dir", "show_user"}
    assert [m.role for m in second.messages] == ["system", "user", "assistant", "tool", "tool"]
    assert [m.tool_call_id for m in second.messages if m.role == "tool"] == ["c1", "c2"]
    assert second.messages[2].tool_calls[0].id == "c1" and "alpha" in second.messages[3].content


def test_native_prompt_has_no_text_protocol_and_no_tool_listing(tmp_path: Path) -> None:
    script = _NativeScript(_turn("hi"))
    _native(tmp_path, script).send("hello")
    system = script.requests[0].messages[0].content
    assert "```tool" not in system and "read_file(path" not in system and "read a file before you edit" in system


def test_native_bad_arguments_and_unknown_tools_come_back_as_errors(tmp_path: Path) -> None:
    script = _NativeScript(
        _turn("", ToolCallRequest(id="c1", name="read_file", error="arguments are not valid json: x"),
              ToolCallRequest(id="c2", name="nope")),
        _turn("sorry"),
    )
    assert _native(tmp_path, script).send("go") == "sorry"
    results = [m.content for m in script.requests[1].messages if m.role == "tool"]
    assert "bad arguments: arguments are not valid json" in results[0] and "unknown tool: nope" in results[1]


def test_native_step_limit_and_events(tmp_path: Path) -> None:
    seen: list[str] = []
    script = _NativeScript(*[_turn("", ToolCallRequest(id=f"c{i}", name="list_dir")) for i in range(5)])
    loop = _native(tmp_path, script, max_steps=2, observer=lambda kind, payload: seen.append(kind))
    with pytest.raises(ChatLoopError, match="step limit"):
        loop.send("go")
    assert seen == ["usage", "tool_call_started", "tool_call_finished"] * 2


def test_specs_are_json_schemas_built_from_the_param_table(tmp_path: Path) -> None:
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_fs(reg)
    register_interact(reg)
    specs = {s.name: s.parameters for s in reg.specs()}
    assert specs["read_file"] == {
        "type": "object",
        "properties": {"path": {"type": "string", "description": "relative path"},
                       "lines": {"type": "string", "description": "range a-b"},
                       "offset": {"type": "integer", "description": "first line, from 1"},
                       "limit": {"type": "integer", "description": "how many lines"}},
        "required": ["path"],
    }
    assert specs["grep"]["properties"]["ignore_case"]["type"] == "boolean"
    assert specs["ask_user"]["properties"]["questions"] == {"type": "array", "description": "1..6 questions", "items": {"type": "object"}}


def test_text_events_carry_the_answer_and_hide_tool_blocks_in_text_mode(tmp_path: Path) -> None:
    events: list[tuple[str, dict]] = []
    script = _Script("looking\n" + _tool("list_dir"), "all done")
    loop = _loop(tmp_path, script, observer=lambda k, p: events.append((k, p)))
    assert loop.send("go") == "all done"
    texts = [p for k, p in events if k == "text_delta"]
    assert texts == [{"text": "looking", "final": False}, {"text": "all done", "final": True}]


def test_stop_ends_the_turn_between_steps_without_rolling_anything_back(tmp_path: Path) -> None:
    import threading

    from harness.tools.loop import ChatStopped

    cancel = threading.Event()
    script = _Script(_tool("list_dir"), _tool("list_dir"), "never reached")
    loop = _loop(tmp_path, script, cancel=cancel, observer=lambda k, p: cancel.set() if k == "tool_call_finished" else None)
    with pytest.raises(ChatStopped, match="stopped"):
        loop.send("go")
    assert len(script.requests) == 1 and [m.role for m in loop.history][-2:] == ["assistant", "user"]
    # the mark rides on the last user message, so roles keep alternating for providers that insist on it
    assert "stopped this request" in loop.history[-1].content


def test_memory_in_the_prompt_is_announced_at_the_start_of_the_turn(tmp_path: Path) -> None:
    from harness.tools.memory import MemoryStore

    events: list[tuple[str, dict]] = []
    store = MemoryStore(tmp_path / "m.json", "project")
    store.add("tests run with pytest", "user_said", quote="pytest")
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore(), memory={"project": store}))
    loop = ChatLoop(gateway=_Script("ok"), provider="p", model="m", registry=reg, observer=lambda k, p: events.append((k, p)))
    loop.send("hi")
    used = [p for k, p in events if k == "memory_used"]
    assert used == [{"entries": [{"id": "p1", "scope": "project", "source": "user_said", "text": "tests run with pytest", "quote": "pytest"}]}]
    assert reg.ctx.chat == ""


def test_weighted_tokens_and_reasoning_effort_work_locally(tmp_path: Path) -> None:
    events: list[tuple[str, dict]] = []
    script = _Script("hello")
    loop = _loop(
        tmp_path, script, model_multiplier=0.2, model_multipliers={"m": 0.19},
        reasoning_effort="high", observer=lambda k, p: events.append((k, p)),
    )
    assert loop.send("hi") == "hello"
    # (10 + 5) * 0.19 = 2.85 -> ceil = 3
    assert loop.weighted_tokens == 3
    assert script.requests[0].reasoning_effort == "high"
    usage_events = [p for k, p in events if k == "usage"]
    assert usage_events[0]["weighted"] == 3 and usage_events[0]["multiplier"] == 0.19
    report = loop.context_report().as_dict()
    assert report["cost_multiplier"] == 0.19
    assert report["usage"]["chat"]["weighted"] == 3
    assert "weighted 3 (x0.19)" in loop.context_report().render()
