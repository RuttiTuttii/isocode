"""task row helpers for git-bus and worker, same tables as the clarifier."""

from __future__ import annotations

from pathlib import Path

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
