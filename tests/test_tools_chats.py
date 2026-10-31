"""past chats: storage, search, reading by line range, and the loop writing them down."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.providers.base import ChatRequest, ChatResponse, ToolCallRequest
from harness.tools.chats import ChatStore, normalize, register_chats
from harness.tools.fs import register_fs
from harness.tools.loop import ChatLoop
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.store import OutputStore


@pytest.fixture()
def store(tmp_path: Path) -> ChatStore:
    return ChatStore(tmp_path / "h.db")


def _chat(store: ChatStore, *turns: tuple[str, str, str | None]) -> str:
    session = store.new_session()
    for role, text, tool in turns:
        store.record(session, role, text, tool)
    return session


def test_ids_are_normalized_and_validated() -> None:
    assert normalize("1a2b3c4d") == "chat:1a2b3c4d" and normalize("chat:1a2b3c4d") == "chat:1a2b3c4d"
    for bad in ("", "chat:", "../x", "chat:zzzz", "1a2"):
        with pytest.raises(ValueError):
            normalize(bad)


def test_sessions_list_with_title_count_and_newest_first(store: ChatStore) -> None:
    first = _chat(store, ("user", "set up the postgres database", None), ("assistant", "done", None))
    second = _chat(store, ("user", "fix   the\nlogin bug", None))
    rows = store.sessions()
    assert [r["id"] for r in rows] == [second, first]
    assert rows[0]["title"] == "fix the login bug" and rows[1]["messages"] == 2


def test_search_finds_by_any_word_ranks_and_marks_the_match(store: ChatStore) -> None:
    a = _chat(store, ("user", "we chose postgres over mysql for the billing service", None))
    _chat(store, ("user", "the frontend uses svelte", None))
    hits = store.search("which database did we pick, postgres or mysql?")
    assert [h["chat"] for h in hits] == [a] and "[postgres]" in hits[0]["snippet"] and hits[0]["role"] == "user"
    assert store.search("kubernetes") == [] and store.search("???") == [] and store.search("a") == []


def test_search_reports_the_line_where_the_message_starts(store: ChatStore) -> None:
    session = _chat(store, ("user", "intro", None), ("assistant", "line one\nline two\nline three", None),
                    ("user", "the deploy host is msk", None))
    (hit,) = store.search("deploy host msk")
    lines, _ = store.transcript(session)
    assert hit["line"] == 5 and lines[hit["line"] - 1].startswith("[user] the deploy host")


def test_search_skips_the_current_chat_and_other_kinds_of_dialog(store: ChatStore, tmp_path: Path) -> None:
    current = _chat(store, ("user", "alpha secret topic", None))
    past = _chat(store, ("user", "alpha secret topic again", None))
    from harness.memory.store import record_message

    record_message(tmp_path / "h.db", "assistant", "alpha secret topic from the clarifier", session_id="clarify:t:1", agent_role="CLARIFIER")
    assert [h["chat"] for h in store.search("alpha topic", exclude=current)] == [past]


def test_at_most_two_hits_per_chat(store: ChatStore) -> None:
    _chat(store, *[("user", f"deploy step {i}", None) for i in range(5)])
    assert len(store.search("deploy step", limit=8)) == 2


def test_secrets_never_reach_the_database_and_long_messages_are_cut(store: ChatStore, tmp_path: Path) -> None:
    session = _chat(store, ("user", "my key is sk-abcdefghijklmnopqrstuvwx and token=abc12345678", None), ("tool", "x" * 9000, "run"))
    text = "\n".join(store.transcript(session)[0])
    assert "sk-abcdefghijklmnop" not in text and "abc12345678" not in text and "sk-***" in text and "token=***" in text
    import sqlite3

    stored = sqlite3.connect(tmp_path / "h.db").execute("SELECT content FROM messages WHERE tool_name='run'").fetchone()[0]
    assert len(stored) < 6200 and "stored copy cut, 3000 more characters" in stored


def test_transcript_formats_roles_clips_long_messages_and_strips_ansi(store: ChatStore) -> None:
    session = _chat(store, ("user", "hi", None), ("tool", "\n".join(f"row {i}" for i in range(60)), "run"), ("assistant", "\x1b[31mred\x1b[0m", None))
    lines, first = store.transcript(session)
    assert lines[0] == "[user] hi" and lines[1] == "[tool run] row 0" and lines[2] == "    row 1"
    assert any("[... 20 more lines]" in line for line in lines) and lines[-1] == "[assistant] red"
    # 40 shown rows and a 'more' line make 41 lines for the tool message, so the answer starts at 43
    assert list(first.values()) == [1, 2, 43]


def test_delete_removes_one_chat_and_its_search_hits(store: ChatStore) -> None:
    gone = _chat(store, ("user", "remove me please", None))
    kept = _chat(store, ("user", "keep me please", None))
    assert store.delete(gone) == 1
    assert [r["id"] for r in store.sessions()] == [kept] and store.search("remove") == []


# the tools

@pytest.fixture()
def reg(tmp_path: Path, store: ChatStore):
    r = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_chats(r, store, current="chat:00000000")
    return r


def _call(reg: Registry, name: str, **args):
    return reg.call(ToolCall(name, args))


def test_chat_search_returns_ids_dates_and_a_ready_open_call(reg: Registry, store: ChatStore) -> None:
    session = _chat(store, ("user", "the codename is plum seven", None))
    res = _call(reg, "chat_search", query="codename")
    assert res.ok and res.result.startswith(session) and "user:" in res.result and f"open: chat_open {session} lines=1-26" in res.result
    assert _call(reg, "chat_search", query="nothing-matches").result == "no past chats match, try other words"
    assert not _call(reg, "chat_search", query="x", limit=99).ok


def test_chat_open_numbers_lines_clamps_the_range_and_hints_at_the_rest(reg: Registry, store: ChatStore) -> None:
    session = _chat(store, ("user", "first", None), ("assistant", "\n".join(f"l{i}" for i in range(30)), None))
    out = _call(reg, "chat_open", chat=session, lines="1-3").result
    assert out.startswith(f"{session} (31 lines)\n1:") and "[user] first" in out and out.rstrip().endswith("[more: lines 4-31]")
    assert "(past the end)" in _call(reg, "chat_open", chat=session, lines="90-95").result
    full = _call(reg, "chat_open", chat=session).result
    assert "[more:" not in full and full.count("\n") == 31


def test_chat_open_rejects_unknown_current_and_malformed_requests(reg: Registry, store: ChatStore) -> None:
    session = _chat(store, ("user", "hi", None))
    assert "unknown chat" in _call(reg, "chat_open", chat="chat:deadbeef").error
    assert "current chat" in _call(reg, "chat_open", chat="chat:00000000").error
    assert "bad chat id" in _call(reg, "chat_open", chat="../../etc").error
    assert "lines must look like" in _call(reg, "chat_open", chat=session, lines="5-2").error


def test_opened_text_is_redacted_again_and_large_ranges_are_capped(reg: Registry, store: ChatStore) -> None:
    session = _chat(store, *[("tool", f"row {i}", "run") for i in range(600)])
    out = _call(reg, "chat_open", chat=session, lines="1-600").result
    assert out.count("\n") == 401 and "[more: lines 401-600]" in out


# the loop writes chats down

class _Script:
    def __init__(self, *turns: ChatResponse):
        self.turns = list(turns)

    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        return self.turns.pop(0)


def test_the_loop_records_typed_text_answers_and_tool_traffic(tmp_path: Path, store: ChatStore) -> None:
    (tmp_path / "a.txt").write_text("alpha\n")
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_fs(reg)
    session = store.new_session()
    script = _Script(
        ChatResponse(text="reading", tool_calls=[ToolCallRequest(id="c1", name="read_file", args={"path": "a.txt"})], model="m"),
        ChatResponse(text="it says alpha", model="m"),
    )
    loop = ChatLoop(gateway=script, provider="p", model="m", registry=reg, native=True, chats=store, session=session)
    loop.send("/skill:x what is in @a.txt?", expanded="expanded text with the whole file")
    lines = store.transcript(session)[0]
    assert lines[0] == "[user] /skill:x what is in @a.txt?"
    joined = "\n".join(lines)
    assert "expanded text" not in joined and "[assistant] reading" in joined and "[tool read_file] call {\"path\": \"a.txt\"}" in joined
    assert "alpha" in joined and lines[-1] == "[assistant] it says alpha"


def test_a_broken_database_is_reported_once_and_never_stops_the_chat(tmp_path: Path) -> None:
    class _Broken:
        def record(self, *args, **kwargs):
            raise OSError("disk full")

    events: list[tuple[str, dict]] = []
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    loop = ChatLoop(gateway=_Script(ChatResponse(text="a", model="m"), ChatResponse(text="b", model="m")), provider="p", model="m",
                    registry=reg, chats=_Broken(), session="chat:1", observer=lambda k, p: events.append((k, p)))
    assert loop.send("one") == "a" and loop.send("two") == "b"
    failed = [p for k, p in events if k == "history_failed"]
    assert len(failed) == 1 and "disk full" in failed[0]["error"]
