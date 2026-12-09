"""resource caps of the sandbox: config, the docker flags, the cpu fallback and `harness sandbox limits`."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from harness.cli import main
from harness.config import HarnessConfig, SandboxConfig
from harness.sandbox import runner as runner_mod
from harness.sandbox.runner import DockerSandbox, Limits, build_runner, limits_from


def test_defaults_and_validation():
    cfg = SandboxConfig()
    assert (cfg.cpus, cfg.memory_mb, cfg.pids, cfg.wasi_pip) == (2.0, 1024, 256, True)
    for bad in ({"cpus": 0}, {"memory_mb": 64}, {"pids": 1}):
        with pytest.raises(ValueError):
            SandboxConfig(**bad)
    assert limits_from(HarnessConfig(sandbox=SandboxConfig(cpus=1.5, memory_mb=512))) == Limits(1.5, 512, 256, True)


def test_docker_flags_cap_cpu_memory_swap_and_processes():
    assert Limits(1.5, 300, 64).docker_args() == [
        "--cpus", "1.5", "--memory", "300m", "--memory-swap", "300m", "--pids-limit", "64",
    ]
    assert "--cpus" not in Limits().docker_args(with_cpus=False)


def _docker(tmp_path: Path, monkeypatch, refuse_cpus: bool) -> tuple[DockerSandbox, list[list[str]]]:
    calls: list[list[str]] = []

    def fake_run(argv, **kw):
        calls.append(list(argv))
        if refuse_cpus and "--cpus" in argv:
            raise subprocess.CalledProcessError(125, argv, stderr="Error: crun: the requested cgroup controller `cpu` is not available")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(runner_mod.subprocess, "run", fake_run)
    box = DockerSandbox(tmp_path, image="python:3.12-slim", runtime="podman", limits=Limits(cpus=1, memory_mb=256, pids=32))
    return box, calls


def test_docker_start_passes_the_caps(tmp_path: Path, monkeypatch):
    box, calls = _docker(tmp_path, monkeypatch, refuse_cpus=False)
    box.start()
    run = calls[0]
    assert run[run.index("--cpus") + 1] == "1" and run[run.index("--memory") + 1] == "256m"
    assert run[run.index("--pids-limit") + 1] == "32" and box.limits_note == ""


def test_missing_cpu_controller_degrades_to_memory_and_pids(tmp_path: Path, monkeypatch):
    box, calls = _docker(tmp_path, monkeypatch, refuse_cpus=True)
    box.start()
    assert len(calls) == 2 and "--cpus" not in calls[1] and "--memory" in calls[1]
    assert "cpu cap not applied" in box.limits_note


def test_other_start_errors_are_not_swallowed(tmp_path: Path, monkeypatch):
    def fake_run(argv, **kw):
        raise subprocess.CalledProcessError(125, argv, stderr="no space left on device")

    monkeypatch.setattr(runner_mod.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="no space left"):
        DockerSandbox(tmp_path, image="python:3.12-slim", runtime="docker").start()


def test_build_runner_hands_the_caps_to_every_backend(tmp_path: Path, monkeypatch):
    lim = Limits(cpus=2.5, memory_mb=300, pids=99, wasi_pip=False)
    monkeypatch.setattr(runner_mod, "resolve_backend", lambda b: b)
    docker = build_runner("docker", tmp_path, limits=lim)
    assert docker.limits == lim
    wasi = build_runner("wasi", tmp_path, limits=lim)
    assert wasi.memory_mb == 300 and wasi.pip_enabled is False
    vm = build_runner("vm", tmp_path, limits=lim)
    # vcpus round up, the guest gets at least 512 MB
    assert vm.cpus == 3 and vm.memory_mb == 512


def test_cli_limits_reads_writes_and_refuses_bad_values(tmp_path: Path, capsys):
    cfg = tmp_path / "config.yaml"
    assert main(["sandbox", "limits", "--config", str(cfg), "--cpus", "1.5", "--memory-mb", "768", "--pip", "off", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["cpus"] == 1.5 and out["memory_mb"] == 768 and out["wasi_pip"] is False
    assert main(["sandbox", "limits", "--config", str(cfg), "--pids", "4", "--json"]) != 0
    assert "pids" in json.loads(capsys.readouterr().out)["error"]
    assert main(["sandbox", "limits", "--config", str(cfg), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["pids"] == 256
