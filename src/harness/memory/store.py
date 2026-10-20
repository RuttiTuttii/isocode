"""message store over sqlite, secrets are scrubbed before they touch disk."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from pydantic import BaseModel

from harness.db import connect

_ROLES = {"system", "user", "assistant", "tool"}

# token shapes we never persist, same promise as execution_events
_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[=:]\s*\S+"),
]


class Hit(BaseModel):
    # one search result, snippet already highlighted with [ ]
    id: int
    task_id: str | None
    role: str
    agent_role: str
    snippet: str
    created_at: str


def redact(text: str) -> str:
    # cheap regex pass, not a vault: keeps obvious keys out of the index
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[redacted]", text)
    return text


def record_message(
    db_path: str | Path,
    role: str,
    content: str,
    *,
    task_id: str | None = None,
    session_id: str = "",
    agent_role: str = "WORKER",
    tool_name: str | None = None,
    tokens: int = 0,
) -> int:
    # append-only, returns the row id so callers can link events to turns
    if role not in _ROLES:
        raise ValueError(f"unknown role: {role}")
    with connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO messages(task_id, session_id, agent_role, role, content, tool_name, tokens)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (task_id, session_id, agent_role, role, redact(content), tool_name, tokens),
        )
        return int(cur.lastrowid)


def _fts_query(text: str) -> str:
    # user text becomes quoted prefix terms, so punctuation can't break MATCH syntax
    terms = re.findall(r"\w+", text, flags=re.UNICODE)
    return " ".join(f'"{term}"*' for term in terms)


def search_messages(
    db_path: str | Path,
    query: str,
    *,
    task_id: str | None = None,
    limit: int = 20,
) -> list[Hit]:
    # best bm25 matches first, empty query is an empty result not an error
    match = _fts_query(query)
    if not match:
        return []
    sql = (
        "SELECT m.id, m.task_id, m.role, m.agent_role, m.created_at,"
        " snippet(messages_fts, 0, '[', ']', '…', 16) AS snippet"
        " FROM messages_fts JOIN messages m ON m.id = messages_fts.rowid"
        " WHERE messages_fts MATCH ?"
    )
    params: list[object] = [match]
    if task_id:
        sql += " AND m.task_id = ?"
        params.append(task_id)
    sql += " ORDER BY bm25(messages_fts) LIMIT ?"
    params.append(limit)
    with connect(db_path) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [Hit(**{key: row[key] for key in row.keys()}) for row in rows]


def recent_messages(db_path: str | Path, task_id: str, limit: int = 50) -> list[dict]:
    # chronological tail of one task dialog, for context rebuild after a crash
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT * FROM (SELECT * FROM messages WHERE task_id=? ORDER BY id DESC LIMIT ?) ORDER BY id",
            (task_id, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def backfill_clarifications(db_path: str | Path) -> int:
    # one-shot import of old interviews, idempotent via a session marker
    added = 0
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT task_id, step_index, question_text, user_answer FROM clarification_questions"
            " ORDER BY task_id, step_index"
        ).fetchall()
        for row in rows:
            session = f"clarify:{row['task_id']}:{row['step_index']}"
            if conn.execute("SELECT 1 FROM messages WHERE session_id=? LIMIT 1", (session,)).fetchone():
                continue
            conn.execute(
                "INSERT INTO messages(task_id, session_id, agent_role, role, content) VALUES (?,?,?,?,?)",
                (row["task_id"], session, "CLARIFIER", "assistant", redact(row["question_text"])),
            )
            added += 1
            if row["user_answer"]:
                conn.execute(
                    "INSERT INTO messages(task_id, session_id, agent_role, role, content) VALUES (?,?,?,?,?)",
                    (row["task_id"], session, "CLARIFIER", "user", redact(row["user_answer"])),
                )
                added += 1
    return added
