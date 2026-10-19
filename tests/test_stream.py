"""ui event stream tests: worker rows become the NDJSON events of docs/UI_EVENTS.md."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from harness.clarifier.repository import create_task
from harness.cli import main
from harness.db import init_db
from harness.gitbus.manager import GitBus
from harness.gitbus.store import record_event
from harness.mcp.hub import Hub
from harness.mcp.types import ToolResult
from harness.providers.base import ChatResponse, ProviderError
from harness.sandbox.runner import LocalSandbox
from harness.sandbox.types import ExecResult
from harness.sandbox.worker import WorkerError, WorkerLoop
from harness.clarifier.types import TaskNode
from harness import stream
from harness.stream import Translator, parse_unified_diff, redact

PLAN_OK = json.dumps(
    {"files": [{"path": "new.txt", "content": "hello\n"}], "commands": ["true"], "commit_subject": "feat: add new"}
)


def _git(path: Path, *argv: str) -> None:
    subprocess.run(["git", *argv], cwd=path, check=True, capture_output=True)


def _repo(path: Path) -> None:
    path.mkdir()
    _git(path, "init", "-b", "main")
    _git(path, "config", "user.email", "t@t.t")
    _git(path, "config", "user.name", "t")
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-m", "init")


def _worker_env(tmp_path: Path):
    # real repo + worktree + db task, the same ground the offline worker test stands on
    repo = tmp_path / "repo"
    _repo(repo)
    bus = GitBus(repo)
    bus.create_branch("task/abc-demo", "main")
    tree = tmp_path / "tree"
    bus.worktree_add(tree, "task/abc-demo")
    _git(tree, "config", "user.email", "t@t.t")
    _git(tree, "config", "user.name", "t")
    db = tmp_path / "h.db"
    init_db(db)
    task_id, _ = create_task(db, "stream demo")
    return bus, tree, db, task_id


class _Gateway:
    # scripted model: one reply (or exception) per call
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def chat(self, provider, request):
        self.calls += 1
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return ChatResponse(text=reply, model="m", prompt_tokens=100, completion_tokens=20)


def _run_loop(tmp_path: Path, replies, max_attempts: int = 3, **loop_kwargs):
    bus, tree, db, task_id = _worker_env(tmp_path)
    loop = WorkerLoop(
        sandbox=LocalSandbox(tree), gitbus=bus, worktree=tree, gateway=_Gateway(replies),
        provider_name="p", model="m", max_attempts=max_attempts,
        **loop_kwargs,
    )
    error = None
    try:
        loop.run_all([TaskNode(id="t1", title="first")], task_id, "spec", db)
    except WorkerError as exc:
        error = exc
    return stream.snapshot(db, task_id), error


def _types(events):
    return [e["type"] for e in events]


def _failures(events):
    return [(e["kind"], e["attempt"], e["max"]) for e in events if e["type"] == "attempt_failed"]


def test_redact_hides_secrets():
    assert "hunter22" not in redact("password = hunter22")
    assert "ghp_" in redact("ghp_" + "a" * 30) and "a" * 30 not in redact("ghp_" + "a" * 30)
    assert redact("plain line") == "plain line"


def test_parse_unified_diff_counts_and_caps():
    text = (
        "diff --git a/src/a.py b/src/a.py\n--- a/src/a.py\n+++ b/src/a.py\n@@ -1,2 +1,2 @@\n"
        " keep\n-old\n+new\n+more\n"
        "diff --git a/b.txt b/b.txt\nnew file mode 100644\n--- /dev/null\n+++ b/b.txt\n@@ -0,0 +1 @@\n+x\n"
    )
    files = parse_unified_diff(text)
    assert [f["path"] for f in files] == ["src/a.py", "b.txt"]
    assert (files[0]["add"], files[0]["del"]) == (2, 1)
    assert [line["kind"] for line in files[0]["lines"]] == ["ctx", "del", "add", "add"]
    assert len(parse_unified_diff(text, max_files=1)) == 1


def test_offline_worker_run_streams_blocks(tmp_path: Path, capsys):
    # the acceptance path: a real offline `worker run`, then `stream --json` yields the chat blocks
    repo = tmp_path / "r"
    _repo(repo)
    assert main(["init", "--root", str(repo)]) == 0
    assert main(["clarify", "--root", str(repo), "--title", "demo", "--offline", "--answers", "a;b", "--json"]) == 0
    task_id = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["task_id"]
    assert main(["gitbus", "checkout", "--root", str(repo), "--task", task_id, "--json"]) == 0
    tree = Path(json.loads(capsys.readouterr().out.strip().splitlines()[-1])["worktree"])
    _git(tree, "config", "user.email", "t@t.t")
    _git(tree, "config", "user.name", "t")
    assert main(["worker", "run", "--root", str(repo), "--task", task_id, "--offline", "--backend", "local", "--json"]) == 0
    capsys.readouterr()

    assert main(["stream", "--root", str(repo), "--task", task_id, "--json"]) == 0
    out = capsys.readouterr().out
    events = [json.loads(line) for line in out.splitlines()]
    assert all(e["v"] == stream.STREAM_VERSION for e in events)
    assert [e["seq"] for e in events] == list(range(1, len(events) + 1))
    types = _types(events)
    assert types[0] == "task_created" and types[-1] == "turn_finished"
    # a replay opens with the phase its rows imply, not with the task's final status
    assert events[1]["type"] == "task_phase" and events[1]["phase"] == "sandbox"
    assert types.count("delegation_started") == 3
    assert {"command_started", "command_finished", "diff_ready"} <= set(types)
    created = events[0]
    assert created["task_id"] == task_id and created["branch"].startswith("task/")
    assert events[-1]["status"] == "ok"
    diff = next(e for e in events if e["type"] == "diff_ready")
    assert diff["files"] and diff["files"][0]["add"] >= 1
    states = [e["state"] for e in events if e["type"] == "delegation_state" and e["delegation"] == "worker:t1"]
    assert states[0] == "thinking" and "running" in states and states[-1] == "done"

    # review adds checks, a merge decision and its own turn
    assert main(["review", "run", "--root", str(repo), "--task", task_id, "--offline", "--json"]) == 0
    capsys.readouterr()
    assert main(["stream", "--root", str(repo), "--task", task_id, "--json"]) == 0
    full = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    checks = {e["id"]: e["state"] for e in full if e["type"] == "review_check"}
    assert set(checks) == {"secrets", "tests", "graph", "scope"}
    assert any(e["type"] == "tool_call_finished" and e["server"] == "graphify" for e in full)
    reviewer_states = [e["state"] for e in full if e["type"] == "delegation_state" and e["delegation"] == "reviewer"]
    assert reviewer_states[0] == "reviewing" and reviewer_states[-1] == "done"
    if all(state == "ok" for state in checks.values()):
        assert any(e["type"] == "decision_requested" and e["kind"] == "merge" for e in full)


def test_stream_unknown_task_is_one_failure_line(tmp_path: Path, capsys):
    repo = tmp_path / "r"
    _repo(repo)
    assert main(["init", "--root", str(repo)]) == 0
    capsys.readouterr()
    code = main(["stream", "--root", str(repo), "--task", "nope", "--json"])
    lines = capsys.readouterr().out.strip().splitlines()
    assert code == 2 and len(lines) == 1
    assert json.loads(lines[0])["ok"] is False


def test_attempt_failed_invalid_json_then_recovers(tmp_path: Path):
    events, error = _run_loop(tmp_path, ["this is not json", PLAN_OK])
    assert error is None
    assert _failures(events) == [("invalid_json", 1, 3)]
    # tokens of both model calls reach the counter and the closing line
    assert [e["input"] for e in events if e["type"] == "usage"] == [100, 100]
    assert events[-1]["type"] == "turn_finished" and events[-1]["tokens_in"] == 200
    assert "diff_ready" in _types(events)


def test_attempt_failed_policy(tmp_path: Path):
    bad = json.dumps({"files": [{"path": "a.txt", "content": "x"}], "commands": ["curl http://x"], "commit_subject": "s"})
    events, error = _run_loop(tmp_path, [bad, PLAN_OK])
    assert error is None
    failure = next(e for e in events if e["type"] == "attempt_failed")
    assert failure["kind"] == "policy" and "unsafe" in failure["detail"]


def test_attempt_failed_verify_exhausts_to_error(tmp_path: Path):
    # a failed attempt leaves its files behind, so each retry has to use a fresh path
    bad = lambda name: json.dumps({"files": [{"path": name, "content": "x"}], "commands": ["false"], "commit_subject": "s"})
    events, error = _run_loop(tmp_path, [bad("a.txt"), bad("b.txt")], max_attempts=2)
    assert isinstance(error, WorkerError)
    assert _failures(events) == [("verify", 1, 2), ("verify", 2, 2)]
    assert [e["exit_code"] for e in events if e["type"] == "command_finished"] == [1, 1]
    node_state = [e["state"] for e in events if e["type"] == "delegation_state" and e["delegation"] == "worker:t1"]
    assert node_state[-1] == "error"
    assert events[-1]["type"] == "turn_finished" and events[-1]["status"] == "error"


def test_attempt_failed_undeclared_changes(tmp_path: Path):
    sneaky = lambda name: json.dumps({"files": [{"path": name, "content": "x"}], "commands": [f"touch stray-{name}"], "commit_subject": "s"})
    events, error = _run_loop(tmp_path, [sneaky("a.txt"), sneaky("b.txt")], max_attempts=2)
    assert isinstance(error, WorkerError)
    failure = next(e for e in events if e["type"] == "attempt_failed")
    assert failure["kind"] == "undeclared_changes" and "stray-a.txt" in failure["detail"]


def test_attempt_failed_provider(tmp_path: Path):
    # transient error: 1 try + 2 retries with backoff, then one attempt_failed and the node aborts
    pauses: list[float] = []
    down = [ProviderError("p", "timeout", 504)] * 3
    events, error = _run_loop(tmp_path, down, _sleep=pauses.append)
    assert isinstance(error, WorkerError)
    assert _failures(events) == [("provider", 1, 3)]
    assert pauses == [2.0, 4.0, 8.0]
    assert events[-1]["status"] == "error"


def test_provider_retry_recovers(tmp_path: Path):
    pauses: list[float] = []
    events, error = _run_loop(tmp_path, [ProviderError("p", "429", 429), PLAN_OK], _sleep=pauses.append)
    assert error is None
    assert pauses == [2.0] and _failures(events) == []
    assert "diff_ready" in _types(events)


def test_provider_auth_error_is_not_retried(tmp_path: Path):
    pauses: list[float] = []
    events, error = _run_loop(tmp_path, [ProviderError("p", "http 401", 401)], _sleep=pauses.append)
    assert isinstance(error, WorkerError)
    assert pauses == [] and _failures(events) == [("provider", 1, 3)]


def test_hub_observer_reports_calls_and_breaker():
    class Flaky:
        name = "ida"

        def ping(self):
            return True

        def call(self, tool, args):
            raise RuntimeError("socket closed")

    seen: list[tuple[str, dict]] = []
    hub = Hub()
    hub.register(Flaky(), fallback=lambda t, a: ToolResult(tool=t, result={"note": "builtin"}), max_failures=2)
    hub.observer = lambda etype, payload: seen.append((etype, payload))
    hub.call("ida", "decompile", {"addr": "0x10"})
    hub.call("ida", "decompile", {"addr": "0x10"})
    kinds = [t for t, _ in seen]
    assert kinds == ["tool_call_started", "tool_call_finished", "tool_call_started", "tool_call_finished", "breaker_opened"]
    finished = seen[1][1]
    assert finished["fallback"] is True and finished["server"] == "ida" and finished["result"]
    assert seen[-1][1]["fallback"] is True


def test_translator_tool_call_state_returns_to_resting(tmp_path: Path):
    translator = Translator({"id": "t", "title": "T", "branch_name": "task/t", "status": "REVIEW_PENDING"})
    rows = [
        {"event_type": "review_started", "payload": {"target": "main"}, "node_id": None},
        {"event_type": "tool_call_started", "payload": {"call_id": "c1", "server": "graphify", "tool": "analyze", "args": "{}"}, "node_id": None},
        {"event_type": "tool_call_finished", "payload": {"call_id": "c1", "ok": True}, "node_id": None},
        {"event_type": "review_completed", "payload": {"verdict": "CHANGES_REQUESTED", "critique": ["x"]}, "node_id": None},
    ]
    events = translator.start()
    for row in rows:
        events += translator.feed(row)
    states = [e["state"] for e in events if e["type"] == "delegation_state"]
    assert states == ["reviewing", "calling", "reviewing", "done"]
    back = events[-1]
    assert back["type"] == "task_phase" and back["phase"] == "sandbox" and back["critique"] == ["x"]
    assert events[1]["phase"] == "review"


def test_follow_tails_until_turn_finished(tmp_path: Path):
    _, _, db, task_id = _worker_env(tmp_path)
    record_event(db, task_id, "node_started", {"title": "old"}, "t0")
    got: list[dict] = []
    ticks = {"n": 0}

    def fake_sleep(_):
        ticks["n"] += 1
        if ticks["n"] == 2:
            record_event(db, task_id, "turn_finished", {"status": "ok", "seconds": 1, "tokens_in": 0, "tokens_out": 0, "model": "offline"})

    why = stream.follow(db, task_id, got.append, only_new=True, poll_s=0, sleep=fake_sleep, timeout_s=5)
    assert why == "finished"
    # --new skipped the history row, the live turn_finished closed the stream
    assert "delegation_started" not in _types(got) and _types(got)[-1] == "turn_finished"


def test_follow_times_out_without_events(tmp_path: Path):
    _, _, db, task_id = _worker_env(tmp_path)
    assert stream.follow(db, task_id, lambda e: None, poll_s=0, sleep=lambda _: None, timeout_s=0.05) == "timeout"
