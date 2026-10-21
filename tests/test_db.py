"""db tests, real sqlite in tmp dir, no mocks needed."""

from harness.db import init_db, table_names
from harness.gitbus.store import list_events, record_event
from harness.clarifier.repository import create_task


def test_init_creates_all_tables(tmp_path):
    # init twice to prove idempotency, second run must not explode
    db = tmp_path / "h.db"
    init_db(db)
    init_db(db)
    tables = table_names(db)
    for expected in ("projects", "tasks", "providers", "models", "pull_requests", "agent_runs", "execution_events", "audit_logs"):
        assert expected in tables


def test_execution_events_are_append_only_and_ordered(tmp_path):
    db = tmp_path / "h.db"
    init_db(db)
    task_id, _ = create_task(db, "events")
    record_event(db, task_id, "node_started", {"attempt": 1}, "t1")
    record_event(db, task_id, "node_committed", {"sha": "abc"}, "t1")
    events = list_events(db, task_id)
    assert [event["event_type"] for event in events] == ["node_started", "node_committed"]
    assert events[-1]["payload"] == {"sha": "abc"}


def test_events_cli_works_without_config_file(tmp_path, capsys):
    # a fresh checkout can inspect its explicit database before `harness init`
    from harness.cli import main

    db = tmp_path / "h.db"
    init_db(db)
    task_id, _ = create_task(db, "cli events")
    record_event(db, task_id, "node_started", {}, "t1")
    assert main(["events", "--root", str(tmp_path), "--db", str(db), "--task", task_id, "--json"]) == 0
    assert task_id in capsys.readouterr().out


def test_task_show_cli_returns_public_snapshot(tmp_path, capsys):
    from harness.cli import main

    db = tmp_path / "h.db"
    init_db(db)
    task_id, branch = create_task(db, "snapshot")
    assert main(["task", "show", "--root", str(tmp_path), "--db", str(db), "--task", task_id, "--json"]) == 0
    output = capsys.readouterr().out
    assert task_id in output
    assert branch in output
    assert "CLARIFYING" in output


def test_init_db_and_table_names_close_their_handles(tmp_path, monkeypatch):
    # an open handle keeps the folder locked on windows (no rename, no delete) until the garbage collector runs
    import gc
    import sqlite3

    import pytest

    from harness import db

    made: list[sqlite3.Connection] = []
    real = db.connect

    def spy(path):
        conn = real(path)
        made.append(conn)
        return conn

    monkeypatch.setattr(db, "connect", spy)
    gc.disable()
    try:
        path = db.init_db(tmp_path / ".harness" / "h.db")
        db.table_names(path)
        assert len(made) == 2
        for conn in made:
            with pytest.raises(sqlite3.ProgrammingError):
                conn.execute("select 1")
    finally:
        gc.enable()
