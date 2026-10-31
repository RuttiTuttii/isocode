"""show_user, ask_user, todo_write, remember and recall tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.tools.interact import MAX_SHOWN_LINES, register_interact
from harness.tools.memory import MemoryStore
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.store import OutputStore


class _Env:
    def __init__(self, tmp_path: Path):
        self.events: list[tuple[str, dict]] = []
        self.typed: list[str] = []
        self.ctx = ToolContext(
            root=tmp_path, store=OutputStore(), emit=lambda t, p: self.events.append((t, p)),
            user_texts=lambda: self.typed,
            memory={"global": MemoryStore(tmp_path / "g.json", "global"), "project": MemoryStore(tmp_path / "p.json", "project")},
        )
        self.reg = Registry(self.ctx)
        register_interact(self.reg)

    def call(self, name: str, **args):
        return self.reg.call(ToolCall(name, args))


@pytest.fixture()
def env(tmp_path: Path) -> _Env:
    return _Env(tmp_path)


def test_show_user_copies_output_lines_without_passing_them_through_the_model(env: _Env) -> None:
    env.ctx.store.put("pytest", "\x1b[31mFAIL a\x1b[0m\nok b\nERR token=abcd1234efgh\nlast\n", exit_code=1)
    res = env.call("show_user", src="out#1", tail=3, title="failing run")
    assert res.ok and res.result == "shown to the person: out#1 lines 2-4 (3 lines)"
    kind, payload = env.events[0]
    assert kind == "snippet" and payload["kind"] == "terminal" and payload["title"] == "failing run"
    assert payload["numbers"] == [2, 3, 4] and payload["lines"][0] == "ok b"
    assert "abcd1234efgh" not in payload["lines"][1]


def test_show_user_keeps_ansi_for_the_ui_and_supports_grep(env: _Env) -> None:
    env.ctx.store.put("c", "a\n\x1b[31mERROR x\x1b[0m\nb\n")
    env.call("show_user", src="1", grep="error")
    assert env.events[0][1]["lines"] == ["\x1b[31mERROR x\x1b[0m"] and env.events[0][1]["numbers"] == [2]


def test_show_user_file_excerpt_carries_a_content_hash(env: _Env, tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("one\ntwo\nthree\n")
    res = env.call("show_user", src="a.py", lines="2-3", kind="file:excerpt")
    payload = env.events[0][1]
    assert res.ok and payload["source"] == "a.py" and payload["lines"] == ["two", "three"] and len(payload["sha"]) == 64


@pytest.mark.parametrize(
    "args",
    [{"src": "out#9"}, {"src": "../x"}, {"src": ".env"}, {"src": "out#1", "kind": "poem"},
     {"src": "out#1", "tail": 1, "grep": "a"}, {"src": "out#1", "grep": "("}, {"src": "out#1", "grep": "zzz"}],
)
def test_show_user_rejects_bad_requests(env: _Env, args: dict) -> None:
    env.ctx.store.put("c", "a\nb\n")
    (env.ctx.root / ".env").write_text("K=1")
    assert not env.call("show_user", **args).ok and env.events == []


def test_show_user_caps_the_snippet(env: _Env) -> None:
    env.ctx.store.put("c", "\n".join(str(i) for i in range(MAX_SHOWN_LINES + 50)))
    res = env.call("show_user", src="out#1")
    assert "cut at" in res.result and len(env.events[0][1]["lines"]) == MAX_SHOWN_LINES and env.events[0][1]["truncated"]


def test_ask_user_validates_and_returns_answers(env: _Env) -> None:
    q = [{"id": "db", "prompt": "which db?", "options": [{"value": "pg", "label": "postgres"}]}]
    assert "nobody can answer" in env.call("ask_user", questions=q).error
    env.ctx.ask = lambda questions: {"db": "pg"}
    assert json.loads(env.call("ask_user", questions=q).result) == {"db": "pg"}
    env.ctx.ask = lambda questions: None
    assert "skipped" in env.call("ask_user", questions=q).result
    for bad in ([], [{"id": "a"}], [{"id": "a", "prompt": "p"}, {"id": "a", "prompt": "q"}],
                [{"id": "a", "prompt": "p", "options": [{"value": 1, "label": "x"}]}]):
        assert not env.call("ask_user", questions=bad).ok


def test_todo_write_replaces_the_list_and_allows_one_active_item(env: _Env) -> None:
    items = [{"content": "a", "status": "completed"}, {"content": "b", "status": "in_progress"}]
    assert env.call("todo_write", items=items).result == "todo updated: 2 items, 1 done"
    assert env.ctx.todos == items and env.events[-1][0] == "todo"
    two_active = [{"content": "a", "status": "in_progress"}, {"content": "b", "status": "in_progress"}]
    assert "only one" in env.call("todo_write", items=two_active).error
    assert not env.call("todo_write", items=[{"content": "a", "status": "doing"}]).ok
    assert env.ctx.todos == items


def test_remember_trusts_a_quote_only_when_the_person_really_typed_it(env: _Env) -> None:
    env.typed[:] = ["hi", "always answer in russian please"]
    ok = env.call("remember", scope="global", text="answers in russian", quote="answer in russian")
    assert ok.result == "remembered g1 (global, the person's words)"
    entry = env.ctx.memory["global"].list()[0]
    assert entry.source == "user_said" and entry.message_id == 1
    fake = env.call("remember", scope="global", text="loves tabs", quote="i love tabs")
    assert not fake.ok and "exact piece" in fake.error
    guess = env.call("remember", scope="project", text="seems to use pytest")
    assert guess.result == "remembered p1 (project, your own inference)"
    assert env.ctx.memory["project"].list()[0].source == "inferred"


def test_remember_rejects_bad_scope_secrets_and_disabled_scope(env: _Env, tmp_path: Path) -> None:
    assert not env.call("remember", scope="team", text="x").ok
    assert "secret" in env.call("remember", scope="project", text="password = hunter2hunter2").error
    del env.ctx.memory["global"]
    assert "switched off" in env.call("remember", scope="global", text="x").error


def test_recall_ranks_by_words_and_tags_the_source(env: _Env) -> None:
    env.ctx.memory["project"].add("tests run with pytest", "user_said", quote="pytest")
    env.ctx.memory["project"].add("deploy goes through msk", "inferred")
    env.ctx.memory["global"].add("prefers short answers", "inferred")
    hits = env.call("recall", query="how do we run pytest tests").result.splitlines()
    assert hits == ["p1 [project, user] tests run with pytest"]
    assert len(env.call("recall").result.splitlines()) == 3
    assert env.call("recall", query="kubernetes").result == "nothing remembered for that"
    assert env.call("recall", query="short", scope="global").result.startswith("g1 [global, inferred]")
