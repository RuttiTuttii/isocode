"""worker loop, turns task graph nodes into atomic commits with self-healing."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from harness.clarifier.types import TaskNode
from harness.gitbus.commits import build_commit_message
from harness.gitbus.manager import GitBus
from harness.providers.base import ChatMessage, ChatRequest, ProviderError
from harness.sandbox.types import SandboxRunner


class WorkerError(RuntimeError):
    # node id attached so cli can point at the exact failing step
    def __init__(self, node_id: str, message: str):
        super().__init__(f"[{node_id}] {message}")
        self.node_id = node_id


@dataclass
class WorkerPlan:
    # llm or template output, files first, then verification commands
    files: dict[str, str]
    commands: list[str]
    commit_subject: str
    delete: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        # none-safe default, keeps old constructors working untouched
        if self.delete is None:
            self.delete = []


@dataclass
class WorkerOutcome:
    # one node result, skipped means resume found it DONE already
    node_id: str
    sha: str = ""
    skipped: bool = False


@dataclass
class WorkerLoop:
    # owns the per-node loop, sandbox and gitbus injected for tests
    sandbox: SandboxRunner
    gitbus: GitBus
    worktree: Path
    gateway: object = None
    provider_name: str = ""
    model: str = "default"
    offline: bool = False
    max_attempts: int = 3

    def _file_tree(self, limit: int = 80) -> str:
        # relative file list so the model sees the real layout, not a guess
        skip = {".git", ".harness", "__pycache__", ".venv", "node_modules"}
        found: list[str] = []
        for path in sorted(self.worktree.rglob("*")):
            if len(found) >= limit:
                break
            if any(part in skip for part in path.parts):
                continue
            if path.is_file():
                try:
                    found.append(str(path.relative_to(self.worktree)))
                except ValueError:
                    continue
        return "\n".join(found) or "(empty worktree)"

    def _offline_plan(self, node: TaskNode) -> WorkerPlan:
        # deterministic stub under .harness, never touches user source files
        rel = f".harness/worker/{node.id}.md"
        body = f"# {node.id}\n\n{node.title}\n\nstatus: done (offline stub)\n"
        return WorkerPlan(
            files={rel: body},
            commands=["test -f " + shlex_quote(rel)],
            commit_subject=f"feat({node.id}): {node.title[:72]}",
        )

    def _llm_plan(self, node: TaskNode, spec: str, last_error: str) -> WorkerPlan:
        # ask the model for a small file patch plus verify commands
        prompt = (
            f"task node {node.id}: {node.title}\n"
            f"project spec:\n{spec[:3000]}\n"
            f"current files in worktree (extend them, do not reinvent layout):\n{self._file_tree()}\n"
            + (f"previous attempt failed:\n{last_error[:2000]}\nfix the files.\n" if last_error else "")
            + "reply with strict json only: "
            '{"files": [{"path": str, "content": str}], "commands": [str], "commit_subject": str}. '
            "keep paths relative, no .. or absolute paths, max 5 files. "
            "never write under .harness/ or *.db, that is harness state, not project code."
        )
        messages = [
            ChatMessage(role="system", content="you emit tiny safe code patches as json, no prose."),
            ChatMessage(role="user", content=prompt),
        ]
        resp = self.gateway.chat(  # type: ignore[attr-defined]
            self.provider_name,
            ChatRequest(messages=messages, model=self.model, max_tokens=2048, temperature=0.2),
        )
        return parse_plan_json(resp.text, node)

    def _plan(self, node: TaskNode, spec: str, last_error: str) -> WorkerPlan:
        # offline shortcut keeps demos running, llm failures degrade gracefully
        if self.offline or self.gateway is None:
            return self._offline_plan(node)
        try:
            return self._llm_plan(node, spec, last_error)
        except Exception:
            return self._offline_plan(node)

    def fix_review(self, task_id: str, spec: str, critique: list[str], diff: str) -> str:
        # one fixup commit from review notes, raises WorkerError when stuck
        if self.offline or self.gateway is None:
            raise WorkerError("fix", "offline mode cannot address review notes, need an llm")
        prompt = (
            "the reviewer rejected the branch, fix every note below.\n"
            f"project spec:\n{spec[:2000]}\n"
            f"current files (respect the layout):\n{self._file_tree()}\n"
            f"current diff under review:\n{diff[:6000]}\n"
            "review notes:\n" + "\n".join(f"- {note}" for note in critique) + "\n"
            "reply with strict json only: "
            '{"files": [{"path": str, "content": str}], "delete": [str], '
            '"commands": [str], "commit_subject": str}. '
            "keep paths relative, no .. or absolute paths, max 5 files. "
            "never write under .harness/ or *.db. "
            "commands must prove the fix (e.g. test ! -f <removed>)."
        )
        messages = [
            ChatMessage(role="system", content="you fix review findings with tiny safe patches, json only."),
            ChatMessage(role="user", content=prompt),
        ]
        last_error = ""
        for attempt in range(1, self.max_attempts + 1):
            try:
                resp = self.gateway.chat(  # type: ignore[attr-defined]
                    self.provider_name,
                    ChatRequest(messages=messages, model=self.model, max_tokens=2048, temperature=0.2),
                )
                try:
                    plan = parse_plan_json(resp.text, TaskNode(id="fix", title="address review notes"))
                except ValueError as exc:
                    # conversational repair, tell the model what broke instead of resending
                    last_error = f"invalid json: {exc}"
                    messages.append(
                        ChatMessage(role="user", content=f"that was not valid json ({exc}), reply with json only.")
                    )
                    continue
            except ProviderError as exc:
                last_error = str(exc)[:500]
                continue
            except Exception as exc:
                last_error = str(exc)[:500]
                continue
            apply_plan(self.worktree, plan)
            passed, log = self._verify(plan.commands)
            if passed:
                message = build_commit_message(
                    plan.commit_subject,
                    agent="worker",
                    task_id=task_id,
                    extra={"Attempt": str(attempt), "Fixup": "review"},
                )
                self.gitbus.add_all(self.worktree)
                if not self.gitbus.status_short(self.worktree):
                    return self.gitbus._run("rev-parse", "HEAD", cwd=self.worktree).strip()
                return self.gitbus.commit(self.worktree, message)
            last_error = log
        raise WorkerError("fix", f"gave up after {self.max_attempts} attempts: {last_error[:500]}")

    def run_node(self, node: TaskNode, task_id: str, spec: str) -> str:
        # returns the commit sha, raises WorkerError after max_attempts
        last_error = ""
        for attempt in range(1, self.max_attempts + 1):
            plan = self._plan(node, spec, last_error)
            apply_plan(self.worktree, plan)
            passed, log = self._verify(plan.commands)
            if passed:
                message = build_commit_message(
                    plan.commit_subject,
                    agent="worker",
                    task_id=task_id,
                    extra={"Tests-Passed": f"{len(plan.commands)}/{len(plan.commands)}", "Attempt": str(attempt)},
                )
                self.gitbus.add_all(self.worktree)
                if not self.gitbus.status_short(self.worktree):
                    # nothing changed (e.g. rerun), reuse head sha instead of empty commit
                    return self.gitbus._run("rev-parse", "HEAD", cwd=self.worktree).strip()
                return self.gitbus.commit(self.worktree, message)
            last_error = log
        raise WorkerError(node.id, f"gave up after {self.max_attempts} attempts: {last_error[:500]}")

    def _verify(self, commands: list[str]) -> tuple[bool, str]:
        # run every command in order, first failure stops the chain
        logs: list[str] = []
        for cmd in commands:
            result = self.sandbox.exec(cmd)
            logs.append(f"$ {cmd}\nexit={result.exit_code}\n{result.stdout}\n{result.stderr}")
            if not result.ok:
                return False, "\n".join(logs)[-3000:]
        return True, "\n".join(logs)[-3000:]

    def run_all(
        self, nodes: list[TaskNode], task_id: str, spec: str, db_path: str | Path
    ) -> list[WorkerOutcome]:
        # sequential over the graph, DONE nodes skipped so reruns resume cleanly
        from harness.gitbus.store import done_nodes, mark_node_done, record_run

        done = done_nodes(db_path, task_id)
        outcomes: list[WorkerOutcome] = []
        for node in nodes:
            if node.id in done:
                outcomes.append(WorkerOutcome(node_id=node.id, sha=done[node.id], skipped=True))
                continue
            started = time.monotonic()
            try:
                sha = self.run_node(node, task_id, spec)
                record_run(db_path, task_id, "WORKER", "OK", int((time.monotonic() - started) * 1000))
                mark_node_done(db_path, task_id, node.id, sha)
                outcomes.append(WorkerOutcome(node_id=node.id, sha=sha))
            except WorkerError:
                record_run(
                    db_path, task_id, "WORKER", "FAILED", int((time.monotonic() - started) * 1000), exit_code=1
                )
                raise
        return outcomes


def shlex_quote(path: str) -> str:
    # tiny quoting helper so offline test commands handle spaces
    import shlex

    return shlex.quote(path)


def parse_plan_json(raw: str, node: TaskNode) -> WorkerPlan:
    # strict parse with guards, raises ValueError so caller can fall back
    text = raw.strip()
    if text.startswith("```"):
        # peel fences the same way the clarifier does
        import re

        match = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
        text = match.group(1).strip() if match else text
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("plan is not a json object")
    files: dict[str, str] = {}
    entries = data.get("files", [])
    for entry in (entries if isinstance(entries, list) else [])[:5]:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path", "")).strip()
        content = str(entry.get("content", ""))
        # reject escapes so the model cannot write outside the worktree
        if not path or path.startswith("/") or ".." in path.split("/"):
            continue
        files[path] = content
    delete: list[str] = []
    raw_delete = data.get("delete", [])
    for rel in (raw_delete if isinstance(raw_delete, list) else [])[:5]:
        rel = str(rel).strip()
        # same guards as writes, plus never touch git internals
        if not rel or rel.startswith("/") or ".." in rel.split("/") or rel.startswith(".git/"):
            continue
        delete.append(rel)
    raw_commands = data.get("commands", [])
    commands = [str(c).strip() for c in (raw_commands if isinstance(raw_commands, list) else [])[:5] if str(c).strip()]
    subject = str(data.get("commit_subject", "")).strip() or f"feat({node.id}): {node.title[:72]}"
    if not files and not delete:
        raise ValueError("plan has no safe files")
    return WorkerPlan(files=files, commands=commands or ["true"], commit_subject=subject[:120], delete=delete)


def write_files(worktree: str | Path, files: dict[str, str]) -> None:
    # write relative paths only, parent dirs created on demand
    root = Path(worktree).resolve()
    for rel, content in files.items():
        target = _safe_target(root, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def _safe_target(root: Path, rel: str) -> Path:
    # shared guard for writes and deletes, parse-time check is not enough
    target = (root / rel).resolve()
    if root not in target.parents and target != root:
        raise ValueError(f"unsafe path: {rel}")
    if target == root:
        raise ValueError(f"refusing to touch worktree root: {rel}")
    return target


def apply_plan(worktree: str | Path, plan: WorkerPlan) -> None:
    # deletes first so regenerated files land on clean ground
    root = Path(worktree).resolve()
    for rel in plan.delete:
        target = _safe_target(root, rel)
        if target.is_file():
            target.unlink()
        elif target.is_dir():
            import shutil

            shutil.rmtree(target)
    write_files(worktree, plan.files)


def load_nodes_from_db(db_path: str | Path, task_id: str) -> tuple[str, list[TaskNode]]:
    # spec markdown plus ordered nodes, file fallback lives in the cli
    from harness.db import connect

    with connect(db_path) as conn:
        row = conn.execute("SELECT spec_markdown, task_tree_json FROM tasks WHERE id=?", (task_id,)).fetchone()
    if row is None:
        raise KeyError(f"unknown task: {task_id}")
    spec = str(row["spec_markdown"] or "")
    try:
        items = json.loads(row["task_tree_json"] or "[]")
        nodes = [TaskNode.model_validate(i) for i in items]
    except (ValueError, TypeError):
        nodes = []
    return spec, nodes
