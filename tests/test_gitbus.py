"""gitbus tests, real git in tmp dirs, no mocks."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from harness.gitbus.commits import build_commit_message, parse_trailers
from harness.gitbus.manager import GitBus, GitError


def _init_repo(path: Path) -> None:
    # minimal repo with one commit so branches have a base
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, check=True)
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)


def test_branch_and_worktree_cycle(tmp_path: Path):
    # full checkout/remove cycle inside a throwaway repo
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    assert bus.is_repo()

    bus.create_branch("task/abc-demo", "main")
    assert bus.branch_exists("task/abc-demo")

    tree = tmp_path / "tree"
    bus.worktree_add(tree, "task/abc-demo")
    assert (tree / "README.md").is_file()

    (tree / "note.txt").write_text("worker was here\n", encoding="utf-8")
    bus.add_all(tree)
    sha = bus.commit(tree, build_commit_message("feat(x): test", agent="worker", task_id="abc"))
    assert len(sha) == 40

    stat = bus.diff_stat(repo, "main", "task/abc-demo")
    assert stat != ""

    bus.worktree_remove(tree, force=True)
    assert not tree.exists()


def test_commit_trailers_roundtrip():
    # trailers written by builder must parse back
    message = build_commit_message("feat(t1): do it", agent="worker", task_id="t1", extra={"Tests-Passed": "2/2"})
    trailers = parse_trailers(message)
    assert trailers["Harness-Agent"] == "worker"
    assert trailers["Harness-Task"] == "t1"
    assert trailers["Tests-Passed"] == "2/2"


def test_commit_empty_tree_fails(tmp_path: Path):
    # committing with nothing staged must raise, caller decides what to do
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    with pytest.raises(GitError):
        bus.commit(repo, "chore: nothing staged")


def test_is_dirty_ignores_untracked(tmp_path: Path):
    # scratch files never block a merge, tracked edits do
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    (repo / "scratch.txt").write_text("tmp\n", encoding="utf-8")
    assert not bus.is_dirty(repo)
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    assert bus.is_dirty(repo)


def test_clear_identical_untracked(tmp_path: Path):
    # same content on both sides is dropped, differing content survives
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    bus.create_branch("task/x-y", "main")
    tree = tmp_path / "tree"
    bus.worktree_add(tree, "task/x-y")
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=tree, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tree, check=True)
    (tree / "shared.txt").write_text("same\n", encoding="utf-8")
    bus.add_all(tree)
    bus.commit(tree, "feat: shared file")
    (repo / "shared.txt").write_text("same\n", encoding="utf-8")
    (repo / "other.txt").write_text("mine\n", encoding="utf-8")
    removed = bus.clear_identical_untracked(repo, "task/x-y")
    assert removed == ["shared.txt"]
    assert not (repo / "shared.txt").exists()
    assert (repo / "other.txt").is_file()


def test_status_short_keeps_leading_space_of_first_line(tmp_path: Path):
    # " M README.md" must keep its two status columns, callers slice line[3:] for the path
    _init_repo(tmp_path)
    (tmp_path / "README.md").write_text("changed\n", encoding="utf-8")
    out = GitBus(tmp_path).status_short(tmp_path)
    assert out == " M README.md"
    assert out.splitlines()[0][3:] == "README.md"
