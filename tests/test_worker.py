"""worker tests, offline loop over a real tmp git repo."""

from __future__ import annotations

import subprocess
from pathlib import Path

from harness.clarifier.types import TaskNode
from harness.db import init_db
from harness.gitbus.manager import GitBus
from harness.sandbox.runner import LocalSandbox
from harness.sandbox.worker import WorkerError, WorkerLoop, parse_plan_json, write_files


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


def test_plan_parses_llm_json():
    # llm plan with one safe file parses, commands preserved
    node = TaskNode(id="t1", title="demo")
    raw = '{"files": [{"path": "a.txt", "content": "hi"}], "commands": ["true"], "commit_subject": "feat(t1): hi"}'
    plan = parse_plan_json(raw, node)
    assert plan.files["a.txt"] == "hi"
    assert plan.commit_subject.startswith("feat")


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
