"""sqlite bootstrap, plain stdlib so core stays dependency-free."""

from __future__ import annotations

import sqlite3
from pathlib import Path

# schema lives next to code, single source of truth for tables
_SCHEMA_CANDIDATES = [
    Path(__file__).resolve().parents[2] / "sql" / "schema.sql",
    Path.cwd() / "sql" / "schema.sql",
]


def find_schema_sql() -> Path:
    # try repo layout first, then frozen bundle data, scream if nothing found
    import sys

    candidates = list(_SCHEMA_CANDIDATES)
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        candidates.append(Path(meipass) / "sql" / "schema.sql")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("schema.sql not found, expected in sql/schema.sql")


def connect(db_path: str | Path) -> sqlite3.Connection:
    # row factory gives us dict-like rows, nicer than tuples
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def init_db(db_path: str | Path, schema_path: str | Path | None = None) -> Path:
    # create parent dirs, run schema, safe to call twice (if not exists)
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    schema_file = Path(schema_path) if schema_path else find_schema_sql()
    sql = schema_file.read_text(encoding="utf-8")
    conn = connect(db_path)
    try:
        # sqlite's own `with` only commits; the handle must be closed here, or on windows the project folder
        # stays locked (no rename, no delete) until a garbage collection happens to run
        with conn:
            conn.executescript(sql)
            # Small forward migrations keep existing local harness databases usable.
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(pull_requests)")}
            if "reviewed_commit_sha" not in columns:
                conn.execute("ALTER TABLE pull_requests ADD COLUMN reviewed_commit_sha VARCHAR(40)")
    finally:
        conn.close()
    return db_path


def table_names(db_path: str | Path) -> list[str]:
    # tiny helper for doctor checks and tests, no orm needed
    conn = connect(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') ORDER BY name"
        ).fetchall()
    finally:
        conn.close()
    # fts5 shadow tables and sqlite_sequence are implementation noise, hide them from callers
    return [
        row["name"]
        for row in rows
        if not row["name"].startswith("messages_fts_") and row["name"] != "sqlite_sequence"
    ]
