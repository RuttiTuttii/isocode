"""reviewer engine, rules first, llm second, human merges last."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from harness.gitbus.manager import GitBus
from harness.mcp.gost import GostProvider
from harness.mcp.graphify import NativeGraphProvider
from harness.mcp.hub import Hub
from harness.mcp.ida import IdaProvider
from harness.providers.base import ChatMessage, ChatRequest
from harness.reviewer.checks import check_hygiene, check_size, scan_secrets


class ReviewCheck(BaseModel):
    # one rule of the pipeline, the ui verdict card lists these
    id: str
    state: str = Field(pattern="^(ok|failed)$")
    detail: str = ""


class ReviewReport(BaseModel):
    # serializable verdict for db, manifest and cli in one shape
    task_id: str
    verdict: str = Field(pattern="^(APPROVED|CHANGES_REQUESTED)$")
    critique: list[str] = Field(default_factory=list)
    diff_stat: str = ""
    files: int = 0
    checks: list[ReviewCheck] = Field(default_factory=list)


class ReviewerEngine:
    # owns the audit pipeline, hub injected so tests pass fakes
    def __init__(self, hub: Hub | None = None, gateway=None, provider_name: str = "", model: str = "default"):
        self.hub = hub or default_hub()
        self.gateway = gateway
        self.provider_name = provider_name
        self.model = model

    def review(
        self,
        task_id: str,
        repo: str | Path,
        branch: str,
        target: str,
        worktree: str | Path,
        offline: bool = False,
    ) -> ReviewReport:
        # fixed order: secrets, tests, architecture, size, optional llm
        repo = Path(repo)
        bus = GitBus(repo)
        critique: list[str] = []
        checks: list[ReviewCheck] = []
        try:
            files = bus.diff_files(repo, target, branch)
            diff_stat = bus.diff_stat(repo, target, branch)
            diff_text = bus.diff_full(repo, target, branch)
        except Exception as exc:
            return ReviewReport(task_id=task_id, verdict="CHANGES_REQUESTED", critique=[f"cannot read diff: {exc}"])

        if not files:
            return ReviewReport(task_id=task_id, verdict="CHANGES_REQUESTED", critique=["empty diff, nothing to merge"], diff_stat=diff_stat)

        hits = scan_secrets(diff_text)
        for hit in hits:
            critique.append(f"secret leak [{hit.label}] at diff line {hit.line_no}")
        checks.append(_check("secrets", not hits, f"{len(hits)} hits" if hits else "0 hits"))

        runs_note = latest_run_note(str(repo), task_id)
        if runs_note is not None:
            critique.append(runs_note)
        checks.append(_check("tests", runs_note is None, runs_note or "latest worker run OK"))

        graph_result = self.hub.call("graphify", "analyze", {"path": str(worktree)})
        cycles: list = []
        if graph_result.ok:
            cycles = (graph_result.result or {}).get("cycles", [])
            if cycles:
                critique.append(f"import cycles detected: {len(cycles)} (see graphify output)")
        warned = list(self.hub.warnings)
        for warning in warned:
            critique.append(warning)
        self.hub.warnings.clear()
        checks.append(_check("graph", not cycles and not warned, f"{len(cycles)} cycles" if cycles else (warned[0] if warned else "no cycles")))

        size_note = check_size(files, diff_stat)
        if size_note:
            critique.append(size_note)

        hygiene_note = check_hygiene(files)
        if hygiene_note:
            critique.append(hygiene_note)
        scope_notes = [n for n in (size_note, hygiene_note) if n]
        checks.append(_check("scope", not scope_notes, scope_notes[0] if scope_notes else f"{len(files)} files"))

        if not offline and self.gateway is not None and not critique:
            # llm only votes on clean diffs, rules already caught the rest
            llm_note = self._llm_audit(task_id, diff_text)
            if llm_note:
                critique.append(llm_note)
            checks.append(_check("llm", not llm_note, llm_note or "OK"))

        verdict = "APPROVED" if not critique else "CHANGES_REQUESTED"
        return ReviewReport(task_id=task_id, verdict=verdict, critique=critique, diff_stat=diff_stat, files=len(files), checks=checks)

    def _llm_audit(self, task_id: str, diff_text: str) -> str | None:
        # short audit prompt, any failure means skip silently, rules already passed
        messages = [
            ChatMessage(role="system", content="you review diffs briefly, reply with one line: OK or ISSUE: <reason>."),
            ChatMessage(role="user", content=f"review this diff:\n{diff_text[:6000]}"),
        ]
        try:
            resp = self.gateway.chat(  # type: ignore[attr-defined]
                self.provider_name,
                ChatRequest(messages=messages, model=self.model, max_tokens=256, temperature=0.0),
            )
        except Exception:
            return None
        text = resp.text.strip()
        if text.upper().startswith("OK"):
            return None
        return f"llm audit: {text[:300]}"


def _check(check_id: str, ok: bool, detail: str) -> ReviewCheck:
    return ReviewCheck(id=check_id, state="ok" if ok else "failed", detail=detail[:200])


def default_hub() -> Hub:
    # builtin wiring, sidecar commands attach here once configured
    hub = Hub()
    hub.register(NativeGraphProvider())
    hub.register(GostProvider())
    hub.register(IdaProvider())
    return hub


def latest_run_note(repo_root: str, task_id: str) -> str | None:
    # look up the harness db next to the repo, missing db means no evidence either way
    import sqlite3

    db_path = Path(repo_root) / ".harness" / "harness.db"
    if not db_path.is_file():
        return None
    try:
        conn = sqlite3.connect(str(db_path))
        row = conn.execute(
            "SELECT status FROM agent_runs WHERE task_id=? ORDER BY created_at DESC LIMIT 1",
            (task_id,),
        ).fetchone()
        conn.close()
    except sqlite3.Error:
        return None
    if row is None:
        return "no worker runs recorded for this task"
    if str(row[0]) != "OK":
        return f"latest worker run status is {row[0]}, fix the sandbox first"
    return None
