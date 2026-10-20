"""ui event stream, turns stored execution_events rows into the NDJSON events of docs/UI_EVENTS.md."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from harness.db import connect
from harness.gitbus.store import events_after, fetch_task

STREAM_VERSION = 1

# tasks.status -> phase id shown in the task card strip
PHASE_BY_STATUS = {
    "CLARIFYING": "clarify",
    "READY_TO_RUN": "sandbox",
    "IN_SANDBOX": "sandbox",
    "CHANGES_REQUESTED": "sandbox",
    "REVIEW_PENDING": "review",
    "MERGED": "merged",
}

ATTEMPT_KINDS = ("invalid_json", "policy", "verify", "provider", "undeclared_changes")

# secret shapes scrubbed before anything leaves the core, same spirit as reviewer.checks
_REDACTIONS = [
    (re.compile(r"(?i)\b(api[_-]?key|token|secret|passwd|password)(\s*[:=]\s*)(['\"]?)[^\s'\"]{4,}"), r"\1\2\3***"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "AKIA***"),
    (re.compile(r"ghp_[A-Za-z0-9]{20,}"), "ghp_***"),
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "sk-***"),
    (re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"), "-----BEGIN PRIVATE KEY (redacted)-----"),
]


def redact(text: str) -> str:
    # events are public timeline data, never let a key ride along in a log line
    for pattern, repl in _REDACTIONS:
        text = pattern.sub(repl, text)
    return text


def clip_lines(text: str, max_lines: int = 40, max_chars: int = 300) -> list[str]:
    # keep the tail, that is where failures live; each line is clipped and redacted
    lines = [redact(line.rstrip())[:max_chars] for line in text.splitlines()]
    lines = [line for line in lines if line.strip()]
    return lines[-max_lines:]


def parse_unified_diff(text: str, max_files: int = 6, max_lines: int = 40) -> list[dict[str, Any]]:
    """Shape `git show -U2` output into the diff card model: path, add, del, lines."""
    files: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    in_hunk = False
    for raw in text.splitlines():
        if raw.startswith("diff --git "):
            if len(files) >= max_files:
                current = None
                in_hunk = False
                continue
            current = {"path": raw.rsplit(" b/", 1)[-1], "add": 0, "del": 0, "lines": []}
            files.append(current)
            in_hunk = False
        elif current is None:
            continue
        elif raw.startswith("@@"):
            in_hunk = True
        elif not in_hunk:
            continue
        elif raw.startswith("+") or raw.startswith("-") or raw.startswith(" "):
            kind = {"+": "add", "-": "del", " ": "ctx"}[raw[0]]
            if kind == "add":
                current["add"] += 1
            elif kind == "del":
                current["del"] += 1
            if len(current["lines"]) < max_lines:
                current["lines"].append({"kind": kind, "text": redact(raw[1:])[:200]})
    return files


class Translator:
    """Stateful row -> event mapper. State is only derived delegation status, never invented."""

    def __init__(self, task: dict[str, Any]):
        self.task = task
        self.seq = 0
        self._state: dict[str, str] = {}
        self._resting: dict[str, str] = {}
        self._reviewer_open = False
        self._phase: str | None = None

    def _event(self, etype: str, ts: str | None, **fields: Any) -> dict[str, Any]:
        self.seq += 1
        return {"v": STREAM_VERSION, "seq": self.seq, "ts": ts, "type": etype, **fields}

    def _phase_event(self, ts: str | None, phase: str, **extra: Any) -> dict[str, Any]:
        self._phase = phase
        return self._event("task_phase", ts, task_id=str(self.task["id"]), phase=phase, **extra)

    def start(self, from_status: bool = True) -> list[dict[str, Any]]:
        # the task card exists before any worker row does, so it comes from the tasks table.
        # a history replay must not open with the final status, its phases come from the rows
        task = self.task
        out = [
            self._event(
                "task_created",
                task.get("created_at"),
                task_id=str(task["id"]),
                title=str(task.get("title") or task["id"]),
                branch=str(task.get("branch_name") or ""),
            )
        ]
        phase = PHASE_BY_STATUS.get(str(task.get("status")))
        if phase and from_status:
            out.append(self._phase_event(task.get("created_at"), phase))
        return out

    def _scope(self, node: str | None) -> str | None:
        if node:
            return f"worker:{node}"
        return "reviewer" if self._reviewer_open else None

    def _set_state(self, out: list, ts: str | None, delegation: str | None, state: str, resting: bool = True) -> None:
        if delegation is None or self._state.get(delegation) == state:
            return
        self._state[delegation] = state
        if resting:
            self._resting[delegation] = state
        out.append(self._event("delegation_state", ts, delegation=delegation, state=state))

    def feed(self, row: dict[str, Any]) -> list[dict[str, Any]]:
        etype = str(row["event_type"])
        payload: dict[str, Any] = row.get("payload") or {}
        node = row.get("node_id")
        ts = row.get("created_at")
        task_id = str(row.get("task_id") or self.task["id"])
        scope = self._scope(node)
        out: list[dict[str, Any]] = []

        if etype in ("node_started", "node_skipped"):
            delegation = f"worker:{node}"
            if self._phase != "sandbox":
                out.append(self._phase_event(ts, "sandbox"))
            out.append(
                self._event(
                    "delegation_started", ts, delegation=delegation, agent="worker", node=node,
                    brief=str(payload.get("title") or node),
                )
            )
            self._state[delegation] = "thinking"
            out.append(self._event("delegation_state", ts, delegation=delegation, state="thinking"))
            if etype == "node_skipped":
                self._set_state(out, ts, delegation, "done")
                out[-1]["sha"] = payload.get("sha")
                out[-1]["skipped"] = True
        elif etype == "node_committed":
            self._set_state(out, ts, scope, "done")
            if out:
                out[-1].update(sha=payload.get("sha"), duration_ms=payload.get("duration_ms"))
        elif etype == "node_failed":
            self._set_state(out, ts, scope, "error")
            if out:
                out[-1]["error"] = payload.get("error")
        elif etype == "command_started":
            self._set_state(out, ts, scope, "running")
            out.append(
                self._event(
                    "command_started", ts, delegation=scope, command_id=payload.get("command_id"),
                    command=payload.get("command"), cwd=payload.get("cwd"),
                )
            )
        elif etype == "command_finished":
            for line in payload.get("lines") or []:
                out.append(
                    self._event(
                        "command_output", ts, delegation=scope, command_id=payload.get("command_id"),
                        kind=line.get("kind", "out"), line=line.get("text", ""),
                    )
                )
            out.append(
                self._event(
                    "command_finished", ts, delegation=scope, command_id=payload.get("command_id"),
                    exit_code=payload.get("exit_code"), duration_ms=payload.get("duration_ms"),
                )
            )
        elif etype == "attempt_failed":
            self._set_state(out, ts, scope, "thinking")
            out.append(
                self._event(
                    "attempt_failed", ts, delegation=scope, kind=payload.get("kind"),
                    detail=payload.get("detail", ""), attempt=payload.get("attempt"), max=payload.get("max"),
                )
            )
        elif etype in ("diff_ready", "usage", "turn_finished", "review_check", "decision_requested"):
            out.append(self._event(etype, ts, delegation=scope, **payload))
        elif etype == "tool_call_started":
            if scope:
                self._state.setdefault(scope, "thinking")
                self._resting.setdefault(scope, self._state[scope])
            self._set_state(out, ts, scope, "calling", resting=False)
            out.append(self._event("tool_call_started", ts, delegation=scope, **payload))
        elif etype == "tool_call_finished":
            out.append(self._event("tool_call_finished", ts, delegation=scope, **payload))
            if scope:
                self._set_state(out, ts, scope, self._resting.get(scope, "thinking"), resting=False)
        elif etype == "breaker_opened":
            out.append(self._event("breaker_opened", ts, delegation=scope, **payload))
        elif etype == "review_started":
            out.append(self._phase_event(ts, "review"))
            self._reviewer_open = True
            out.append(
                self._event(
                    "delegation_started", ts, delegation="reviewer", agent="reviewer", node=None,
                    brief=f"Проверить ветку против {payload.get('target', 'main')}",
                )
            )
            self._state["reviewer"] = "reviewing"
            self._resting["reviewer"] = "reviewing"
            out.append(self._event("delegation_state", ts, delegation="reviewer", state="reviewing"))
        elif etype == "review_completed":
            self._set_state(out, ts, "reviewer", "done")
            self._reviewer_open = False
            verdict = str(payload.get("verdict", ""))
            if verdict == "APPROVED":
                out.append(
                    self._event("decision_requested", ts, delegation=None, kind="merge", verdict=verdict,
                                files=payload.get("files"))
                )
            else:
                out.append(self._phase_event(ts, "sandbox", reason="changes_requested", critique=payload.get("critique") or []))
        elif etype == "merge_completed":
            out.append(self._phase_event(ts, "merged", sha=payload.get("sha")))
        return out


def _load(db_path: str | Path, task_id: str) -> Translator:
    return Translator(fetch_task(db_path, task_id))


def snapshot(db_path: str | Path, task_id: str) -> list[dict[str, Any]]:
    # whole history of one task as stream events, no waiting
    events: list[dict[str, Any]] = []
    follow(db_path, task_id, events.append, tail=False)
    return events


def follow(
    db_path: str | Path,
    task_id: str,
    emit: Callable[[dict[str, Any]], None],
    *,
    only_new: bool = False,
    tail: bool = True,
    poll_s: float = 0.25,
    timeout_s: float = 3600.0,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Print history, then tail the table. Returns why it stopped: finished, timeout or snapshot."""
    translator = _load(db_path, task_id)
    cursor = 0
    if only_new:
        with connect(db_path) as conn:
            row = conn.execute("SELECT COALESCE(MAX(rowid), 0) AS m FROM execution_events WHERE task_id=?", (task_id,)).fetchone()
        cursor = int(row["m"])
    # live view starts from the stored status; a replay derives its phases from the rows themselves
    for event in translator.start(from_status=only_new or not events_after(db_path, task_id, 0, limit=1)):
        emit(event)
    while True:
        rows = events_after(db_path, task_id, cursor)
        if not rows:
            break
        for row in rows:
            cursor = row["rowid"]
            for event in translator.feed(row):
                emit(event)
    if not tail:
        return "snapshot"
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        sleep(poll_s)
        for row in events_after(db_path, task_id, cursor):
            cursor = row["rowid"]
            finished = False
            for event in translator.feed(row):
                emit(event)
                finished = finished or event["type"] == "turn_finished"
            if finished:
                return "finished"
    return "timeout"
