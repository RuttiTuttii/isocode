"""pr tests, manifest plus ff merge in a throwaway repo."""

from __future__ import annotations

import subprocess
from pathlib import Path

from harness.db import init_db
from harness.gitbus.manager import GitBus
from harness.gitbus.store import list_events
from harness.pr.cli import cmd_pr_create, cmd_pr_merge
from harness.pr.manifest import build_manifest, read_manifest
from harness.pr.store import create_or_update_pr, fetch_pr, mark_merged, set_verdict

import argparse


def _init_repo(path: Path) -> None:
    # same one-commit helper as other suites, kept local for independence
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, check=True)
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)


def _ns(**kwargs) -> argparse.Namespace:
    # argparse namespace stub with sane defaults
    base = dict(root=".", config=None, db=None, task="", target="", no_diff=False,
                squash=False, force=False, out="")
    base.update(kwargs)
    return argparse.Namespace(**base)


def test_manifest_roundtrip_and_merge(tmp_path: Path):
    # branch with one commit becomes a manifest, then merges ff into main
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    bus = GitBus(repo)
    bus.create_branch("task/abc-demo", "main")
    tree = tmp_path / "tree"
    bus.worktree_add(tree, "task/abc-demo")
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=tree, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tree, check=True)
    (tree / "feat.txt").write_text("new\n", encoding="utf-8")
    bus.add_all(tree)
    bus.commit(tree, "feat: demo change")

    manifest = build_manifest(bus, repo, "abc", "task/abc-demo", "main")
    assert manifest.files == ["feat.txt"]
    assert "feat: demo change" in manifest.commits[0]

    db = tmp_path / "h.db"
    init_db(db)
    from harness.clarifier.repository import create_task

    real_id, branch = create_task(db, "demo")
    assert branch.startswith("task/")
    pr_id = create_or_update_pr(db, real_id, "task/abc-demo", "main", manifest.diff_stat)
    assert pr_id
    set_verdict(db, real_id, "APPROVED", [])
    assert fetch_pr(db, real_id)["reviewer_verdict"] == "APPROVED"

    # merge needs the task branch name in db, point it at our fixture branch
    import sqlite3

    conn = sqlite3.connect(db)
    conn.execute("UPDATE tasks SET branch_name='task/abc-demo', worktree_path=? WHERE id=?", (str(tree), real_id))
    conn.commit()
    conn.close()

    code = cmd_pr_merge(_ns(root=str(repo), db=str(db), task=real_id))
    assert code == 0
    assert [event["event_type"] for event in list_events(db, real_id)] == [
        "merge_started",
        "merge_completed",
    ]
    log = subprocess.run(["git", "log", "--oneline", "main"], cwd=repo, capture_output=True, text=True)
    assert "feat: demo change" in log.stdout


def test_merge_blocked_without_approval(tmp_path: Path):
    # pending verdict blocks merge unless --force is passed
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    db = tmp_path / "h.db"
    init_db(db)
    from harness.clarifier.repository import create_task

    real_id, _ = create_task(db, "demo")
    import sqlite3

    conn = sqlite3.connect(db)
    conn.execute("UPDATE tasks SET branch_name='task/x-y' WHERE id=?", (real_id,))
    conn.commit()
    conn.execute(
        "INSERT INTO pull_requests (id, task_id, source_branch, target_branch, reviewer_verdict) "
        "VALUES ('p1', ?, 'task/x-y', 'main', 'PENDING')",
        (real_id,),
    )
    conn.commit()
    conn.close()
    code = cmd_pr_merge(_ns(root=str(repo), db=str(db), task=real_id))
    assert code == 1


def test_manifest_read_missing(tmp_path: Path):
    # read_manifest raises KeyError, tested via pr show path indirectly
    import pytest

    from harness.pr.manifest import read_manifest

    with pytest.raises(KeyError):
        read_manifest(tmp_path, "nope")
