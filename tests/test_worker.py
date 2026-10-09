"""worker tests, offline loop over a real tmp git repo."""

from __future__ import annotations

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
