"""real vm end-to-end: boots the installed guest image, skipped when qemu or the image is missing.

install first: harness sandbox install --source <manifest or bundle>
"""

import subprocess
from pathlib import Path

import pytest

from harness.clarifier.repository import create_task
from harness.clarifier.types import TaskNode
from harness.db import init_db
from harness.gitbus.manager import GitBus
from harness.sandbox.probe import find_qemu, probe_machine
from harness.sandbox.vm import VmSandbox, image_dir
from harness.sandbox.worker import WorkerLoop

HOME = Path.home() / ".harness"
_probe = probe_machine(HOME)
pytestmark = pytest.mark.skipif(
    not find_qemu(HOME) or not (image_dir(HOME, _probe.guest_arch) / "rootfs.qcow2").is_file(),
    reason="qemu or guest image not installed",
)


def test_exec_snapshot_restore_and_network_policy(tmp_path):
    (tmp_path / "main.py").write_text("print('hello from guest')\n")
    sb = VmSandbox(tmp_path, boot_timeout_s=180)
    sb.start()
    try:
        res = sb.exec("python3 main.py")
        assert res.ok and res.stdout.strip() == "hello from guest"
        assert sb.exec("curl -sS -m 4 https://deb.debian.org >/dev/null").exit_code != 0  # network=none
        sb.exec("echo v1 > state.txt")
        sb.snapshot("s1")
        sb.exec("echo v2 > state.txt")
        sb.restore("s1")
        assert sb.exec("cat state.txt").stdout.strip() == "v1"
        assert sb.exec("sleep 5", timeout_s=1).timed_out
    finally:
        sb.destroy()


def test_worker_loop_commits_on_host_verified_in_guest(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    for cmd in (["git", "init", "-b", "main"], ["git", "config", "user.email", "t@t.t"], ["git", "config", "user.name", "t"]):
        subprocess.run(cmd, cwd=repo, check=True, capture_output=True)
    (repo / "README.md").write_text("hi\n")
    subprocess.run("git add -A && git commit -qm init", shell=True, cwd=repo, check=True)
    bus = GitBus(repo)
    bus.create_branch("task/e2e", "main")
    tree = tmp_path / "tree"
    bus.worktree_add(tree, "task/e2e")
    for cmd in (["git", "config", "user.email", "t@t.t"], ["git", "config", "user.name", "t"]):
        subprocess.run(cmd, cwd=tree, check=True)
    db = tmp_path / "h.db"
    init_db(db)
    task_id, _ = create_task(db, "e2e")
    sb = VmSandbox(tree, boot_timeout_s=180)
    sb.start()
    try:
        loop = WorkerLoop(sandbox=sb, gitbus=bus, worktree=tree, offline=True)
        outcomes = loop.run_all([TaskNode(id="t1", title="first"), TaskNode(id="t2", title="second")], task_id, "spec", db)
    finally:
        sb.destroy()
    assert [o.skipped for o in outcomes] == [False, False]
    assert len(bus.log_subjects(repo, "main", "task/e2e")) == 2
