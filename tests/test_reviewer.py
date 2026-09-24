"""reviewer tests, secrets, cycles and clean diffs."""

from __future__ import annotations

import subprocess
from pathlib import Path

from harness.db import init_db
from harness.gitbus.manager import GitBus
from harness.mcp.hub import Hub
from harness.reviewer.checks import scan_secrets
from harness.reviewer.engine import ReviewerEngine


def _init_repo(path: Path) -> None:
    # one-commit repo helper, same shape as the other suites
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, check=True)
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)


def _branch_with_file(repo: Path, branch: str, name: str, content: str) -> Path:
    # worktree on a new branch with one committed file, returns the tree
    bus = GitBus(repo)
    tree = repo.parent / f"tree-{branch.replace('/', '-')}"
    bus.worktree_add(tree, branch)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=tree, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tree, check=True)
    (tree / name).write_text(content, encoding="utf-8")
    bus.add_all(tree)
    bus.commit(tree, f"feat: add {name}")
    return tree


def test_secrets_scan_flags_tokens():
    # added lines with tokens flagged, context lines ignored
    diff = "--- a/x\n+++ b/x\n+api_key = \"sk-1234567890abcdef\"\n context line\n-some removal\n"
    hits = scan_secrets(diff)
    assert len(hits) == 1
    assert hits[0].label == "hardcoded api key"
    assert scan_secrets("--- a\n+++ b\n context only\n") == []


def test_clean_branch_approved(tmp_path: Path):
    # plain change with no runs recorded gets approved (no evidence either way)
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    tree = _branch_with_file(repo, "task/a-clean", "ok.txt", "hello\n")
    engine = ReviewerEngine(hub=Hub())
    from harness.mcp.graphify import NativeGraphProvider

    engine.hub.register(NativeGraphProvider())
    report = engine.review("a", repo, "task/a-clean", "main", tree, offline=True)
    assert report.verdict == "APPROVED"
    assert report.files == 1


def test_secret_branch_blocked(tmp_path: Path):
    # committed secret triggers CHANGES_REQUESTED with a pointer
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    tree = _branch_with_file(repo, "task/a-leak", "cfg.py", "api_key = \"sk-1234567890abcdef\"\n")
    engine = ReviewerEngine(hub=Hub())
    from harness.mcp.graphify import NativeGraphProvider

    engine.hub.register(NativeGraphProvider())
    report = engine.review("a", repo, "task/a-leak", "main", tree, offline=True)
    assert report.verdict == "CHANGES_REQUESTED"
    assert any("secret" in note for note in report.critique)


def test_cycle_branch_blocked(tmp_path: Path):
    # two modules importing each other form a cycle the reviewer must catch
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    tree = repo.parent / "tree-cycle"
    bus.worktree_add(tree, "task/a-cycle")
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=tree, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tree, check=True)
    (tree / "mod_a.py").write_text("import mod_b\n", encoding="utf-8")
    (tree / "mod_b.py").write_text("import mod_a\n", encoding="utf-8")
    bus.add_all(tree)
    bus.commit(tree, "feat: cyclic modules")
    engine = ReviewerEngine(hub=Hub())
    from harness.mcp.graphify import NativeGraphProvider

    engine.hub.register(NativeGraphProvider())
    report = engine.review("a", repo, "task/a-cycle", "main", tree, offline=True)
    assert report.verdict == "CHANGES_REQUESTED"
    assert any("cycle" in note for note in report.critique)


def test_empty_diff_blocked(tmp_path: Path):
    # identical branches have nothing to merge
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    engine = ReviewerEngine(hub=Hub())
    report = engine.review("a", repo, "main", "main", repo, offline=True)
    assert report.verdict == "CHANGES_REQUESTED"


def test_hygiene_blocks_state_files(tmp_path: Path):
    # committed sqlite and .harness state must not reach main
    from harness.reviewer.checks import check_hygiene

    assert check_hygiene(["src/a.py"]) is None
    assert check_hygiene(["src/a.py", ".harness/worker/t1.md"]) is None
    note = check_hygiene(["src/a.py", ".harness/harness.db", "notes.db"])
    assert note is not None and ".harness/harness.db" in note
