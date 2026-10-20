"""contract tests, every cli command emits one json object under --json."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from harness.cli import main
from harness.db import init_db


def _init_repo(path: Path) -> None:
    # same one-commit helper as other suites, kept local for independence
    subprocess.run(["git", "init", "-b", "main"], cwd=path, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=path, check=True)
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)


def _run_json(capsys, argv: list[str]) -> tuple[int, dict, str]:
    # run the cli in sidecar mode, stdout must be exactly one json object
    code = main(argv)
    captured = capsys.readouterr()
    assert captured.out.strip(), "stdout must carry exactly one json object"
    assert len(captured.out.strip().splitlines()) == 1, f"stdout has extra lines: {captured.out!r}"
    return code, json.loads(captured.out), captured.err


def _harness_repo(tmp_path: Path, capsys) -> Path:
    # git repo plus harness init, the starting point for every scenario
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    assert main(["init", "--root", str(repo)]) == 0
    capsys.readouterr()  # drain setup chatter, sidecar reads start clean
    return repo


def _ns(**kwargs) -> argparse.Namespace:
    # namespace stub for direct handler calls, json off unless asked
    base = dict(root=".", config=None, db=None, task="", json=False)
    base.update(kwargs)
    return argparse.Namespace(**base)


def test_envelope_on_usage_error(tmp_path: Path, capsys):
    # unknown task is a usage error, still a single failure object on stdout
    repo = _harness_repo(tmp_path, capsys)
    code, payload, _ = _run_json(capsys, ["gitbus", "checkout", "--root", str(repo), "--task", "nope", "--json"])
    assert code == 2
    assert payload["ok"] is False
    assert payload["error"]


def test_init_json(tmp_path: Path, capsys):
    # fresh repo bootstraps config and db, payload carries paths and table count
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    code, payload, _ = _run_json(capsys, ["init", "--root", str(repo), "--json"])
    assert code == 0
    assert payload == {"ok": True, "config": payload["config"], "db": payload["db"], "tables": payload["tables"]}
    assert payload["tables"] == 13
    assert Path(payload["config"]).is_file()
    assert Path(payload["db"]).is_file()


def test_doctor_json(tmp_path: Path, capsys):
    # payload mirrors the contract keys, ok mirrors the process exit
    repo = _harness_repo(tmp_path, capsys)
    code, payload, _ = _run_json(capsys, ["doctor", "--root", str(repo), "--json"])
    assert {"ok", "config", "db", "providers", "runtime", "vm"} <= set(payload)  # new fields are additive
    assert set(payload["sandbox"]) == {"active", "docker", "wasi"}
    assert payload["providers"][0]["name"] == "local-ollama"
    assert isinstance(payload["providers"][0]["alive"], bool)
    assert payload["runtime"] is None or isinstance(payload["runtime"], str)
    assert payload["vm"]["best"] in {"kvm", "hvf", "whpx", "tcg"}
    assert code == (0 if payload["ok"] else 1)


def test_clarify_json(tmp_path: Path, capsys):
    # scripted offline interview yields task, branch, spec files and counts
    repo = _harness_repo(tmp_path, capsys)
    code, payload, _ = _run_json(
        capsys,
        ["clarify", "--root", str(repo), "--title", "demo", "--offline",
         "--answers", "python;sqlite", "--json"],
    )
    assert code == 0
    assert set(payload) == {"ok", "task_id", "branch", "spec_path", "tree_path", "nodes", "steps"}
    assert len(payload["task_id"]) == 8
    assert payload["branch"].startswith(f"task/{payload['task_id']}-")
    assert Path(payload["spec_path"]).is_file()
    assert Path(payload["tree_path"]).is_file()
    assert payload["nodes"] == 3
    # two answers consume two questions, the third is saved then left unanswered
    assert payload["steps"] == 3


def test_merge_blocked_json(tmp_path: Path, capsys):
    # pending verdict blocks the merge with the contract error shape
    repo = _harness_repo(tmp_path, capsys)
    db = repo / ".harness" / "harness.db"
    init_db(db)
    from harness.clarifier.repository import create_task

    real_id, _ = create_task(db, "demo")
    import sqlite3

    conn = sqlite3.connect(db)
    conn.execute("UPDATE tasks SET branch_name='task/x-y' WHERE id=?", (real_id,))
    conn.execute(
        "INSERT INTO pull_requests (id, task_id, source_branch, target_branch, reviewer_verdict) "
        "VALUES ('p1', ?, 'task/x-y', 'main', 'PENDING')",
        (real_id,),
    )
    conn.commit()
    conn.close()
    code, payload, _ = _run_json(capsys, ["pr", "merge", "--root", str(repo), "--task", real_id, "--json"])
    assert code == 1
    assert payload["ok"] is False
    assert payload["error"].startswith("verdict is PENDING")


def test_worker_json(tmp_path: Path, capsys):
    # clarify, checkout, then offline worker run, commits array per node
    repo = _harness_repo(tmp_path, capsys)
    _, clarify, _ = _run_json(
        capsys,
        ["clarify", "--root", str(repo), "--title", "demo", "--offline", "--answers", "a;b", "--json"],
    )
    task_id = clarify["task_id"]
    code, checkout, _ = _run_json(
        capsys, ["gitbus", "checkout", "--root", str(repo), "--task", task_id, "--json"]
    )
    assert code == 0
    assert checkout == {"ok": True, "branch": checkout["branch"], "worktree": checkout["worktree"]}
    tree = Path(checkout["worktree"])
    subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=tree, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=tree, check=True)
    code, worker, _ = _run_json(
        capsys,
        ["worker", "run", "--root", str(repo), "--task", task_id,
         "--offline", "--backend", "local", "--json"],
    )
    assert code == 0
    assert worker["ok"] is True
    assert [entry["node"] for entry in worker["commits"]] == ["t1", "t2", "t3"]
    assert all(len(entry["sha"]) == 40 for entry in worker["commits"])


def test_sandbox_exec_json_keeps_command_failure_as_data(tmp_path: Path, capsys):
    # nonzero exit is data, ok stays true and exit_code carries it
    repo = _harness_repo(tmp_path, capsys)
    code, payload, _ = _run_json(
        capsys, ["sandbox", "exec", "--root", str(repo), "--backend", "local", "--json", "--", "false"]
    )
    assert code == 0
    assert payload["ok"] is True
    assert payload["exit_code"] == 1
    assert set(payload) == {"ok", "exit_code", "stdout", "stderr", "duration_ms"}


def test_worker_failure_json(tmp_path: Path, capsys, monkeypatch):
    # node failure is a failure envelope with the node id attached
    import harness.cli as cli_module
    from harness.sandbox.worker import WorkerError

    repo = _harness_repo(tmp_path, capsys)
    _, clarify, _ = _run_json(
        capsys,
        ["clarify", "--root", str(repo), "--title", "demo", "--offline", "--answers", "a", "--json"],
    )
    task_id = clarify["task_id"]
    _, checkout, _ = _run_json(
        capsys, ["gitbus", "checkout", "--root", str(repo), "--task", task_id, "--json"]
    )
    assert Path(checkout["worktree"]).is_dir()

    class _boom:
        def __init__(self, *args, **kwargs):
            pass

        def run_all(self, *args, **kwargs):
            raise WorkerError("t2", "gave up after 3 attempts: boom")

    monkeypatch.setattr(cli_module, "WorkerLoop", _boom)
    code, payload, _ = _run_json(
        capsys,
        ["worker", "run", "--root", str(repo), "--task", task_id,
         "--offline", "--backend", "local", "--json"],
    )
    assert code == 1
    assert payload["ok"] is False
    assert payload["node"] == "t2"
    assert "[t2]" in payload["error"]


def test_human_text_goes_to_stderr_under_json(tmp_path: Path, capsys):
    # sidecar purity, stdout is json only, chatter lands on stderr
    repo = _harness_repo(tmp_path, capsys)
    code, payload, err = _run_json(capsys, ["doctor", "--root", str(repo), "--json"])
    assert payload["ok"] == (code == 0)
    assert "config ok" in err or "provider" in err
