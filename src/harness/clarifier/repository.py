"""sqlite persistence for tasks and interview turns, plain sql, no orm."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from pathlib import Path

from harness.clarifier.types import ConversationTurn, SpecResult
from harness.db import connect

# branch-safe slug, task/<id>-<slug> comes from here later
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(title: str) -> str:
    # lowercase, dashes, trimmed, branch-friendly
    slug = _SLUG_RE.sub("-", title.lower()).strip("-")
    return slug[:40] or "task"


def new_task_id() -> str:
    # short hex id, readable in branch names and logs
    return uuid.uuid4().hex[:8]


def create_task(db_path: str | Path, title: str) -> tuple[str, str]:
    # insert a clarifying task, returns (id, branch_name) for week 3 reuse
    task_id = new_task_id()
    branch = f"task/{task_id}-{slugify(title)}"
    with connect(db_path) as conn:
        project_id = _ensure_project(conn)
        conn.execute(
            "INSERT INTO tasks (id, project_id, title, status, branch_name) VALUES (?, ?, ?, 'CLARIFYING', ?)",
            (task_id, project_id, title, branch),
        )
    return task_id, branch


def _ensure_project(conn: sqlite3.Connection) -> str:
    # reuse the first project or create a default one, cli runs without setup screens
    row = conn.execute("SELECT id FROM projects LIMIT 1").fetchone()
    if row:
        return str(row["id"])
    project_id = uuid.uuid4().hex
    conn.execute(
        "INSERT INTO projects (id, name, root_path) VALUES (?, ?, ?)",
        (project_id, "default", "."),
    )
    return project_id


def save_question(
    db_path: str | Path, task_id: str, step: int, question: str, reasoning: str, options: list[str]
) -> None:
    # upsert so reruns do not violate the unique(task, step) constraint
    with connect(db_path) as conn:
        conn.execute(
            """INSERT INTO clarification_questions (id, task_id, step_index, question_text, reasoning, options_json)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(task_id, step_index) DO UPDATE SET
                 question_text=excluded.question_text, reasoning=excluded.reasoning,
                 options_json=excluded.options_json""",
            (uuid.uuid4().hex, task_id, step, question, reasoning, json.dumps(options, ensure_ascii=False)),
        )


def save_answer(db_path: str | Path, task_id: str, step: int, answer: str) -> None:
    # answer arrives after the question row exists, update in place
    with connect(db_path) as conn:
        conn.execute(
            "UPDATE clarification_questions SET user_answer=?, answered_at=CURRENT_TIMESTAMP "
            "WHERE task_id=? AND step_index=?",
            (answer, task_id, step),
        )


def load_history(db_path: str | Path, task_id: str) -> list[ConversationTurn]:
    # ordered turns for prompts and spec rendering
    with connect(db_path) as conn:
        rows = conn.execute(
            "SELECT step_index, question_text, reasoning, options_json, user_answer "
            "FROM clarification_questions WHERE task_id=? ORDER BY step_index",
            (task_id,),
        ).fetchall()
    turns = []
    for row in rows:
        try:
            options = json.loads(row["options_json"]) if row["options_json"] else []
        except (ValueError, TypeError):
            options = []
        turns.append(
            ConversationTurn(
                step_index=int(row["step_index"]),
                question_text=str(row["question_text"]),
                reasoning=str(row["reasoning"] or ""),
                options=list(options),
                answer_text=str(row["user_answer"] or ""),
            )
        )
    return turns


def finish_task(db_path: str | Path, task_id: str, spec: SpecResult) -> None:
    # store spec + task graph, flip status so week 3 can pick it up
    tree_json = json.dumps([n.model_dump() for n in spec.task_tree], ensure_ascii=False)
    with connect(db_path) as conn:
        conn.execute(
            "UPDATE tasks SET status='READY_TO_RUN', spec_markdown=?, task_tree_json=? WHERE id=?",
            (spec.spec_markdown, tree_json, task_id),
        )
