"""worker loop, turns task graph nodes into atomic commits with self-healing."""

from __future__ import annotations

import json
import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path

from harness.clarifier.types import TaskNode
from harness.gitbus.commits import build_commit_message
from harness.gitbus.manager import GitBus
from harness.gitbus.store import record_event
from harness.providers.base import ChatMessage, ChatRequest, ProviderError
from harness.sandbox.types import SandboxRunner
from harness.sandbox.context import BUILTIN_CONTEXT
from harness.stream import clip_lines, parse_unified_diff, redact


class WorkerError(RuntimeError):
    # node id attached so cli can point at the exact failing step
    def __init__(self, node_id: str, message: str):
        super().__init__(f"[{node_id}] {message}")
        self.node_id = node_id


class PlanFormatError(ValueError):
    # model answered, but not with a usable plan; recoverable by asking again (ui kind: invalid_json)
    pass


@dataclass
class WorkerPlan:
    # llm or template output, files first, then verification commands
    files: dict[str, str]
    commands: list[str]
    commit_subject: str
    delete: list[str] = None  # type: ignore[assignment]
    read_files: list[str] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        # none-safe default, keeps old constructors working untouched
        if self.delete is None:
            self.delete = []
        if self.read_files is None:
            self.read_files = []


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
    memory_db: str | Path | None = None  # set by run_all, dialog turns land here
    memory_task: str | None = None
    # transient provider errors get this many extra tries, pausing 1s, 2s, ... between them
    provider_retries: int = 3
    provider_backoff_s: float = 2.0
    _sleep: object = time.sleep
    _snapshot_paths: set[str] = None  # type: ignore[assignment]
    _snapshot_hashes: dict[str, str] = None  # type: ignore[assignment]
    # event stream state, run_all arms it; without a db every _emit is a no-op
    _db_path: object = None
    _task_id: str = ""
    _node_id: str | None = None
    _tokens_in: int = 0
    _tokens_out: int = 0
    _verify_detail: str = ""

    def __post_init__(self) -> None:
        if self._snapshot_paths is None:
            self._snapshot_paths = set()
        if self._snapshot_hashes is None:
            self._snapshot_hashes = {}

    def _emit(self, event_type: str, payload: dict, node_id: str | None = None) -> None:
        # timeline is telemetry for the ui, a broken write must never fail the node
        if self._db_path is None:
            return
        try:
            record_event(self._db_path, self._task_id, event_type, payload, node_id or self._node_id)  # type: ignore[arg-type]
        except Exception:
            pass

    def _attempt_failed(self, kind: str, detail: str, attempt: int) -> None:
        self._emit(
            "attempt_failed",
            {"kind": kind, "detail": redact(detail.strip())[:300], "attempt": attempt, "max": self.max_attempts},
        )

    def _rollback(self) -> None:
        # a failed attempt must not poison the next one, back to HEAD (best effort, the retry still runs)
        try:
            self.gitbus.reset_worktree(self.worktree)
        except Exception:
            pass

    def _emit_diff(self, sha: str) -> None:
        # what the commit changed, shaped for the diff card
        try:
            text = self.gitbus._run("show", "--format=", "-U2", sha, cwd=self.worktree)
            branch = self.gitbus._run("rev-parse", "--abbrev-ref", "HEAD", cwd=self.worktree).strip()
        except Exception:
            return
        files = parse_unified_diff(text)
        if files:
            self._emit("diff_ready", {"branch": branch, "sha": sha, "files": files})

    def _file_tree(self, limit: int = 80) -> str:
        # relative file list so the model sees the real layout, not a guess
        skip = {".git", ".harness", "__pycache__", ".venv", "node_modules"}
        found: list[str] = []
        for path in sorted(self.worktree.rglob("*")):
            if len(found) >= limit:
                break
            # judge the path inside the worktree only, the worktree itself lives under .harness/worktrees
            try:
                rel = path.relative_to(self.worktree)
            except ValueError:
                continue
            if any(part in skip for part in rel.parts):
                continue
            if path.is_file():
                found.append(rel.as_posix())  # forward slashes on every OS: the model writes them that way
        return "\n".join(found) or "(empty worktree)"

    def _workspace_snapshot(self, limit: int = 40, max_bytes: int = 12000) -> str:
        """Give the model contents it may safely reason about, not just names."""
        skip = {".git", ".harness", "__pycache__", ".venv", "node_modules"}
        chunks: list[str] = []
        total = 0
        self._snapshot_paths.clear()
        self._snapshot_hashes.clear()
        for path in sorted(self.worktree.rglob("*")):
            if len(chunks) >= limit or not path.is_file():
                continue
            try:
                rel_path = path.relative_to(self.worktree)
                if any(part in skip for part in rel_path.parts):
                    continue
                data = path.read_bytes()
                if b"\0" in data or len(data) > 6000:
                    continue
                rel = rel_path.as_posix()
                piece = f"--- {rel} ---\n{data.decode('utf-8', errors='replace')}\n"
                if total + len(piece) > max_bytes:
                    break
                self._snapshot_paths.add(rel)
                self._snapshot_hashes[rel] = hashlib.sha256(data).hexdigest()
                chunks.append(piece)
                total += len(piece)
            except (OSError, ValueError):
                continue
        return "\n".join(chunks) or "(no readable project files)"

    def _remember(self, role: str, content: str) -> None:
        # best effort: losing a memory row must never fail a worker node
        if not self.memory_db:
            return
        try:
            from harness.memory import record_message

            record_message(self.memory_db, role, content, task_id=self.memory_task, agent_role="WORKER")
        except Exception:  # noqa: BLE001
            pass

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
            f"readable file contents (you may only edit existing files shown here):\n{self._workspace_snapshot()}\n"
            + (f"previous attempt failed:\n{last_error[:2000]}\nfix the files.\n" if last_error else "")
            + "reply with strict json only: "
            '{"read_files": [str], "files": [{"path": str, "content": str}], "commands": [str], "commit_subject": str}. '
            "keep paths relative, no .. or absolute paths, max 5 files. "
            "never write under .harness/ or *.db, that is harness state, not project code."
            + (f"\n{caps}" if (caps := getattr(self.sandbox, "capabilities", "")) else "")
        )
        messages = [
            ChatMessage(role="system", content=BUILTIN_CONTEXT + "\nReturn only the requested JSON patch, no prose."),
            ChatMessage(role="user", content=prompt),
        ]
        resp = self.gateway.chat(  # type: ignore[attr-defined]
            self.provider_name,
            ChatRequest(messages=messages, model=self.model, max_tokens=2048, temperature=0.2),
        )
        self._tokens_in += resp.prompt_tokens
        self._tokens_out += resp.completion_tokens
        self._emit(
            "usage",
            {
                "input": resp.prompt_tokens,
                "output": resp.completion_tokens,
                "used": resp.prompt_tokens + resp.completion_tokens,
                "model": resp.model,
            },
        )
        self._remember("user", prompt)
        self._remember("assistant", resp.text)
        try:
            return parse_plan_json(resp.text, node)
        except ValueError as exc:
            raise PlanFormatError(str(exc)) from exc

    def _plan(self, node: TaskNode, spec: str, last_error: str) -> WorkerPlan:
        # offline is an explicit demo mode; model failures must remain failures
        if self.offline:
            return self._offline_plan(node)
        if self.gateway is None:
            raise WorkerError(node.id, "no model gateway configured; use --offline only for a demo")
        retry = 0
        while True:
            try:
                return self._llm_plan(node, spec, last_error)
            except PlanFormatError:
                raise
            except ProviderError as exc:
                if retry < self.provider_retries and _transient(exc):
                    # ladder step 4: wait and ask again before giving the node up
                    self._sleep(self.provider_backoff_s * 2**retry)  # type: ignore[operator]
                    retry += 1
                    continue
                raise WorkerError(node.id, f"model request failed: {exc}") from exc
            except Exception as exc:
                raise WorkerError(node.id, f"model plan failed: {exc}") from exc

    def fix_review(self, task_id: str, spec: str, critique: list[str], diff: str) -> str:
        # one fixup commit from review notes, raises WorkerError when stuck
        if self.offline or self.gateway is None:
            raise WorkerError("fix", "offline mode cannot address review notes, need an llm")
        prompt = (
            "the reviewer rejected the branch, fix every note below.\n"
            f"project spec:\n{spec[:2000]}\n"
            f"current files (respect the layout):\n{self._file_tree()}\n"
            f"readable file contents:\n{self._workspace_snapshot()}\n"
            f"current diff under review:\n{diff[:6000]}\n"
            "review notes:\n" + "\n".join(f"- {note}" for note in critique) + "\n"
            "reply with strict json only: "
            '{"read_files": [str], "files": [{"path": str, "content": str}], "delete": [str], '
            '"commands": [str], "commit_subject": str}. '
            "keep paths relative, no .. or absolute paths, max 5 files. "
            "never write under .harness/ or *.db. "
            "commands must prove the fix (e.g. test ! -f <removed>)."
        )
        messages = [
            ChatMessage(role="system", content=BUILTIN_CONTEXT + "\nFix only the review findings and return JSON only."),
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
            try:
                validate_plan(self.worktree, plan, self._snapshot_paths, self._snapshot_hashes)
                validate_commands(plan.commands)
                apply_plan(self.worktree, plan)
            except ValueError as exc:
                last_error = str(exc)
                self._rollback()
                continue
            passed, log = self._verify(plan.commands)
            if passed:
                unexpected = unexpected_changes(self.gitbus, self.worktree, plan)
                if unexpected:
                    last_error = f"verification changed undeclared paths: {', '.join(unexpected)}"
                    self._rollback()
                    continue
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
            self._rollback()
        raise WorkerError("fix", f"gave up after {self.max_attempts} attempts: {last_error[:500]}")

    def run_node(self, node: TaskNode, task_id: str, spec: str) -> str:
        # returns the commit sha, raises WorkerError after max_attempts
        last_error = ""
        self._node_id = node.id
        for attempt in range(1, self.max_attempts + 1):
            try:
                plan = self._plan(node, spec, last_error)
            except PlanFormatError as exc:
                # conversational repair: the next prompt carries what exactly was broken
                last_error = f"invalid json: {exc}"
                self._attempt_failed("invalid_json", str(exc), attempt)
                continue
            except WorkerError as exc:
                self._attempt_failed("provider", str(exc), attempt)
                raise
            try:
                validate_plan(self.worktree, plan, self._snapshot_paths, self._snapshot_hashes)
                validate_commands(plan.commands)
                apply_plan(self.worktree, plan)
            except ValueError as exc:
                last_error = str(exc)
                self._attempt_failed("policy", last_error, attempt)
                self._rollback()
                continue
            passed, log = self._verify(plan.commands, attempt)
            if passed:
                unexpected = unexpected_changes(self.gitbus, self.worktree, plan)
                if unexpected:
                    last_error = f"verification changed undeclared paths: {', '.join(unexpected)}"
                    self._attempt_failed("undeclared_changes", last_error, attempt)
                    self._rollback()
                    continue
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
                sha = self.gitbus.commit(self.worktree, message)
                self._emit_diff(sha)
                return sha
            last_error = log
            self._attempt_failed("verify", self._verify_detail, attempt)
            self._rollback()
        raise WorkerError(node.id, f"gave up after {self.max_attempts} attempts: {last_error[:500]}")

    def _verify(self, commands: list[str], attempt: int = 1) -> tuple[bool, str]:
        # run every command in order, first failure stops the chain
        logs: list[str] = []
        for index, cmd in enumerate(commands, start=1):
            command_id = f"{self._node_id}:{attempt}:{index}"
            self._emit("command_started", {"command_id": command_id, "command": redact(cmd)[:300], "cwd": str(self.worktree)})
            result = self.sandbox.exec(cmd)
            logs.append(f"$ {cmd}\nexit={result.exit_code}\n{result.stdout}\n{result.stderr}")
            lines = [{"kind": "out", "text": t} for t in clip_lines(result.stdout)]
            lines += [{"kind": "out" if result.ok else "err", "text": t} for t in clip_lines(result.stderr)]
            self._emit(
                "command_finished",
                {
                    "command_id": command_id,
                    "exit_code": result.exit_code,
                    "duration_ms": result.duration_ms,
                    "lines": lines[-40:],
                },
            )
            if not result.ok:
                tail = clip_lines(result.stderr or result.stdout, max_lines=1)
                self._verify_detail = f"{cmd} exit {result.exit_code}" + (f": {tail[0]}" if tail else "")
                return False, "\n".join(logs)[-3000:]
        return True, "\n".join(logs)[-3000:]

    def run_all(
        self, nodes: list[TaskNode], task_id: str, spec: str, db_path: str | Path
    ) -> list[WorkerOutcome]:
        # sequential over the graph, DONE nodes skipped so reruns resume cleanly
        from harness.gitbus.store import done_nodes, mark_node_done, record_run

        self.memory_db, self.memory_task = db_path, task_id
        self._db_path = db_path
        self._task_id = task_id
        self._tokens_in = self._tokens_out = 0
        run_started = time.monotonic()
        status = "ok"
        done = done_nodes(db_path, task_id)
        try:
            nodes = self._ordered_nodes(nodes)
            outcomes: list[WorkerOutcome] = []
            for node in nodes:
                self._node_id = node.id
                if node.id in done:
                    record_event(db_path, task_id, "node_skipped", {"sha": done[node.id], "title": node.title}, node.id)
                    outcomes.append(WorkerOutcome(node_id=node.id, sha=done[node.id], skipped=True))
                    continue
                started = time.monotonic()
                record_event(db_path, task_id, "node_started", {"attempts": self.max_attempts, "title": node.title}, node.id)
                try:
                    sha = self.run_node(node, task_id, spec)
                    record_run(db_path, task_id, "WORKER", "OK", int((time.monotonic() - started) * 1000))
                    mark_node_done(db_path, task_id, node.id, sha)
                    record_event(
                        db_path, task_id, "node_committed",
                        {"sha": sha, "duration_ms": int((time.monotonic() - started) * 1000)}, node.id,
                    )
                    outcomes.append(WorkerOutcome(node_id=node.id, sha=sha))
                except WorkerError as exc:
                    record_run(
                        db_path, task_id, "WORKER", "FAILED", int((time.monotonic() - started) * 1000), exit_code=1
                    )
                    record_event(db_path, task_id, "node_failed", {"error": str(exc)[:500]}, node.id)
                    raise
            return outcomes
        except Exception:
            status = "error"
            raise
        finally:
            # one closing line per run, even when a node failed: the chat footer needs it
            self._node_id = None
            self._emit(
                "turn_finished",
                {
                    "status": status,
                    "seconds": round(time.monotonic() - run_started, 2),
                    "tokens_in": self._tokens_in,
                    "tokens_out": self._tokens_out,
                    "model": "offline" if self.offline else self.model,
                },
            )

    @staticmethod
    def _ordered_nodes(nodes: list[TaskNode]) -> list[TaskNode]:
        """Validate and topologically order the task graph before execution."""
        by_id = {node.id: node for node in nodes}
        if len(by_id) != len(nodes):
            raise WorkerError("graph", "task graph contains duplicate node ids")
        for node in nodes:
            missing = [dep for dep in node.depends_on if dep not in by_id]
            if missing:
                raise WorkerError(node.id, f"missing dependencies: {', '.join(missing)}")
        ordered: list[TaskNode] = []
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(node_id: str) -> None:
            if node_id in visiting:
                raise WorkerError(node_id, "cycle detected in task graph")
            if node_id in visited:
                return
            visiting.add(node_id)
            for dep in by_id[node_id].depends_on:
                visit(dep)
            visiting.remove(node_id)
            visited.add(node_id)
            ordered.append(by_id[node_id])

        for node in nodes:
            visit(node.id)
        return ordered


def _transient(exc: ProviderError) -> bool:
    # network trouble (status 0), timeouts, rate limits and 5xx are worth another try; auth and bad requests are not
    return exc.status in (0, 408, 429) or exc.status >= 500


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
    read_files: list[str] = []
    raw_reads = data.get("read_files", [])
    for rel in (raw_reads if isinstance(raw_reads, list) else [])[:40]:
        rel = str(rel).strip()
        if rel and not rel.startswith("/") and ".." not in rel.split("/") and not rel.startswith(".git/"):
            read_files.append(rel)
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
    return WorkerPlan(
        files=files,
        commands=commands or ["true"],
        commit_subject=subject[:120],
        delete=delete,
        read_files=read_files,
    )


_FORBIDDEN_COMMANDS = re.compile(
    r"\b(?:rm|mv|cp|chmod|chown|sudo|curl|wget|nc|ssh)\b|"
    r"\bgit\s+(?:add|commit|clean|reset|restore|checkout|switch|rm)\b|"
    r"(?:>|>>|<)|"
    r"\b(?:python(?:\d+(?:\.\d+)?)?|node|ruby|perl)\s+(?:-c|-e)\b"
)


def validate_commands(commands: list[str]) -> None:
    """Verification commands may test the tree but cannot rewrite or publish it."""
    for command in commands:
        if not command or len(command) > 500 or "\n" in command or _FORBIDDEN_COMMANDS.search(command):
            raise ValueError(f"unsafe verification command rejected: {command[:120]}")


def validate_plan(
    worktree: str | Path,
    plan: WorkerPlan,
    readable_snapshot: set[str] | None = None,
    snapshot_hashes: dict[str, str] | None = None,
) -> None:
    """Require a read record for every existing file an agent wants to change."""
    root = Path(worktree).resolve()
    reads = set(plan.read_files)
    patch_bytes = sum(len(content.encode("utf-8")) for content in plan.files.values())
    patch_lines = sum(content.count("\n") + 1 for content in plan.files.values())
    if len(plan.files) + len(plan.delete) > 5 or patch_bytes > 200_000 or patch_lines > 1_200:
        raise ValueError("patch exceeds safety limits (5 paths, 200KB, or 1200 lines)")
    for rel in [*plan.files.keys(), *plan.delete]:
        target = _safe_target(root, rel)
        # deterministic offline fixtures are harness-owned files, never user code
        if rel.startswith(".harness/worker/"):
            continue
        if _is_protected_path(rel) and not (rel in plan.delete and rel.endswith((".db", ".sqlite", ".sqlite3"))):
            raise ValueError(f"protected path cannot be changed: {rel}")
        if target.exists() and rel not in reads:
            raise ValueError(f"refusing to change unread file: {rel}")
    for rel in reads:
        target = _safe_target(root, rel)
        if not target.is_file():
            raise ValueError(f"read record points to missing file: {rel}")
        if readable_snapshot is not None and rel not in readable_snapshot:
            raise ValueError(f"read record was not present in model snapshot: {rel}")
        if snapshot_hashes is not None and rel in snapshot_hashes:
            current = hashlib.sha256(target.read_bytes()).hexdigest()
            if current != snapshot_hashes[rel]:
                raise ValueError(f"file changed after model read: {rel}")


def unexpected_changes(gitbus: GitBus, worktree: str | Path, plan: WorkerPlan) -> list[str]:
    """Return paths changed by verification commands outside the declared patch."""
    allowed = set(plan.files) | set(plan.delete)
    changed: list[str] = []
    for line in gitbus.status_short(worktree).splitlines():
        if len(line) < 4:
            continue
        rel = line[3:].strip().strip('"')
        if rel == ".harness/" or rel.startswith(".harness/worker/"):
            continue
        if rel not in allowed:
            changed.append(rel)
    return changed


def _is_protected_path(rel: str) -> bool:
    """Protect repository control state and common credential files at the tool boundary."""
    normalized = rel.replace("\\", "/")
    name = normalized.rsplit("/", 1)[-1]
    return (
        normalized == ".git" or normalized.startswith(".git/")
        or name == ".env" or name.startswith(".env.")
        or name in {"config.yaml", "config.yml", "credentials.json", "id_rsa", "id_ed25519", "id_ecdsa"}
        or name.endswith((".db", ".sqlite", ".sqlite3", ".pem", ".p12", ".pfx"))
    )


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
