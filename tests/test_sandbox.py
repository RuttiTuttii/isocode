"""sandbox tests, local backend only, docker tests skip without a runtime."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from harness.sandbox.runner import LocalSandbox, build_runner, detect_runtime, resolve_backend


def test_local_exec_echo(tmp_path: Path):
    # basic exec returns output and zero exit
    box = LocalSandbox(tmp_path)
    box.start()
    result = box.exec(["echo", "hello"])
    assert result.ok
    assert "hello" in result.stdout


def test_local_exec_failure(tmp_path: Path):
    # nonzero exits surface, never raise
    box = LocalSandbox(tmp_path)
    result = box.exec("exit 3")
    assert not result.ok
    assert result.exit_code == 3


def test_local_env_scrubbed(tmp_path: Path, monkeypatch):
    # secrets must not leak into the fallback shell
    monkeypatch.setenv("OPENAI_API_KEY", "super-secret")
    monkeypatch.setenv("MY_PUBLIC_VAR", "visible")
    box = LocalSandbox(tmp_path)
    scrubbed = box._scrubbed_env()
    assert "OPENAI_API_KEY" not in scrubbed
    # allowlist keeps only known vars, custom ones stay out too
    assert "MY_PUBLIC_VAR" not in scrubbed
    assert "PATH" in scrubbed


def test_local_missing_dir():
    # fail fast on a bad workdir instead of running in the wrong place
    box = LocalSandbox("/tmp/opencode/definitely-not-here-12345")
    with pytest.raises(RuntimeError):
        box.start()


def test_resolve_backend_local():
    # explicit local always resolves without touching docker
    assert resolve_backend("local") == "local"


def test_build_runner_local(tmp_path: Path):
    # factory returns a working local runner for tests and ci
    runner = build_runner("local", tmp_path)
    assert runner.name == "local"


def test_docker_absent_or_skipped(tmp_path: Path):
    # document the environment, skip real docker work when no runtime exists
    if not detect_runtime():
        pytest.skip("no docker/podman on this host")
    runner = build_runner("docker", tmp_path)
    assert runner.name == "docker"
    _ = os.environ.get("PATH")


def test_local_env_never_writes_bytecode(tmp_path: Path):
    # test runs inside the worktree must not leave __pycache__ behind as "undeclared changes"
    assert LocalSandbox(tmp_path)._scrubbed_env()["PYTHONDONTWRITEBYTECODE"] == "1"
