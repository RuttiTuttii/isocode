"""sub-agents: agent_run in the chat loop, tool sets, parallel limit, order, errors, events and billing."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from harness.cli import main
from harness.providers.base import ChatRequest, ChatResponse, ProviderError, ToolCallRequest
from harness.tools.agents import CHILD_DENIED, EXPLORE_TOOLS, register_agents
from harness.tools.context import coerce_weighted_tokens
from harness.tools.fs import register_fs
from harness.tools.git import register_git
from harness.tools.interact import register_interact
from harness.tools.loop import ChatLoop, ChatStopped
from harness.tools.registry import Registry, ToolContext
from harness.tools.shell import register_shell
from harness.tools.store import OutputStore


class _Gateway:
    # parent answers: one answer with the given agent_run calls, then "done". a child (its system prompt says so)
    # sleeps, counts how many children are inside at once, and answers by what its task asks for
    def __init__(self, tasks: list[str], kind: str = "general", delay: float = 0.1, slow_first: float = 0.0):
        self.tasks, self.kind, self.delay, self.slow_first = tasks, kind, delay, slow_first
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.child_requests: list[ChatRequest] = []
        self.on_child: threading.Event | None = None
        self.cancel: threading.Event | None = None

    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        if "you are a sub-agent" not in request.messages[0].content:
            if any(m.role == "tool" for m in request.messages):
                return ChatResponse(text="done", model="m", prompt_tokens=10, completion_tokens=5)
            calls = [ToolCallRequest(id=f"c{i}", name="agent_run", args={"description": f"task {i}", "prompt": t, "kind": self.kind})
                     for i, t in enumerate(self.tasks)]
            return ChatResponse(text="", tool_calls=calls, model="m", prompt_tokens=10, completion_tokens=5)
        task = request.messages[1].content
        with self.lock:
            self.child_requests.append(request.model_copy(deep=True))
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            time.sleep(self.slow_first if task.endswith(" 0") else self.delay)
            if self.cancel is not None:
                self.cancel.set()
            if "boom" in task:
                raise ProviderError("p", "upstream down")
            if "recurse" in task and not any(m.role == "tool" for m in request.messages):
                call = ToolCallRequest(id="x", name="agent_run", args={"description": "d", "prompt": "p"})
                return ChatResponse(text="", tool_calls=[call], model="m", prompt_tokens=7, completion_tokens=3)
            if "loop" in task:
                call = ToolCallRequest(id="x", name="list_dir", args={})
                return ChatResponse(text="", tool_calls=[call], model="m", prompt_tokens=7, completion_tokens=3)
            if "long" in task:
                return ChatResponse(text="line\n" * 2000, model="m", prompt_tokens=7, completion_tokens=3)
            return ChatResponse(text=f"report: {task}", model="m", prompt_tokens=7, completion_tokens=3)
        finally:
            with self.lock:
                self.active -= 1


def _loop(tmp_path: Path, gw: _Gateway, events: list | None = None, **kw) -> ChatLoop:
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore(), memory={}))
    register_fs(reg)
    register_shell(reg)
    register_git(reg)
    register_interact(reg)
    register_agents(reg)
    observer = (lambda kind, payload: events.append((kind, payload))) if events is not None else None
    loop = ChatLoop(gateway=gw, provider="p", model="m", registry=reg, native=True, observer=observer, **kw)
    gw.cancel = None
    return loop


def _tool_messages(loop: ChatLoop) -> list[str]:
    return [m.content for m in loop.history if m.role == "tool"]


def test_explore_child_gets_only_read_tools_and_general_gets_all_but_the_denied(tmp_path: Path) -> None:
    for kind in ("explore", "general"):
        gw = _Gateway(["look around"], kind=kind)
        loop = _loop(tmp_path, gw)
        assert loop.send("go") == "done"
        names = {t.name for t in gw.child_requests[0].tools}
        if kind == "explore":
            assert names == set(EXPLORE_TOOLS) & set(loop.registry.names())
            assert {"read_file", "grep", "git_log"} <= names and "run" not in names and "write_file" not in names
        else:
            assert {"run", "write_file", "edit_file", "git_commit"} <= names
            assert not names & set(CHILD_DENIED)


def test_child_prompt_tells_the_role_and_parent_prompt_tells_when_to_delegate(tmp_path: Path) -> None:
    gw = _Gateway(["look"], kind="explore")
    loop = _loop(tmp_path, gw)
    loop.send("go")
    child_system = gw.child_requests[0].messages[0].content
    assert "sub-agent" in child_system and "only read" in child_system and "agent_run" not in child_system
    assert "agent_run" in loop._messages()[0].content and "in parallel" in loop._messages()[0].content


def test_child_cannot_start_children(tmp_path: Path) -> None:
    gw = _Gateway(["recurse please"])
    loop = _loop(tmp_path, gw)
    assert loop.send("go") == "done"
    # the child's call to agent_run was answered as an unknown tool and the child still finished
    child_followup = [r for r in gw.child_requests if any(m.role == "tool" for m in r.messages)]
    assert child_followup and "unknown tool: agent_run" in child_followup[0].messages[-1].content
    assert "report" not in _tool_messages(loop)[0] or "[agent a1 general" in _tool_messages(loop)[0]


def test_child_has_a_clean_context_and_no_chat_history(tmp_path: Path) -> None:
    gw = _Gateway(["the task text"])
    loop = _loop(tmp_path, gw)
    loop.send("a long private conversation")
    roles = [m.role for m in gw.child_requests[0].messages]
    assert roles == ["system", "user"] and gw.child_requests[0].messages[1].content == "the task text"
    assert loop.chats is None


@pytest.mark.parametrize("limit", [1, 2, 3])
def test_parallel_agents_are_capped_by_max_agents(tmp_path: Path, limit: int) -> None:
    gw = _Gateway([f"work {i}" for i in range(6)], delay=0.12)
    loop = _loop(tmp_path, gw, max_agents=limit)
    started = time.monotonic()
    assert loop.send("go") == "done"
    assert gw.max_active == limit
    assert len(gw.child_requests) == 6
    # 6 tasks of 0.12 s in waves of the limit: really parallel, not serial
    assert time.monotonic() - started < 0.12 * (6 / limit) + 0.6


def test_results_keep_the_order_of_the_calls(tmp_path: Path) -> None:
    # the first call is the slowest, it still comes first in the history
    gw = _Gateway([f"work {i}" for i in range(3)], delay=0.01, slow_first=0.3)
    loop = _loop(tmp_path, gw, max_agents=3)
    loop.send("go")
    bodies = _tool_messages(loop)
    assert [("report: work %d" % i) in b for i, b in enumerate(bodies)] == [True, True, True]
    assert [m.tool_call_id for m in loop.history if m.role == "tool"] == ["c0", "c1", "c2"]


def test_a_failing_child_does_not_fail_the_parent(tmp_path: Path) -> None:
    gw = _Gateway(["fine task", "boom task"])
    loop = _loop(tmp_path, gw)
    assert loop.send("go") == "done"
    ok, bad = _tool_messages(loop)
    assert "[tool agent_run: ok]" in ok and "report: fine task" in ok
    assert "[tool agent_run: error]" in bad and "upstream down" in bad and "agent failed" in bad


def test_child_step_limit_comes_back_as_an_error_text(tmp_path: Path) -> None:
    gw = _Gateway(["loop forever"])
    loop = _loop(tmp_path, gw, max_steps=3)
    assert loop.send("go") == "done"
    assert "step limit reached" in _tool_messages(loop)[0]


def test_events_carry_the_agent_id(tmp_path: Path) -> None:
    events: list = []
    gw = _Gateway(["loop a", "plain b"], delay=0.02)
    loop = _loop(tmp_path, gw, events, max_steps=2)
    loop.send("go")
    started = [p for k, p in events if k == "agent_started"]
    finished = [p for k, p in events if k == "agent_finished"]
    assert sorted(s["description"] for s in started) == ["task 0", "task 1"]
    assert all(s["kind"] == "general" and s["model"] == "m" and s["agent_id"] for s in started)
    by_id = {f["agent_id"]: f for f in finished}
    assert set(by_id) == {s["agent_id"] for s in started}
    loop_agent = next(f for f in finished if not f["ok"])
    plain_agent = next(f for f in finished if f["ok"])
    assert loop_agent["tool_calls"] == 2 and "step limit" in loop_agent["error"]
    assert plain_agent["tool_calls"] == 0 and plain_agent["summary"].startswith("report: plain b")
    assert plain_agent["tokens"] == 10 and plain_agent["seconds"] >= 0
    child_tool_events = [p for k, p in events if k == "tool_call_started" and "agent_id" in p]
    assert child_tool_events and all(p["tool"] == "list_dir" and p["agent_id"] == loop_agent["agent_id"] for p in child_tool_events)
    # the parent's own tool events have no agent_id
    assert [p for k, p in events if k == "tool_call_started" and p["tool"] == "agent_run" and "agent_id" not in p]
    assert [p for k, p in events if k == "text_delta" and "agent_id" not in p]


def test_child_tokens_are_billed_as_kind_agent(tmp_path: Path) -> None:
    events: list = []
    gw = _Gateway(["one", "two"])
    loop = _loop(tmp_path, gw, events)
    loop.send("go")
    agent_rows = [r for r in loop.usage_log if r["kind"] == "agent"]
    assert len(agent_rows) == 2 and all(r["input"] == 7 and r["output"] == 3 and r["agent_id"] for r in agent_rows)
    # two parent calls (15 each) plus two children (10 each)
    assert (loop.prompt_tokens, loop.completion_tokens) == (10 + 10 + 14, 5 + 5 + 6)
    usage_events = [p for k, p in events if k == "usage" and p["kind"] == "agent"]
    assert len(usage_events) == 2 and all(p["agent_id"] for p in usage_events)
    # the context meter is the parent's own request, children do not move it
    assert loop.measured == 10
    assert loop.context_report().usage["agent"] == {"input": 14, "output": 6, "calls": 2, "weighted": 20}


def test_long_report_goes_to_the_output_store(tmp_path: Path) -> None:
    gw = _Gateway(["long report"])
    loop = _loop(tmp_path, gw)
    loop.send("go")
    body = _tool_messages(loop)[0]
    assert "full text in out#1" in body and len(body) < 3000
    assert len(loop.registry.ctx.store.get("out#1").lines) == 2000


def test_stop_reaches_the_children(tmp_path: Path) -> None:
    gw = _Gateway(["loop one", "loop two"], delay=0.05)
    events: list = []
    loop = _loop(tmp_path, gw, events, max_agents=2)
    loop.cancel = threading.Event()
    gw.cancel = loop.cancel
    with pytest.raises(ChatStopped):
        loop.send("go")
    finished = [p for k, p in events if k == "agent_finished"]
    assert len(finished) == 2 and all(not f["ok"] and "stopped" in f["error"] for f in finished)
    # no dangling tool call is left in the history
    assert [m.tool_call_id for m in loop.history if m.role == "tool"] == ["c0", "c1"]


def test_non_agent_tools_in_the_same_answer_still_run_in_order(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("alpha\n")

    class Mixed(_Gateway):
        def chat(self, provider, request, timeout_s=60.0):
            if "you are a sub-agent" not in request.messages[0].content and not any(m.role == "tool" for m in request.messages):
                calls = [ToolCallRequest(id="r", name="read_file", args={"path": "a.txt"}),
                         ToolCallRequest(id="a", name="agent_run", args={"description": "d", "prompt": "p1"}),
                         ToolCallRequest(id="l", name="list_dir", args={})]
                return ChatResponse(text="", tool_calls=calls, model="m")
            return super().chat(provider, request, timeout_s)

    loop = _loop(tmp_path, Mixed([]))
    loop.send("go")
    bodies = _tool_messages(loop)
    assert "alpha" in bodies[0] and "report: p1" in bodies[1] and "a.txt" in bodies[2]


def test_text_mode_runs_agents_too(tmp_path: Path) -> None:
    class Text(_Gateway):
        def chat(self, provider, request, timeout_s=60.0):
            if "you are a sub-agent" not in request.messages[0].content:
                if request.messages[-1].role == "user" and "[tool agent_run" in request.messages[-1].content:
                    return ChatResponse(text="done", model="m")
                block = '{"tool": "agent_run", "args": {"description": "d", "prompt": "p%d"}}'
                return ChatResponse(text="".join(f"```tool\n{block % i}\n```\n" for i in range(2)), model="m")
            return super().chat(provider, request, timeout_s)

    gw = Text([], delay=0.1)
    loop = _loop(tmp_path, gw, max_agents=2)
    loop.native = False
    assert loop.send("go") == "done"
    assert gw.max_active == 2
    result = loop.history[-2].content
    assert result.index("report: p0") < result.index("report: p1")


def test_max_agents_config_and_flag(tmp_path: Path, capsys) -> None:
    from harness.config import AgentsConfig, HarnessConfig

    assert HarnessConfig().agents.max_parallel == 3
    for bad in (0, 17):
        with pytest.raises(ValueError):
            AgentsConfig(max_parallel=bad)
    (tmp_path / "config.yaml").write_text(
        "agents:\n  max_parallel: 5\nproviders:\n  - name: fake\n    protocol_type: openai\n"
        "    base_url: http://127.0.0.1:1\n    api_key: x\n    is_active: true\n")
    assert main(["chat", "hi", "--json", "--root", str(tmp_path), "--max-agents", "0"]) == 2
    assert "--max-agents must be 1..16" in capsys.readouterr().out



def test_a_sub_agent_keeps_the_reasoning_effort_and_prices_of_its_parent(tmp_path: Path) -> None:
    gw = _Gateway(["look"])
    loop = _loop(tmp_path, gw, model_multiplier=0.5, model_multipliers={"m": 0.25}, reasoning_effort="high")
    assert loop.send("go") == "done"
    assert [r.reasoning_effort for r in gw.child_requests] == ["high"]
    # the child's 7 + 3 tokens are billed at the parent's price for model m
    assert loop.context_report().usage["agent"]["weighted"] == coerce_weighted_tokens(7, 3, 0.25)
