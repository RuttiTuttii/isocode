"""the ndjson event stream of `harness chat --events`: a real chat process loop with a scripted model behind it."""

from __future__ import annotations

import json
import queue
import sys
import threading
import time
from pathlib import Path

import pytest

from harness.cli import main
from harness.providers.base import ChatRequest, ChatResponse, ToolCallRequest
from harness.tools import cli as chat_cli


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "home"))


class _In:
    # a stdin whose readline blocks like a pipe: the test pushes command lines, close() is end of input
    def __init__(self):
        self.q: queue.Queue[str] = queue.Queue()

    def readline(self) -> str:
        return self.q.get()

    def isatty(self) -> bool:
        return False

    def push(self, **cmd) -> None:
        self.q.put(json.dumps(cmd) + "\n")

    def close(self) -> None:
        self.q.put("")


class _Out:
    def __init__(self):
        self.events: list[dict] = []
        self._buf = ""
        self._lock = threading.Lock()

    def write(self, text: str) -> int:
        with self._lock:
            self._buf += text
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                if line.strip():
                    self.events.append(json.loads(line))
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False

    def types(self) -> list[str]:
        with self._lock:
            return [e["type"] for e in self.events]

    def wait(self, type_: str, after: int = 0, timeout: float = 15.0, **match) -> dict:
        # the first event of that type (and fields) after position `after`
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self._lock:
                for e in self.events[after:]:
                    if e["type"] == type_ and all(e.get(k) == v for k, v in match.items()):
                        return e
            time.sleep(0.02)
        raise AssertionError(f"no {type_} within {timeout}s, saw: {self.types()}")

    def pos(self) -> int:
        with self._lock:
            return len(self.events)


class _Gateway:
    def __init__(self, *turns: ChatResponse, long_answers: bool = False, delay: float = 0.0):
        self.turns = list(turns)
        self.long_answers = long_answers
        self.delay = delay
        self.requests: list[ChatRequest] = []

    def chat(self, provider, request, timeout_s=60.0):
        self.requests.append(request)
        time.sleep(self.delay)
        if request.messages[0].content.startswith("you write a handoff summary"):
            return ChatResponse(text="goal: test", model=request.model, prompt_tokens=300, completion_tokens=30)
        if self.long_answers:
            return ChatResponse(text="word " * 240, model=request.model, prompt_tokens=400, completion_tokens=300)
        return self.turns.pop(0)

    def available_models(self, provider):
        return ["chat-model", "cheap-one", "other"]


def _project(tmp_path: Path) -> Path:
    (tmp_path / "config.yaml").write_text(
        "providers:\n  - name: fake\n    protocol_type: openai\n    base_url: http://127.0.0.1:1\n    api_key: x\n    is_active: true\n")
    return tmp_path


def _start(tmp_path: Path, monkeypatch, gateway, *extra: str):
    root = _project(tmp_path)
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: gateway)
    fake_in, fake_out = _In(), _Out()
    monkeypatch.setattr(sys, "stdin", fake_in)
    monkeypatch.setattr(sys, "stdout", fake_out)
    result: list[int] = []
    thread = threading.Thread(
        target=lambda: result.append(main(["chat", "--events", "--root", str(root), "--mode", "direct", "--model", "chat-model", *extra])),
        daemon=True)
    thread.start()
    return fake_in, fake_out, thread, result, root


def _finish(fake_in: _In, thread: threading.Thread, result: list[int]) -> int:
    fake_in.close()
    thread.join(timeout=15)
    assert not thread.is_alive(), "the chat process did not end at the end of input"
    return result[0]


def _turn(gateway_turns: list[ChatResponse]) -> _Gateway:
    return _Gateway(*gateway_turns)


def test_startup_events_a_plain_turn_and_a_clean_exit(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway(ChatResponse(text="hello there", model="chat-model", prompt_tokens=120, completion_tokens=8))
    fake_in, out, thread, result, root = _start(tmp_path, monkeypatch, gw, "--tools", "native", "--context-window", "20000")
    started = out.wait("chat_started")
    assert started["v"] == 1 and started["mode"] == "direct" and started["tools"] == "native" and started["window"] == 20000
    assert started["chat"].startswith("chat:") and started["history"] is True and started["provider"] == "fake"
    slash = out.wait("slash")
    assert {i["name"] for i in slash["items"] if i["kind"] == "builtin"} == {"context", "compact", "compact-model", "skills", "code-mode"}
    ctx = out.wait("context")
    assert ctx["report"]["window"] == 20000 and ctx["report"]["estimate"] is True
    mark = out.pos()
    fake_in.push(cmd="send", text="hi")
    out.wait("turn_started", mark, text="hi")
    assert out.wait("text_delta", mark) == {**out.wait("text_delta", mark), "text": "hello there", "final": True}
    done = out.wait("turn_finished", mark)
    assert done["status"] == "ok" and done["tokens_in"] == 120 and done["tokens_out"] == 8 and done["model"] == "chat-model"
    usage = out.wait("usage", mark)
    assert usage["kind"] == "chat" and usage["window"] == 20000
    seqs = [e["seq"] for e in out.events]
    assert seqs == sorted(set(seqs)) and all(e["v"] == 1 and e["ts"] for e in out.events)
    assert _finish(fake_in, thread, result) == 0


def test_tool_calls_snippets_and_todo_arrive_as_events(tmp_path: Path, monkeypatch) -> None:
    root = _project(tmp_path)
    (root / "a.txt").write_text("one\ntwo\nthree\n")
    gw = _Gateway(
        ChatResponse(text="", tool_calls=[ToolCallRequest(id="c1", name="show_user", args={"src": "a.txt", "lines": "2-3", "title": "mid"})], model="m"),
        ChatResponse(text="", tool_calls=[ToolCallRequest(id="c2", name="todo_write", args={"items": [{"content": "x", "status": "in_progress"}]})], model="m"),
        ChatResponse(text="done", model="m"),
    )
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, gw, "--tools", "native")
    out.wait("chat_started")
    fake_in.push(cmd="send", text="show me")
    snippet = out.wait("snippet")
    assert snippet["kind"] == "file:excerpt" and snippet["title"] == "mid" and snippet["numbers"] == [2, 3] and snippet["lines"] == ["two", "three"]
    assert out.wait("todo")["items"] == [{"content": "x", "status": "in_progress"}]
    started = out.wait("tool_call_started", tool="show_user")
    finished = out.wait("tool_call_finished", tool="show_user")
    assert started["server"] == "builtin" and finished["ok"] is True and finished["call_id"] == started["call_id"]
    assert out.wait("turn_finished")["status"] == "ok"
    _finish(fake_in, thread, result)


def test_ask_user_waits_for_the_answer_command(tmp_path: Path, monkeypatch) -> None:
    questions = [{"id": "db", "prompt": "which?", "options": [{"value": "pg", "label": "postgres"}]}]
    gw = _Gateway(
        ChatResponse(text="", tool_calls=[ToolCallRequest(id="c1", name="ask_user", args={"questions": questions})], model="m"),
        ChatResponse(text="using pg", model="m"),
    )
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, gw, "--tools", "native")
    out.wait("chat_started")
    fake_in.push(cmd="send", text="pick a db")
    ask = out.wait("ask_requested")
    assert ask["questions"] == questions
    time.sleep(0.3)
    assert "turn_finished" not in out.types()[out.events.index(ask):]
    fake_in.push(cmd="answer", id=ask["id"], answers={"db": "pg"})
    assert out.wait("turn_finished")["status"] == "ok"
    tool_msg = [m.content for m in gw.requests[-1].messages if m.role == "tool"][0]
    assert '"db": "pg"' in tool_msg
    _finish(fake_in, thread, result)


def test_a_skipped_question_is_reported_to_the_model(tmp_path: Path, monkeypatch) -> None:
    q = [{"id": "a", "prompt": "?", "options": []}]
    gw = _Gateway(ChatResponse(text="", tool_calls=[ToolCallRequest(id="c1", name="ask_user", args={"questions": q})], model="m"),
                  ChatResponse(text="ok", model="m"))
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, gw, "--tools", "native")
    out.wait("chat_started")
    fake_in.push(cmd="send", text="go")
    ask = out.wait("ask_requested")
    fake_in.push(cmd="answer", id=ask["id"], answers=None)
    out.wait("turn_finished")
    assert "skipped" in [m.content for m in gw.requests[-1].messages if m.role == "tool"][0]
    _finish(fake_in, thread, result)


def test_stop_ends_a_running_turn_and_the_chat_stays_usable(tmp_path: Path, monkeypatch) -> None:
    calls = [ChatResponse(text="", tool_calls=[ToolCallRequest(id=f"c{i}", name="list_dir")], model="m") for i in range(6)]
    # each model call takes a moment, so the stop command lands while the turn is still running
    gw = _Gateway(*calls, ChatResponse(text="back again", model="m"), delay=0.25)
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, gw, "--tools", "native")
    out.wait("chat_started")
    fake_in.push(cmd="send", text="loop forever")
    out.wait("tool_call_finished")
    fake_in.push(cmd="stop")
    stopped = out.wait("turn_finished")
    assert stopped["status"] == "stopped"
    # the stop does not wait for the model: the abandoned request finishes in the background and is dropped,
    # let it take its scripted answer before the next turn is scripted
    time.sleep(gw.delay * 2)
    gw.turns[:] = [ChatResponse(text="back again", model="m")]
    mark = out.pos()
    fake_in.push(cmd="send", text="again")
    assert out.wait("turn_finished", mark)["status"] == "ok"
    _finish(fake_in, thread, result)


def test_stop_does_not_wait_for_a_slow_model(tmp_path: Path, monkeypatch) -> None:
    # a slow upstream holds a request for a minute: the stop ends the turn at once, not after the answer
    gw = _Gateway(ChatResponse(text="too late", model="m"), ChatResponse(text="fresh", model="m"), delay=3.0)
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, gw, "--tools", "native")
    out.wait("chat_started")
    fake_in.push(cmd="send", text="take your time")
    time.sleep(0.3)
    started = time.monotonic()
    fake_in.push(cmd="stop")
    assert out.wait("turn_finished", timeout=2.0)["status"] == "stopped"
    assert time.monotonic() - started < 1.5
    # the dropped answer never reaches the history of the chat
    time.sleep(3.0)
    gw.delay = 0.0
    mark = out.pos()
    fake_in.push(cmd="send", text="again")
    assert out.wait("turn_finished", mark)["status"] == "ok"
    sent = gw.requests[-1].messages
    assert all("too late" not in str(m.content) for m in sent)
    # the stopped message carries a mark, so the model does not finish the cancelled work in the next turn
    stopped_msg = next(m for m in sent if m.role == "user" and "take your time" in str(m.content))
    assert "stopped this request" in str(stopped_msg.content)
    _finish(fake_in, thread, result)


def test_quit_ends_the_chat_while_a_question_waits(tmp_path: Path, monkeypatch) -> None:
    ask = ChatResponse(text="", model="m", tool_calls=[ToolCallRequest(
        id="q1", name="ask_user", args={"questions": [{"id": "a", "prompt": "which?"}]})])
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, _Gateway(ask, ChatResponse(text="x", model="m")),
                                             "--tools", "native")
    out.wait("chat_started")
    fake_in.push(cmd="send", text="ask me")
    asked = out.wait("ask_requested")
    mark = out.pos()
    fake_in.push(cmd="answer", id="not-" + asked["id"], answers={"a": "x"})
    assert "unknown question" in out.wait("notice", mark, level="warn")["message"]
    fake_in.push(cmd="quit")
    thread.join(timeout=10)
    assert not thread.is_alive(), "quit must end a chat that waits for an answer"


def test_commands_that_read_state_answer_at_any_time(tmp_path: Path, monkeypatch) -> None:
    root = _project(tmp_path)
    (root / "src").mkdir()
    (root / "src" / "main.py").write_text("x")
    (root / ".env").write_text("K=1")
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, _Gateway(), "--tools", "native")
    out.wait("chat_started")
    mark = out.pos()
    fake_in.push(cmd="files", query="ma")
    files = out.wait("files", mark)
    assert files["query"] == "ma" and [i["path"] for i in files["items"]] == ["src/main.py"]
    fake_in.push(cmd="files", query=".env")
    assert out.wait("files", mark, query=".env")["items"] == []
    fake_in.push(cmd="context")
    assert out.wait("context", mark)["report"]["segments"][0]["name"] == "system prompt"
    fake_in.push(cmd="slash")
    out.wait("slash", mark)
    fake_in.q.put("not json\n")
    assert "bad command line" in out.wait("notice", mark, level="error")["message"]
    fake_in.push(cmd="dance")
    assert out.wait("notice", mark, message="unknown command: dance")
    fake_in.push(cmd="send", text="   ")
    assert out.wait("notice", mark, message="empty message")
    _finish(fake_in, thread, result)


def test_input_errors_skill_and_attachment_notes_become_typed_events(tmp_path: Path, monkeypatch) -> None:
    root = _project(tmp_path)
    (root / "n.txt").write_text("alpha\n")
    skill = tmp_path / "home" / "skills" / "reviewer"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: reviewer\ndescription: review things\n---\nbe strict")
    gw = _Gateway(ChatResponse(text="fine", model="m"))
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, gw, "--tools", "native")
    slash = out.wait("slash")
    assert {"kind": "skill", "name": "skill:reviewer", "description": "review things", "tokens": 3, "disabled": False} in slash["items"]
    fake_in.push(cmd="send", text="/skill:ghost go")
    err = out.wait("notice", level="error")
    assert "unknown skill ghost" in err["message"] and out.wait("turn_finished")["status"] == "error"
    mark = out.pos()
    fake_in.push(cmd="send", text="/skill:reviewer check @n.txt")
    assert out.wait("skill_loaded", mark)["name"] == "reviewer" and out.wait("attached", mark)["path"] == "n.txt"
    assert out.wait("turn_finished", mark)["status"] == "ok"
    _finish(fake_in, thread, result)


def test_the_first_compaction_asks_for_a_model_and_remembers_the_answer(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway(long_answers=True)
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, gw, "--tools", "text", "--context-window", "3000")
    out.wait("chat_started")
    asked_at = None
    for i in range(14):
        mark = out.pos()
        fake_in.push(cmd="send", text=f"question {i}")
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            types = out.types()[mark:]
            if "compact_choice_requested" in types:
                asked_at = mark
                break
            if "turn_finished" in types:
                break
            time.sleep(0.02)
        if asked_at is not None:
            break
    assert asked_at is not None, "no compaction was ever requested"
    req = out.wait("compact_choice_requested", asked_at)
    assert req["current"] == "chat-model" and req["models"][:3] == ["chat-model", "cheap-one", "other"]
    fake_in.push(cmd="compact_choice", provider="fake", model="cheap-one")
    note = out.wait("compaction", asked_at)
    assert note["model"] == "fake/cheap-one" and note["auto"] is True and note["after"] < note["before"]
    out.wait("turn_finished", asked_at)
    assert json.loads((tmp_path / "home" / "compact.json").read_text()) == {"provider": "fake", "model": "cheap-one"}
    _finish(fake_in, thread, result)


def test_declining_the_choice_uses_the_chat_model_and_saves_nothing(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway(long_answers=True)
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, gw, "--tools", "text", "--context-window", "3000")
    out.wait("chat_started")
    for i in range(14):
        mark = out.pos()
        fake_in.push(cmd="send", text=f"question {i}")
        try:
            out.wait("compact_choice_requested", mark, timeout=3.0)
        except AssertionError:
            out.wait("turn_finished", mark)
            continue
        fake_in.push(cmd="compact_choice", model=None)
        assert out.wait("compaction", mark)["model"] == "fake/chat-model"
        break
    assert not (tmp_path / "home" / "compact.json").exists()
    _finish(fake_in, thread, result)


def test_manual_compact_command_and_the_nothing_to_do_notice(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway(ChatResponse(text="hello", model="m"))
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, gw, "--tools", "native")
    out.wait("chat_started")
    fake_in.push(cmd="send", text="hi")
    out.wait("turn_finished")
    mark = out.pos()
    fake_in.push(cmd="compact", focus="the database choice")
    assert "nothing to compact" in out.wait("notice", mark, level="warn")["message"]
    _finish(fake_in, thread, result)


def test_the_mode_can_change_during_the_chat(tmp_path: Path, monkeypatch) -> None:
    fake_in, out, thread, result, _ = _start(tmp_path, monkeypatch, _Gateway(), "--tools", "native")
    out.wait("chat_started")
    fake_in.push(cmd="set_mode", mode="warp")
    assert "strict or direct" in out.wait("notice", level="error")["message"]
    fake_in.push(cmd="set_mode", mode="direct")
    assert out.wait("mode_changed")["mode"] == "direct"
    _finish(fake_in, thread, result)


def test_events_mode_keeps_stdout_clean_and_reports_startup_failures_as_an_envelope(tmp_path: Path, monkeypatch, capsys) -> None:
    out = _Out()
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stdin", _In())
    assert main(["chat", "--events", "--root", str(tmp_path), "--mode", "direct"]) == 2
    (envelope,) = out.events
    assert envelope["ok"] is False and "harness init" in envelope["error"]


def test_events_mode_emits_weighted_tokens_and_forwards_effort(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway(ChatResponse(text="ok", model="m", prompt_tokens=10, completion_tokens=5))
    fake_in, out, thread, result, _ = _start(
        tmp_path, monkeypatch, gw, "--tools", "native", "--multiplier", "0.2", "--reasoning-effort", "high",
    )
    out.wait("chat_started")
    mark = out.pos()
    fake_in.push(cmd="send", text="hi", effort="max")
    done = out.wait("turn_finished", mark)
    assert done["tokens_weighted"] == 3 and done["cost_multiplier"] == 0.2
    assert gw.requests[-1].reasoning_effort == "max"
    _finish(fake_in, thread, result)
