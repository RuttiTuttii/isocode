"""task row helpers for git-bus and worker, same tables as the clarifier."""

from __future__ import annotations

from pathlib import Path
import json
import uuid

from harness.db import connect


def fetch_task(db_path: str | Path, task_id: str) -> dict[str, str | None]:
    # full row as a plain dict, KeyError-style failure when missing
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    if row is None:
        raise KeyError(f"unknown task: {task_id}")
    return dict(row)


def mark_in_sandbox(db_path: str | Path, task_id: str, worktree_path: str) -> None:
    # checkout VirtualFileSystem, worker may now write into the tree
    with connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET status='IN_SANDBOX', worktree_path=? WHERE id=?",
            (worktree_path, task_id),
        )


def mark_ready(db_path: str | Path, task_id: str) -> None:
    # worktree gone but spec intact, task returns to the queue
    with connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET status='READY_TO_RUN', worktree_path=NULL WHERE id=?",
            (task_id,),
        )


def record_run(
    db_path: str | Path,
    task_id: str,
    role: str,
    status: str,
    duration_ms: int = 0,
    exit_code: int = 0,
) -> None:
    # append-only execution log for the diploma resource view
    import uuid

    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO agent_runs (id, task_id, agent_role, status, duration_ms, exit_code) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (uuid.uuid4().hex, task_id, role, status, duration_ms, exit_code),
        )


def record_event(
    db_path: str | Path,
    task_id: str,
    event_type: str,
    payload: dict | None = None,
    node_id: str | None = None,
) -> str:
    """Append one redacted execution event for UI timelines and crash recovery."""
    event_id = uuid.uuid4().hex
    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO execution_events (id, task_id, node_id, event_type, payload_json) VALUES (?, ?, ?, ?, ?)",
            (event_id, task_id, node_id, event_type, json.dumps(payload or {}, ensure_ascii=False)),
        )
    return event_id


def list_events(db_path: str | Path, task_id: str, limit: int = 100) -> list[dict]:
    """Read the newest timeline entries in chronological order."""
    limit = max(1, min(int(limit), 500))
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, task_id, node_id, event_type, payload_json, created_at "
            "FROM execution_events WHERE task_id=? ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (task_id, limit),
        ).fetchall()
    events: list[dict] = []
    for row in reversed(rows):
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except (TypeError, ValueError):
            payload = {}
        events.append({**dict(row), "payload": payload})
        events[-1].pop("payload_json", None)
    return events


def events_after(db_path: str | Path, task_id: str, after_rowid: int = 0, limit: int = 500) -> list[dict]:
    """Rows newer than a cursor, oldest first; the stream tails the timeline with this."""
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT rowid AS rowid, id, task_id, node_id, event_type, payload_json, created_at "
            "FROM execution_events WHERE task_id=? AND rowid>? ORDER BY rowid LIMIT ?",
            (task_id, int(after_rowid), max(1, int(limit))),
        ).fetchall()
    events: list[dict] = []
    for row in rows:
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except (TypeError, ValueError):
            payload = {}
        item = dict(row)
        item.pop("payload_json", None)
        item["payload"] = payload if isinstance(payload, dict) else {}
        events.append(item)
    return events


def done_nodes(db_path: str | Path, task_id: str) -> dict[str, str]:
    # node_id -> sha for finished nodes, drives resume on reruns
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT node_id, sha FROM worker_progress WHERE task_id=? AND status='DONE'",
            (task_id,),
        ).fetchall()
    return {str(row["node_id"]): str(row["sha"]) for row in rows}


def mark_node_done(db_path: str | Path, task_id: str, node_id: str, sha: str) -> None:
    # upsert so retries overwrite, never duplicate
    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO worker_progress (task_id, node_id, sha, status) VALUES (?, ?, ?, 'DONE') "
            "ON CONFLICT(task_id, node_id) DO UPDATE SET sha=excluded.sha, status='DONE', "
            "updated_at=CURRENT_TIMESTAMP",
            (task_id, node_id, sha),
        )
