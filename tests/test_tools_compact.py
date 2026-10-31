"""context report, cut points, summaries and the compaction flow of the chat loop."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.providers.base import ChatMessage, ChatRequest, ChatResponse, ProviderError, ToolCallRequest
from harness.tools import compact as cmp
from harness.tools.context import SUMMARY_MARK, keep_recent_for, reserve_for
from harness.tools.fs import register_fs
from harness.tools.loop import ChatLoop, ChatLoopError
from harness.tools.memory import MemoryStore
from harness.tools.registry import Registry, ToolContext
from harness.tools.store import OutputStore

LONG = "word " * 240  # about 300 tokens


def _u(text: str = "q", typed: bool = True) -> ChatMessage:
    return ChatMessage(role="user", content=text, typed=typed)


def _a(text: str = "a", calls: list[ToolCallRequest] | None = None) -> ChatMessage:
    return ChatMessage(role="assistant", content=text, tool_calls=calls or [])


def _t(call_id: str, text: str = "result") -> ChatMessage:
    return ChatMessage(role="tool", content=text, tool_call_id=call_id)


# cut points

def test_nothing_to_compact_when_everything_fits() -> None:
    assert cmp.choose_cut([_u(), _a(), _u(), _a()], keep_tokens=1000) == 0
    assert cmp.choose_cut([_u()], keep_tokens=1) == 0


def test_cut_lands_on_a_typed_user_or_assistant_message_and_keeps_the_tail_small() -> None:
    history = [_u(LONG), _a(LONG), _u(LONG), _a(LONG), _u("last"), _a("short")]
    cut = cmp.choose_cut(history, keep_tokens=400)
    assert cut in (2, 3, 4) and history[cut].role in ("user", "assistant")
    kept = sum(len(m.content) for m in history[cut:])
    assert kept < sum(len(m.content) for m in history)


def test_a_tool_call_and_its_result_are_never_separated() -> None:
    call = ToolCallRequest(id="c1", name="read_file", args={"path": "a.py"})
    history = [_u(LONG), _a(LONG), _a("", [call]), _t("c1", LONG), _a(LONG), _u("now")]
    for keep in (50, 200, 400, 800):
        cut = cmp.choose_cut(history, keep_tokens=keep)
        assert cut == 0 or history[cut].role != "tool"


def test_one_huge_exchange_still_gets_a_cut_at_an_assistant_message() -> None:
    call = ToolCallRequest(id="c1", name="run", args={"cmd": "x"})
    history = [_u("do it"), _a("", [call]), _t("c1", "y" * 40_000), _a("done")]
    cut = cmp.choose_cut(history, keep_tokens=500)
    assert cut == 3 and history[cut].role == "assistant"


def test_an_old_summary_is_never_a_cut_target() -> None:
    history = [ChatMessage(role="user", content=f"{SUMMARY_MARK}\nold", typed=False), _a(LONG), _u(LONG), _a(LONG), _u("x")]
    assert cmp.choose_cut(history, keep_tokens=300) > 0


# summary pieces

def test_serialize_clips_tool_results_and_shows_calls() -> None:
    call = ToolCallRequest(id="c1", name="grep", args={"pattern": "x"})
    text = cmp.serialize([_u("find x"), _a("looking", [call]), _t("c1", "z" * 5000)])
    assert "[user] find x" in text and "grep({'pattern': 'x'})" in text and text.count("z") == cmp.MAX_RESULT_CHARS and "[...]" in text


def test_serialize_keeps_the_start_and_the_end_of_a_huge_transcript() -> None:
    text = cmp.serialize([_u("START " + "m" * 300_000 + " END")])
    assert text.startswith("[user] START") and text.endswith("END") and "middle of the transcript omitted" in text


def test_file_ops_come_from_the_tool_calls_and_previous_lists_are_parsed() -> None:
    calls = [ToolCallRequest(id="1", name="read_file", args={"path": "a.py"}), ToolCallRequest(id="2", name="edit_file", args={"path": "b.py", "old": "x", "new": "y"}),
             ToolCallRequest(id="3", name="read_file", args={"path": "a.py"}), ToolCallRequest(id="4", name="run", args={"cmd": "ls"})]
    read, modified = cmp.file_ops([_a("", calls)])
    assert (read, modified) == (["a.py"], ["b.py"])
    text = cmp.render_summary("goal: x", read, modified)
    assert cmp.previous_files(text) == (["a.py"], ["b.py"]) and cmp.previous_files("no lists") == ([], [])


def test_apply_summary_merges_into_a_user_tail_or_inserts_before_an_assistant_tail() -> None:
    merged = cmp.apply_summary([_u("old"), _a("old"), _u("new request"), _a("r")], 2, "SUMMARY")
    assert [m.role for m in merged] == ["user", "assistant"] and merged[0].typed
    assert merged[0].content == f"{SUMMARY_MARK}\nSUMMARY\n\n{cmp.REQUEST_MARK}\nnew request"
    inserted = cmp.apply_summary([_u("old"), _a("old"), _a("mid"), _u("x")], 2, "SUMMARY")
    assert [m.role for m in inserted] == ["user", "assistant", "user"] and inserted[0].content == f"{SUMMARY_MARK}\nSUMMARY"
    assert cmp.split_summary(merged[0]) == ("SUMMARY", "new request") and cmp.is_summary(merged[0])


# the loop

class _Gateway:
    # plays chat answers and summaries apart, records every request
    def __init__(self, *, answers: int = 50, summaries: list[str] | None = None, fail_summary: bool = False):
        self.answers, self.summaries, self.fail_summary = answers, list(summaries or ["goal: test\ndone: things"]), fail_summary
        self.requests: list[ChatRequest] = []
        self.overflow_once = False

    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        self.requests.append(request)
        if request.messages[0].content == cmp.SUMMARY_SYSTEM:
            if self.fail_summary:
                raise ProviderError(provider, "summary model is down", 503)
            return ChatResponse(text=self.summaries.pop(0) if self.summaries else "goal: again", model=request.model, prompt_tokens=900, completion_tokens=80)
        if self.overflow_once:
            self.overflow_once = False
            raise ProviderError(provider, "http 400: maximum context length exceeded", 400)
        return ChatResponse(text=LONG, model=request.model, prompt_tokens=500, completion_tokens=300)


def _loop(tmp_path: Path, gateway: _Gateway, window: int = 3000, **kw) -> ChatLoop:
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore(), memory={"project": MemoryStore(tmp_path / "m.json", "project")}))
    return ChatLoop(gateway=gateway, provider="p", model="chat-model", registry=reg, window=window, **kw)


def _fill(loop: ChatLoop, turns: int) -> None:
    for i in range(turns):
        loop.send(f"question number {i}")


def test_auto_compaction_starts_near_the_window_and_keeps_the_recent_tail(tmp_path: Path) -> None:
    gw = _Gateway()
    events: list[tuple[str, dict]] = []
    loop = _loop(tmp_path, gw, observer=lambda k, p: events.append((k, p)))
    _fill(loop, 14)
    assert loop.compactions >= 1
    summary_calls = [r for r in gw.requests if r.messages[0].content == cmp.SUMMARY_SYSTEM]
    assert len(summary_calls) == loop.compactions and "<transcript>" in summary_calls[0].messages[1].content
    assert cmp.is_summary(loop.history[0]) and "goal: test" in loop.history[0].content
    # the last exchange is still there word for word
    assert loop.history[-2].content.startswith("question number 13") or "question number 13" in loop.history[-2].content
    note = [p for k, p in events if k == "compaction"][0]
    assert note["auto"] is True and note["after"] < note["before"] and note["model"] == "p/chat-model"


def test_compaction_is_billed_and_logged_separately_from_chat(tmp_path: Path) -> None:
    gw = _Gateway()
    loop = _loop(tmp_path, gw)
    _fill(loop, 14)
    kinds = {row["kind"] for row in loop.usage_log}
    assert kinds == {"chat", "compaction"}
    report = loop.context_report()
    assert report.usage["compaction"]["calls"] == loop.compactions and report.usage["compaction"]["input"] == 900 * loop.compactions
    assert loop.prompt_tokens == sum(r["input"] for r in loop.usage_log)
    assert "billed compaction" in report.render() and "billed chat" in report.render()


def test_quotes_still_check_against_what_was_typed_after_compaction(tmp_path: Path) -> None:
    gw = _Gateway()
    loop = _loop(tmp_path, gw)
    _fill(loop, 14)
    assert loop.compactions >= 1 and loop.typed[0] == "question number 0"
    assert loop.registry.ctx.user_texts()[0] == "question number 0" and len(loop.typed) == 14


def test_a_chosen_summary_model_is_asked_once_saved_and_used(tmp_path: Path) -> None:
    gw = _Gateway()
    asked: list[int] = []
    saved: list[tuple[str, str]] = []

    def choose() -> tuple[str, str]:
        asked.append(1)
        return ("p2", "cheap-model")

    loop = _loop(tmp_path, gw, choose_compact_target=choose, save_compact_target=lambda p, m: saved.append((p, m)))
    _fill(loop, 20)
    assert loop.compactions >= 2 and asked == [1] and saved == [("p2", "cheap-model")]
    assert {r.model for r in gw.requests if r.messages[0].content == cmp.SUMMARY_SYSTEM} == {"cheap-model"}


def test_declining_the_choice_uses_the_chat_model_without_saving(tmp_path: Path) -> None:
    gw = _Gateway()
    saved: list = []
    loop = _loop(tmp_path, gw, choose_compact_target=lambda: None, save_compact_target=lambda p, m: saved.append((p, m)))
    _fill(loop, 14)
    assert loop.compact_target == ("p", "chat-model") and saved == []


def test_the_second_summary_updates_the_first_and_keeps_the_file_lists(tmp_path: Path) -> None:
    gw = _Gateway(summaries=["goal: one", "goal: two"])
    loop = _loop(tmp_path, gw)
    call = ToolCallRequest(id="c1", name="edit_file", args={"path": "app.py", "old": "a", "new": "b"})
    loop.history += [_u(LONG), _a("", [call]), _t("c1", LONG), _a(LONG), _u(LONG), _a(LONG), _u("tail"), _a("end")]
    assert "compacted" in loop.compact()
    assert "files modified: app.py" in loop.history[0].content
    loop.history += [_u(LONG), _a(LONG), _u(LONG), _a(LONG), _u("again"), _a("fin")]
    loop.compact()
    second = [r for r in gw.requests if r.messages[0].content == cmp.SUMMARY_SYSTEM][1].messages[1].content
    assert "<previous-summary>\ngoal: one" in second and "files modified" not in second.split("<transcript>")[0]
    assert "goal: two" in loop.history[0].content and "files modified: app.py" in loop.history[0].content


def test_manual_compact_with_focus_and_the_nothing_to_do_case(tmp_path: Path) -> None:
    gw = _Gateway()
    loop = _loop(tmp_path, gw, window=100_000)
    _fill(loop, 3)
    with pytest.raises(ChatLoopError, match="nothing to compact"):
        loop.compact()
    loop.window = 3000
    assert loop.compact(instructions="remember the database choice").startswith("compacted:")
    assert "focus the summary on: remember the database choice" in gw.requests[-1].messages[1].content


def test_a_failing_summary_does_not_stop_the_chat(tmp_path: Path) -> None:
    gw = _Gateway(fail_summary=True)
    events: list[str] = []
    loop = _loop(tmp_path, gw, observer=lambda k, p: events.append(k))
    _fill(loop, 14)
    assert loop.compactions == 0 and "compaction_failed" in events and len(loop.typed) == 14
    with pytest.raises(ChatLoopError, match="compaction failed"):
        loop.compact()


def test_provider_overflow_triggers_one_compaction_and_one_retry(tmp_path: Path) -> None:
    gw = _Gateway()
    loop = _loop(tmp_path, gw, window=1_000_000)
    _fill(loop, 6)
    assert loop.compactions == 0
    loop.window = 3000
    loop.auto_compact = True
    gw.overflow_once = True
    # the estimate is below the threshold of a huge window, only the provider's error can start this compaction
    loop.window = 1_000_000
    loop.history.extend([_u(LONG), _a(LONG)] * 4)
    assert loop.send("one more") == LONG
    assert loop.compactions == 1


def test_overflow_with_nothing_to_compact_raises_the_providers_error(tmp_path: Path) -> None:
    gw = _Gateway()
    gw.overflow_once = True
    loop = _loop(tmp_path, gw, window=1_000_000)
    with pytest.raises(ProviderError, match="maximum context"):
        loop.send("hi")


def test_auto_compact_off_leaves_the_history_alone(tmp_path: Path) -> None:
    gw = _Gateway()
    loop = _loop(tmp_path, gw, auto_compact=False)
    _fill(loop, 14)
    assert loop.compactions == 0 and len(loop.history) == 28


# the report

class _FakeMcp:
    def cached_tools(self) -> list[dict]:
        return [{"name": f"t{i}", "description": "d" * 200, "inputSchema": {"type": "object"}} for i in range(10)]


def test_report_has_a_segment_per_source_and_counts_what_is_deferred(tmp_path: Path) -> None:
    from harness.mcp.servers import McpManager
    from harness.tools.mcp_tools import register_mcp

    reg = Registry(ToolContext(root=tmp_path, store=OutputStore(), memory={"project": MemoryStore(tmp_path / "m.json", "project")}))
    register_fs(reg)
    register_mcp(reg, McpManager({}))
    reg.ctx.memory["project"].add("tests run with pytest", "user_said")
    loop = ChatLoop(gateway=_Gateway(), provider="p", model="m", registry=reg, native=True, window=50_000, mcp=_FakeMcp())
    loop.send("hello")
    report = loop.context_report()
    names = [s.name for s in report.segments]
    assert names == ["system prompt", "tools", "mcp tools", "memory", "messages"]
    seg = {s.name: s for s in report.segments}
    assert seg["tools"].detail == "6 tools" and seg["mcp tools"].detail == "3 tools" and seg["memory"].detail == "1 entries"
    assert report.deferred_mcp > 500 and report.measured == 500 and report.window == 50_000
    assert report.free == 50_000 - report.used - reserve_for(50_000)
    data = report.as_dict()
    assert data["estimate"] is True and data["compact_at"] == 50_000 - reserve_for(50_000) and len(data["segments"]) == 5
    text = report.render()
    assert text.startswith("context: ~") and "estimate: characters / 4" in text and "mcp deferred" in text


def test_small_windows_scale_the_reserve_and_the_kept_tail() -> None:
    assert reserve_for(200_000) == 16_384 and keep_recent_for(200_000) == 20_000
    assert reserve_for(128_000) == 16_000 and keep_recent_for(128_000) == 20_000
    assert reserve_for(8_000) == 1_000 and keep_recent_for(8_000) == 2_000
