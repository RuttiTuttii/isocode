"""db tests, real sqlite in tmp dir, no mocks needed."""

from harness.db import init_db, table_names


def test_init_creates_all_tables(tmp_path):
    # init twice to prove idempotency, second run must not explode
    db = tmp_path / "h.db"
    init_db(db)
    init_db(db)
    tables = table_names(db)
    for expected in ("projects", "tasks", "providers", "models", "pull_requests", "agent_runs", "audit_logs"):
        assert expected in tables
