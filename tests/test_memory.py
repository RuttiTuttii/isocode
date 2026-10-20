"""dialog memory tests, real sqlite with fts5."""

import pytest

from harness.clarifier.repository import create_task, save_answer, save_question
from harness.db import init_db, table_names
from harness.memory import backfill_clarifications, recent_messages, record_message, search_messages


def _db(tmp_path):
    db = tmp_path / "h.db"
    init_db(db)
    return db


def test_schema_has_messages_and_fts(tmp_path):
    db = _db(tmp_path)
    init_db(db)  # idempotent
    assert {"messages", "messages_fts"} <= set(table_names(db))


def test_record_and_search_with_prefix_and_cyrillic(tmp_path):
    db = _db(tmp_path)
    task_id, _ = create_task(db, "t")
    record_message(db, "assistant", "добавил авторизацию через OAuth", task_id=task_id)
    record_message(db, "tool", "pytest: 3 passed", task_id=task_id, tool_name="exec")
    hits = search_messages(db, "авториз")
    assert len(hits) == 1 and "[" in hits[0].snippet
    assert search_messages(db, "pytest", task_id=task_id)[0].role == "tool"
    assert search_messages(db, 'broken "quote (') == []
    assert search_messages(db, "   ") == []


def test_secrets_are_redacted_before_indexing(tmp_path):
    db = _db(tmp_path)
    record_message(db, "user", "key is sk-abcdefghijklmnop1234 and password=hunter2")
    assert search_messages(db, "hunter2") == []
    assert search_messages(db, "abcdefghijklmnop1234") == []
    assert search_messages(db, "redacted")


def test_bad_role_rejected_and_recent_is_chronological(tmp_path):
    db = _db(tmp_path)
    task_id, _ = create_task(db, "t")
    with pytest.raises(ValueError):
        record_message(db, "wizard", "x")
    for i in range(5):
        record_message(db, "user", f"m{i}", task_id=task_id)
    assert [m["content"] for m in recent_messages(db, task_id, 3)] == ["m2", "m3", "m4"]


def test_backfill_is_idempotent(tmp_path):
    db = _db(tmp_path)
    task_id, _ = create_task(db, "t")
    save_question(db, task_id, 0, "Какой стек?", "", [])
    save_answer(db, task_id, 0, "FastAPI")
    first = backfill_clarifications(db)
    assert first == 2
    assert backfill_clarifications(db) == 0
