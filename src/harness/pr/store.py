"""pull_requests table access, mirrors the tasks helpers in style."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from harness.db import connect


def create_or_update_pr(
    db_path: str | Path,
    task_id: str,
    source_branch: str,
    target_branch: str,
    diff_stat: str,
) -> str:
    # one row per task, refresh the diff on every create call
    with connect(db_path) as conn:
        row = conn.execute("SELECT id FROM pull_requests WHERE task_id=?", (task_id,)).fetchone()
        if row:
            conn.execute(
                "UPDATE pull_requests SET source_branch=?, target_branch=?, diff_stat=? WHERE task_id=?",
                (source_branch, target_branch, diff_stat, task_id),
            )
            return str(row["id"])
        pr_id = uuid.uuid4().hex
        conn.execute(
            "INSERT INTO pull_requests (id, task_id, source_branch, target_branch, diff_stat, reviewer_verdict) "
            "VALUES (?, ?, ?, ?, ?, 'PENDING')",
            (pr_id, task_id, source_branch, target_branch, diff_stat),
        )
        return pr_id


def set_verdict(
    db_path: str | Path,
    task_id: str,
    verdict: str,
    critique: list[str],
    reviewed_commit_sha: str | None = None,
) -> None:
    # reviewer writes here, merge reads here, single source of truth
    if verdict not in ("PENDING", "APPROVED", "CHANGES_REQUESTED"):
        raise ValueError(f"bad verdict: {verdict}")
    with connect(db_path) as conn:
        conn.execute(
            "UPDATE pull_requests SET reviewer_verdict=?, reviewer_critique=?, reviewed_commit_sha=? WHERE task_id=?",
            (verdict, json.dumps(critique, ensure_ascii=False), reviewed_commit_sha, task_id),
        )
        status = _status_for(verdict) if verdict != "PENDING" else "REVIEW_PENDING"
        conn.execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))


def _status_for(verdict: str) -> str:
    # approved tasks wait for the human merge, rejected ones go back to work
    return "REVIEW_PENDING" if verdict == "APPROVED" else "CHANGES_REQUESTED"


def fetch_pr(db_path: str | Path, task_id: str) -> dict:
    # full row plus parsed critique list for the cli screen
    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM pull_requests WHERE task_id=?", (task_id,)).fetchone()
    if row is None:
        raise KeyError(f"no pr for task: {task_id}")
    data = dict(row)
    try:
        data["critique"] = json.loads(data.get("reviewer_critique") or "[]")
    except (ValueError, TypeError):
        data["critique"] = []
    return data


def mark_merged(db_path: str | Path, task_id: str) -> None:
    # merge stamps both tables so the resource view counts the pr
    with connect(db_path) as conn:
        conn.execute(
            "UPDATE pull_requests SET merged_at=CURRENT_TIMESTAMP WHERE task_id=?",
            (task_id,),
        )
        conn.execute(
            "UPDATE tasks SET status='MERGED', completed_at=CURRENT_TIMESTAMP, worktree_path=NULL WHERE id=?",
            (task_id,),
        )
