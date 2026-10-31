"""background job tests: live output, waiting on a pattern, kill and cleanup, on the real local backend."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from harness.sandbox.runner import LocalSandbox
from harness.tools.jobs import register_jobs
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.shell import register_shell
from harness.tools.store import OutputStore

pytestmark = pytest.mark.skipif(os.name == "nt", reason="the local backend needs a posix sh")


@pytest.fixture()
def env(tmp_path: Path):
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore(), runner=LocalSandbox(tmp_path)))
    register_shell(reg)
    mgr = register_jobs(reg)
    yield reg, mgr
    mgr.close()


def _call(reg: Registry, name: str, **args):
    return reg.call(ToolCall(name, args))


def test_output_streams_while_the_job_runs_and_the_exit_code_closes_it(env) -> None:
    reg, mgr = env
    res = _call(reg, "job_start", cmd="echo first; sleep 1; echo second; exit 3")
    assert res.ok and res.result.startswith("started job1, output out#1")
    time.sleep(0.5)
    live = _call(reg, "job_tail", id="job1").result
    assert live.startswith("job1 [running]") and "first" in live and "second" not in live
    assert reg.ctx.store.get("out#1").running
    done = _call(reg, "job_wait", id="job1", timeout=10).result
    assert done.startswith("job1: exit 3") and "second" in done
    entry = reg.ctx.store.get("out#1")
    assert not entry.running and entry.exit_code == 3 and entry.lines == ["first", "second"]
    assert "exit 3" in reg.ctx.store.stub("out#1")


def test_wait_returns_as_soon_as_the_pattern_shows_up(env) -> None:
    reg, mgr = env
    _call(reg, "job_start", cmd="echo booting; sleep 0.3; echo 'Listening on port 8080'; sleep 30")
    started = time.monotonic()
    res = _call(reg, "job_wait", id="job1", timeout=20, pattern="listening on").result
    assert time.monotonic() - started < 10 and res.startswith("job1: matched on line 2") and "8080" in res
    assert _call(reg, "job_status").result.startswith("job1 [running]")


def test_wait_reports_a_timeout_for_a_job_that_stays_quiet(env) -> None:
    reg, _ = env
    _call(reg, "job_start", cmd="sleep 30")
    res = _call(reg, "job_wait", id="job1", timeout=1).result
    assert "timeout after 1s, still running" in res and "(no output yet)" in res


def test_kill_stops_the_whole_process_group(env, tmp_path: Path) -> None:
    reg, _ = env
    _call(reg, "job_start", cmd=f"sh -c 'sleep 30 & echo $! > {tmp_path}/child.pid; wait'")
    for _ in range(50):
        if (tmp_path / "child.pid").exists():
            break
        time.sleep(0.1)
    child = int((tmp_path / "child.pid").read_text())
    assert _call(reg, "job_kill", id="job1").result == "job1 stopped"
    time.sleep(0.5)
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)
    assert "killed" in _call(reg, "job_status", id="job1").result
    assert "already finished" in _call(reg, "job_kill", id="job1").result


def test_stderr_is_merged_in_order_and_unicode_survives_chunk_edges(env) -> None:
    reg, _ = env
    _call(reg, "job_start", cmd="echo out; echo err >&2; printf 'привет'; printf ' мир\\n'")
    _call(reg, "job_wait", id="job1", timeout=10)
    assert reg.ctx.store.get("out#1").lines == ["out", "err", "привет мир"]


def test_limits_and_errors(env, tmp_path: Path) -> None:
    reg, mgr = env
    mgr.max_jobs = 2
    assert _call(reg, "job_start", cmd="sleep 30").ok and _call(reg, "job_start", cmd="sleep 30").ok
    assert "already running" in _call(reg, "job_start", cmd="sleep 30").error
    assert "unknown job job9" in _call(reg, "job_tail", id="job9").error
    assert not _call(reg, "job_start", cmd=" ").ok and not _call(reg, "job_wait", id="job1", timeout=999).ok
    assert "bad pattern" in _call(reg, "job_wait", id="job1", pattern="(").error
    assert _call(reg, "job_status").result.count("[running]") == 2


def test_close_kills_everything_still_running(env) -> None:
    reg, mgr = env
    _call(reg, "job_start", cmd="sleep 30")
    proc = mgr.jobs["job1"].proc
    mgr.close()
    assert proc.poll() is not None


def test_backend_without_spawn_gives_a_clear_error(tmp_path: Path) -> None:
    class _NoSpawn:
        name = "wasi"

    reg = Registry(ToolContext(root=tmp_path, store=OutputStore(), runner=_NoSpawn()))
    register_jobs(reg)
    assert "cannot run background jobs" in _call(reg, "job_start", cmd="ls").error
    bare = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_jobs(bare)
    assert "cannot run background jobs" in bare.call(ToolCall("job_start", {"cmd": "ls"})).error


def test_store_append_handles_partial_lines_and_caps_runaway_output() -> None:
    store = OutputStore()
    entry = store.open("x")
    for chunk in ("ab", "c\nde", "f\n\n", "tail"):
        store.append(entry.id, chunk)
    assert entry.lines == ["abc", "def", "", "tail"] and entry.partial
    store.finish(entry.id, 0, 5)
    assert not entry.running and not entry.partial
    from harness.tools import store as store_mod

    small = OutputStore()
    e2 = small.open("y")
    old = store_mod.MAX_JOB_LINES
    store_mod.MAX_JOB_LINES = 3
    try:
        small.append(e2.id, "1\n2\n3\n4\n5\n")
        small.append(e2.id, "6\n")
    finally:
        store_mod.MAX_JOB_LINES = old
    assert e2.lines[:3] == ["1", "2", "3"] and e2.lines.count(store_mod.CAP_NOTE) == 1 and len(e2.lines) == 6


def _docker_image_ready(image: str = "python:3.12-slim") -> bool:
    import shutil
    import subprocess

    if shutil.which("docker") is None:
        return False
    probe = subprocess.run(["docker", "image", "inspect", image], capture_output=True)
    return probe.returncode == 0


@pytest.mark.skipif(not _docker_image_ready(), reason="needs docker and the python:3.12-slim image")
def test_docker_job_stream_and_kill_reach_the_whole_process_tree(tmp_path: Path) -> None:
    import subprocess

    from harness.sandbox.runner import DockerSandbox

    sb = DockerSandbox(tmp_path, image="python:3.12-slim", network="none")
    sb.start()
    scan = "import glob;print(sum(1 for p in glob.glob('/proc/[0-9]*/cmdline') if b'sleep\\x0060' in open(p,'rb').read()))"

    def count() -> int:
        out = subprocess.run([sb.runtime, "exec", sb.container, "python3", "-c", scan], capture_output=True, text=True)
        return int(out.stdout.strip())

    try:
        job = sb.spawn("echo up; sleep 60 & sleep 60; wait")
        assert job.stdout.readline() == b"up\n"
        time.sleep(0.5)
        assert count() == 2
        job.terminate()
        time.sleep(1.5)
        # killing only the local docker client or only the recorded pid would leave both sleeps alive
        assert count() == 0 and job.poll() is not None
    finally:
        sb.stop()
