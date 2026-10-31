"""git tool tests in a real temporary repository: hardening, protected files, checkpoints."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from harness.tools.git import register_git
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.store import OutputStore

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def _sh(root: Path, *argv: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}
    return subprocess.run(["git", *argv], cwd=root, capture_output=True, text=True, check=True, env=env).stdout


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    _sh(tmp_path, "init", "-q", "-b", "main")
    # a ci runner has no global git identity, the tool commits as whoever the repository says
    _sh(tmp_path, "config", "user.name", "t")
    _sh(tmp_path, "config", "user.email", "t@x")
    (tmp_path / "a.py").write_text("one\n")
    (tmp_path / ".gitignore").write_text("ignored.txt\n.harness/\n")
    _sh(tmp_path, "add", ".")
    _sh(tmp_path, "commit", "-q", "-m", "first")
    return tmp_path


@pytest.fixture()
def reg(repo: Path) -> Registry:
    r = Registry(ToolContext(root=repo, store=OutputStore()))
    register_git(r)
    return r


def _call(reg: Registry, name: str, **args):
    return reg.call(ToolCall(name, args))


def test_status_diff_and_log(reg: Registry, repo: Path) -> None:
    assert _call(reg, "git_status").result.startswith("## main")
    (repo / "a.py").write_text("one\ntwo\n")
    assert "M a.py" in _call(reg, "git_status").result
    diff = _call(reg, "git_diff", path="a.py").result
    assert diff.startswith("out#1 (") and "+two" in diff and reg.ctx.store.get("out#1").cmd.startswith("git diff")
    assert _call(reg, "git_diff", path="a.py", staged=True).result == "(empty)"
    assert "first" in _call(reg, "git_log", limit=5).result


def test_option_like_refs_and_paths_are_rejected(reg: Registry) -> None:
    assert "bad base" in _call(reg, "git_diff", base="--output=/tmp/x").error
    assert "bad base" in _call(reg, "git_diff", base="a b").error
    assert not _call(reg, "git_diff", path="../x").ok and not _call(reg, "git_log", limit=0).ok


def test_commit_takes_only_named_files_and_skips_protected_ones(reg: Registry, repo: Path) -> None:
    (repo / "src").mkdir()
    (repo / "src" / "m.py").write_text("x = 1\n")
    (repo / "src" / ".env").write_text("KEY=abc12345\n")
    (repo / "other.py").write_text("untouched\n")
    res = _call(reg, "git_commit", message="feat: add m", paths=["src"])
    assert res.ok and res.result.endswith("feat: add m (1 files)")
    assert _sh(repo, "show", "--stat", "--format=", "HEAD").count("m.py") == 1
    assert ".env" not in _sh(repo, "ls-files") and "other.py" not in _sh(repo, "ls-files")
    assert "?? other.py" in _sh(repo, "status", "--short")


@pytest.mark.parametrize("args", [
    {"message": "x", "paths": []}, {"message": "x", "paths": ["."]}, {"message": " ", "paths": ["a.py"]},
    {"message": "x", "paths": [".env"]}, {"message": "x", "paths": ["../a"]}, {"message": "x", "paths": ["a.py"]},
])
def test_commit_rejects_bad_input_and_clean_paths(reg: Registry, repo: Path, args: dict) -> None:
    (repo / ".env").write_text("KEY=abc12345\n")
    before = _sh(repo, "rev-parse", "HEAD")
    assert not _call(reg, "git_commit", **args).ok
    assert _sh(repo, "rev-parse", "HEAD") == before


@pytest.mark.skipif(os.name == "nt", reason="the hook is a posix shell script")
def test_repo_hooks_do_not_run_on_commit(reg: Registry, repo: Path) -> None:
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text(f"#!/bin/sh\ntouch {repo}/hook-ran\nexit 1\n")
    hook.chmod(0o755)
    (repo / "b.py").write_text("b\n")
    assert _call(reg, "git_commit", message="b", paths=["b.py"]).ok
    assert not (repo / "hook-ran").exists()


def test_failed_commit_leaves_nothing_staged(reg: Registry, repo: Path) -> None:
    # a signing program that always fails makes the commit step fail after the add step succeeded
    _sh(repo, "config", "commit.gpgsign", "true")
    _sh(repo, "config", "gpg.program", "false")
    (repo / "c.py").write_text("c\n")
    res = _call(reg, "git_commit", message="c", paths=["c.py"])
    assert not res.ok and "commit failed" in res.error
    assert _sh(repo, "diff", "--cached", "--name-only") == ""


def test_checkpoint_captures_untracked_files_and_restore_undoes_everything(reg: Registry, repo: Path) -> None:
    (repo / "a.py").write_text("changed\n")
    (repo / "new.py").write_text("brand new\n")
    (repo / "ignored.txt").write_text("keep me\n")
    (repo / ".env").write_text("KEY=abc12345\n")
    res = _call(reg, "checkpoint", label="before refactor")
    assert res.ok and res.result.startswith("saved cp1 (")
    tree = _sh(repo, "ls-tree", "-r", "--name-only", "refs/isocode/checkpoints/cp1")
    assert "new.py" in tree and "ignored.txt" not in tree and ".env" not in tree
    # the real index and worktree stay as they were
    assert _sh(repo, "diff", "--cached", "--name-only") == "" and (repo / "new.py").exists()
    (repo / "a.py").write_text("ruined\n")
    (repo / "new.py").unlink()
    (repo / "late.py").write_text("made after the checkpoint\n")
    (repo / ".env").write_text("KEY=changed-after\n")
    out = _call(reg, "restore", id="cp1")
    assert out.ok and "saved as cp2" in out.result
    assert (repo / "a.py").read_text() == "changed\n" and (repo / "new.py").read_text() == "brand new\n"
    assert not (repo / "late.py").exists()
    # ignored and protected files are never touched by a restore
    assert (repo / "ignored.txt").read_text() == "keep me\n" and (repo / ".env").read_text() == "KEY=changed-after\n"
    # the restore saved the state it replaced, so it can be undone too
    assert _call(reg, "restore", id="cp2").ok and (repo / "late.py").exists() and (repo / "a.py").read_text() == "ruined\n"


def test_restore_rejects_bad_and_unknown_ids(reg: Registry) -> None:
    assert "bad checkpoint id" in _call(reg, "restore", id="../x").error
    assert "known: none" in _call(reg, "restore", id="cp9").error
    _call(reg, "checkpoint")
    assert "known: cp1" in _call(reg, "restore", id="cp9").error


def test_checkpoint_works_in_a_repo_without_commits(tmp_path: Path) -> None:
    _sh(tmp_path, "init", "-q", "-b", "main")
    (tmp_path / "f.txt").write_text("hi\n")
    r = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_git(r)
    assert r.call(ToolCall("checkpoint")).result.startswith("saved cp1 (1 files)")
    (tmp_path / "f.txt").write_text("changed\n")
    assert r.call(ToolCall("restore", {"id": "cp1"})).ok and (tmp_path / "f.txt").read_text() == "hi\n"


def test_file_names_with_glob_characters_are_literal(reg: Registry, repo: Path) -> None:
    (repo / "star[1].py").write_text("s\n")
    (repo / "star1.py").write_text("t\n")
    assert _call(reg, "git_commit", message="s", paths=["star[1].py"]).ok
    assert "star[1].py" in _sh(repo, "ls-files") and "star1.py" not in _sh(repo, "ls-files")


def test_not_a_repository_is_a_clear_error(tmp_path: Path) -> None:
    r = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_git(r)
    res = r.call(ToolCall("git_status"))
    assert not res.ok and "not a git repository" in res.error
