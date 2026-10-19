"""worker tests, offline loop over a real tmp git repo."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from harness.clarifier.types import TaskNode
from harness.db import init_db
from harness.gitbus.manager import GitBus
from harness.sandbox.runner import LocalSandbox
from harness.sandbox.worker import WorkerError, WorkerLoop, WorkerPlan, parse_plan_json, validate_commands, validate_plan, write_files


def _init_repo(path: Path) -> None:
    # same minimal repo helper as gitbus tests, kept local to stay independent
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, check=True)
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)


def test_offline_run_commits_per_node(tmp_path: Path):
    # two nodes become two atomic commits on the task branch
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    bus.create_branch("task/abc-demo", "main")
    tree = tmp_path / "tree"
    bus.worktree_add(tree, "task/abc-demo")
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=tree, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tree, check=True)

    db = tmp_path / "h.db"
    init_db(db)
    from harness.clarifier.repository import create_task as _mk_task

    real_task_id, _ = _mk_task(db, "worker demo")
    loop = WorkerLoop(sandbox=LocalSandbox(tree), gitbus=bus, worktree=tree, offline=True)
    nodes = [TaskNode(id="t1", title="first"), TaskNode(id="t2", title="second")]
    outcomes = loop.run_all(nodes, real_task_id, "spec", db)
    assert len(outcomes) == 2
    assert all(not o.skipped and len(o.sha) == 40 for o in outcomes)
    assert (tree / ".harness" / "worker" / "t2.md").is_file()
    subjects = bus.log_subjects(repo, "main", "task/abc-demo")
    assert any("t1" in s for s in subjects)

    # rerun resumes: both nodes DONE, no new commits, both skipped
    before = bus.log_subjects(repo, "main", "task/abc-demo")
    rerun = loop.run_all(nodes, real_task_id, "spec", db)
    assert all(o.skipped for o in rerun)
    assert [o.sha for o in rerun] == [o.sha for o in outcomes]
    assert bus.log_subjects(repo, "main", "task/abc-demo") == before


def test_file_tree_lists_worktree(tmp_path: Path):
    # retry context shows real layout, skips vcs and cache dirs
    from harness.sandbox.worker import WorkerLoop as _Loop

    (tmp_path / "a.py").write_text("x\n", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text("ref\n", encoding="utf-8")
    loop = _Loop(sandbox=None, gitbus=None, worktree=tmp_path, offline=True)  # type: ignore[arg-type]
    tree = loop._file_tree()
    assert "a.py" in tree
    assert ".git" not in tree


def test_unsafe_paths_rejected(tmp_path: Path):
    # ../ escapes and absolute paths must never hit disk
    import pytest

    with pytest.raises(ValueError):
        write_files(tmp_path, {"../evil.txt": "x"})
    with pytest.raises(ValueError):
        write_files(tmp_path, {"/tmp/evil.txt": "x"})


def test_existing_file_requires_read_record(tmp_path: Path):
    (tmp_path / "known.txt").write_text("before", encoding="utf-8")
    plan = WorkerPlan(files={"known.txt": "after"}, commands=["true"], commit_subject="x")
    import pytest

    with pytest.raises(ValueError, match="unread file"):
        validate_plan(tmp_path, plan)
    plan.read_files = ["known.txt"]
    validate_plan(tmp_path, plan)


def test_existing_file_freshness_hash_is_checked(tmp_path: Path):
    (tmp_path / "known.txt").write_text("before", encoding="utf-8")
    plan = WorkerPlan(files={"known.txt": "after"}, commands=["true"], commit_subject="x", read_files=["known.txt"])
    import hashlib

    digest = hashlib.sha256(b"before").hexdigest()
    (tmp_path / "known.txt").write_text("changed", encoding="utf-8")
    import pytest

    with pytest.raises(ValueError, match="changed after model read"):
        validate_plan(tmp_path, plan, {"known.txt"}, {"known.txt": digest})


def test_verification_commands_cannot_mutate_tree():
    import pytest

    with pytest.raises(ValueError):
        validate_commands(["rm -rf ."])
    with pytest.raises(ValueError):
        validate_commands(["python -c 'open(\"pwned\", \"w\").write(\"x\")'"])


def test_protected_paths_and_patch_size_are_blocked(tmp_path: Path):
    import pytest

    with pytest.raises(ValueError, match="protected path"):
        validate_plan(tmp_path, WorkerPlan(files={".git/config": "x"}, commands=["true"], commit_subject="x"))
    with pytest.raises(ValueError, match="safety limits"):
        validate_plan(
            tmp_path,
            WorkerPlan(files={"large.txt": "x" * 200_001}, commands=["true"], commit_subject="x"),
        )


def test_plan_parses_llm_json():
    # llm plan with one safe file parses, commands preserved
    node = TaskNode(id="t1", title="demo")
    raw = '{"files": [{"path": "a.txt", "content": "hi"}], "commands": ["true"], "commit_subject": "feat(t1): hi"}'
    plan = parse_plan_json(raw, node)
    assert plan.files["a.txt"] == "hi"
    assert plan.commit_subject.startswith("feat")


def test_plan_delete_guards(tmp_path: Path):
    # delete list parses, escapes and git internals rejected
    from harness.sandbox.worker import apply_plan, parse_plan_json as _parse

    node = TaskNode(id="t1", title="demo")
    raw = '{"read_files": ["gone.txt"], "files": {}, "delete": ["gone.txt", "../evil", "/abs", ".git/config"], "commands": ["true"], "commit_subject": "x"}'
    plan = _parse(raw, node)
    assert plan.delete == ["gone.txt"]
    (tmp_path / "gone.txt").write_text("x", encoding="utf-8")
    (tmp_path / "keep.txt").write_text("y", encoding="utf-8")
    apply_plan(tmp_path, plan)
    assert not (tmp_path / "gone.txt").exists()
    assert (tmp_path / "keep.txt").is_file()


def test_fix_review_deletes_and_commits(tmp_path: Path):    # stub gateway returns a delete plan, fixup commit removes the junk file
    import json as _json

    from harness.sandbox.worker import WorkerLoop as _Loop

    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    tree = repo
    (tree / "junk.db").write_text("blob", encoding="utf-8")

    plan_json = _json.dumps(
        {"read_files": ["junk.db"], "files": {}, "delete": ["junk.db"], "commands": ["test ! -f junk.db"], "commit_subject": "fix: drop junk db"}
    )

    class _stub_resp:
        text = plan_json

    class _stub_gateway:
        def chat(self, provider, request, timeout_s=60.0):
            return _stub_resp()

    loop = _Loop(
        sandbox=LocalSandbox(tree), gitbus=bus, worktree=tree,
        gateway=_stub_gateway(), provider_name="p", model="m",
    )
    sha = loop.fix_review("abc", "spec", ["generated state in diff (junk.db)"], "diff --git junk.db")
    assert len(sha) == 40
    assert not (tree / "junk.db").exists()


def test_worker_gives_up(tmp_path: Path):
    # failing verify commands exhaust attempts and raise with the node id
    import pytest

    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    tree = repo  # run in place, no worktree needed for a pure failure test
    loop = WorkerLoop(sandbox=LocalSandbox(tree), gitbus=bus, worktree=tree, offline=True, max_attempts=1)

    class _bad_loop(WorkerLoop):
        def _offline_plan(self, node):  # type: ignore[override]
            from harness.sandbox.worker import WorkerPlan

            return WorkerPlan(files={".harness/worker/x.md": "x"}, commands=["exit 1"], commit_subject="x")

    bad = _bad_loop(sandbox=LocalSandbox(tree), gitbus=bus, worktree=tree, offline=True, max_attempts=1)
    with pytest.raises(WorkerError):
        bad.run_node(TaskNode(id="t9", title="boom"), "abc", "spec")
    _ = loop


def test_fix_review_repairs_non_json(tmp_path: Path):
    # prose first reply triggers conversational repair, second valid plan wins
    import json as _json

    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    tree = repo
    (tree / "junk.db").write_text("blob", encoding="utf-8")

    plan_json = _json.dumps(
        {"read_files": ["junk.db"], "files": {}, "delete": ["junk.db"], "commands": ["test ! -f junk.db"], "commit_subject": "fix: drop junk"}
    )
    calls = {"n": 0}

    class _flaky_gateway:
        def chat(self, provider, request, timeout_s=60.0):
            calls["n"] += 1

            class _resp:
                text = "sure, here you go, let me think about it..." if calls["n"] == 1 else plan_json

            return _resp()

    loop = WorkerLoop(
        sandbox=LocalSandbox(tree), gitbus=bus, worktree=tree,
        gateway=_flaky_gateway(), provider_name="p", model="m",
    )
    sha = loop.fix_review("abc", "spec", ["generated state (junk.db)"], "diff")
    assert len(sha) == 40
    assert calls["n"] == 2
    assert not (tree / "junk.db").exists()


def test_task_graph_rejects_cycles(tmp_path: Path):
    # orchestration must fail before any node is marked DONE
    import pytest

    db = tmp_path / "h.db"
    init_db(db)
    from harness.clarifier.repository import create_task

    task_id, _ = create_task(db, "cycle")
    loop = WorkerLoop(sandbox=LocalSandbox(tmp_path), gitbus=GitBus(tmp_path), worktree=tmp_path, offline=True)
    with pytest.raises(WorkerError, match="cycle detected"):
        loop.run_all(
            [TaskNode(id="a", title="a", depends_on=["b"]), TaskNode(id="b", title="b", depends_on=["a"])],
            task_id,
            "spec",
            db,
        )


def _worktree_under_harness(tmp_path: Path):
    # real layout: <root>/.harness/worktrees/<id>, so ".harness" sits in the absolute path of every file
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    bus.create_branch("task/abc-demo", "main")
    tree = bus.worktree_add(repo / ".harness" / "worktrees" / "abc", "task/abc-demo")
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=tree, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tree, check=True)
    return bus, tree


def test_file_tree_and_snapshot_work_inside_harness_worktree(tmp_path: Path):
    bus, tree = _worktree_under_harness(tmp_path)
    (tree / "src").mkdir()
    (tree / "src" / "app.py").write_text("print(1)\n", encoding="utf-8")
    (tree / ".harness").mkdir()
    (tree / ".harness" / "state.txt").write_text("secret\n", encoding="utf-8")
    loop = WorkerLoop(sandbox=None, gitbus=bus, worktree=tree, offline=True)  # type: ignore[arg-type]
    listing = loop._file_tree()
    assert "README.md" in listing and "src/app.py" in listing
    assert "state.txt" not in listing
    snapshot = loop._workspace_snapshot()
    assert "--- README.md ---" in snapshot and "print(1)" in snapshot
    assert "secret" not in snapshot
    assert {"README.md", "src/app.py"} <= loop._snapshot_paths


class _ScriptedGateway:
    def __init__(self, plans):
        self.plans = [json.dumps(p) for p in plans]

    def chat(self, provider, request):
        from harness.providers.base import ChatResponse

        return ChatResponse(text=self.plans.pop(0), model="m", prompt_tokens=1, completion_tokens=1)


def _plan(path, commands, content="x\n", read=()):
    return {"read_files": list(read), "files": [{"path": path, "content": content}], "commands": commands, "commit_subject": "s"}


def test_failed_attempt_is_rolled_back_before_retry(tmp_path: Path):
    # attempt 1 writes a.txt then fails verification; without rollback attempt 2 would hit
    # "refusing to change unread file: a.txt", with rollback it starts from a clean HEAD
    bus, tree = _worktree_under_harness(tmp_path)
    (tree / ".harness").mkdir(exist_ok=True)
    (tree / ".harness" / "keep.txt").write_text("state\n", encoding="utf-8")
    gateway = _ScriptedGateway([_plan("a.txt", ["false"]), _plan("a.txt", ["test -f a.txt"], "fixed\n")])
    loop = WorkerLoop(sandbox=LocalSandbox(tree), gitbus=bus, worktree=tree, gateway=gateway, provider_name="p", max_attempts=2)
    sha = loop.run_node(TaskNode(id="t1", title="x"), "abc", "spec")
    assert len(sha) == 40
    assert (tree / "a.txt").read_text(encoding="utf-8") == "fixed\n"
    assert (tree / ".harness" / "keep.txt").read_text(encoding="utf-8") == "state\n"


def test_stray_files_from_failed_attempt_are_removed(tmp_path: Path):
    # attempt 1 leaves stray.txt behind via its verify command and edits a tracked file;
    # attempt 2 must not be blamed with unexpected_changes for either
    bus, tree = _worktree_under_harness(tmp_path)
    gateway = _ScriptedGateway(
        [
            _plan("README.md", ["touch stray.txt && false"], "changed\n", read=["README.md"]),
            _plan("b.txt", ["true"]),
        ]
    )
    loop = WorkerLoop(sandbox=LocalSandbox(tree), gitbus=bus, worktree=tree, gateway=gateway, provider_name="p", max_attempts=2)
    loop.run_node(TaskNode(id="t1", title="x"), "abc", "spec")
    assert not (tree / "stray.txt").exists()
    assert (tree / "README.md").read_text(encoding="utf-8") == "hi\n"
    assert bus.status_short(tree) == ""


def test_fix_review_rolls_back_failed_attempt(tmp_path: Path):
    # attempt 1 writes a.txt and fails verification; attempt 2 writes the same path, which is only
    # legal because the failed attempt was rolled back (otherwise: "refusing to change unread file")
    import json as _json

    from harness.providers.base import ChatResponse

    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    bus.create_branch("task/fix-demo", "main")
    tree = tmp_path / "tree"
    bus.worktree_add(tree, "task/fix-demo")
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=tree, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tree, check=True)

    def plan(command: str) -> str:
        return _json.dumps({"files": [{"path": "a.txt", "content": "x\n"}], "commands": [command], "commit_subject": "fix: a"})

    class Scripted:
        def __init__(self, replies):
            self.replies = list(replies)

        def chat(self, provider, request):
            return ChatResponse(text=self.replies.pop(0), model="m")

    loop = WorkerLoop(
        sandbox=LocalSandbox(tree), gitbus=bus, worktree=tree,
        gateway=Scripted([plan("false"), plan("test -f a.txt")]), provider_name="p", model="m", max_attempts=2,
    )
    sha = loop.fix_review("tid", "spec", ["add a.txt"], "diff")
    assert len(sha) == 40
    assert (tree / "a.txt").is_file()
