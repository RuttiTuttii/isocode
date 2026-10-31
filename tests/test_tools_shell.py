"""shell tool tests, stubs instead of output, stored output readable on demand."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from harness.sandbox.runner import LocalSandbox
from harness.sandbox.types import ExecResult
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.shell import register_shell
from harness.tools.store import OutputStore


class _FakeRunner:
    # canned results, records what was asked so tests can see the timeout that reached the backend
    name = "fake"

    def __init__(self, result: ExecResult):
        self.result = result
        self.seen: list[tuple[str, float]] = []

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def exec(self, cmd, timeout_s: float = 120.0) -> ExecResult:
        self.seen.append((cmd, timeout_s))
        return self.result


def _reg(tmp_path: Path, runner) -> Registry:
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore(), runner=runner))
    register_shell(reg)
    return reg


def _call(reg: Registry, name: str, **args):
    return reg.call(ToolCall(name, args))


def test_run_returns_a_stub_and_keeps_the_output(tmp_path: Path) -> None:
    out = "\n".join(f"line {i}" for i in range(1, 101)) + "\n"
    runner = _FakeRunner(ExecResult(cmd="make", exit_code=0, stdout=out, duration_ms=40))
    reg = _reg(tmp_path, runner)
    res = _call(reg, "run", cmd="make", timeout=30)
    assert res.ok and "out#1" in res.result and "100 lines" in res.result
    assert "line 50" not in res.result
    assert runner.seen == [("make", 30.0)]
    assert "100:" in _call(reg, "read_output", ref="out#1", tail=1).result


def test_failed_command_stub_carries_the_tail(tmp_path: Path) -> None:
    runner = _FakeRunner(ExecResult(cmd="pytest", exit_code=1, stdout="ok\n", stderr="boom: bad thing\n"))
    res = _call(_reg(tmp_path, runner), "run", cmd="pytest")
    assert "exit 1" in res.result and "boom: bad thing" in res.result


def test_timeout_is_visible_in_the_output(tmp_path: Path) -> None:
    runner = _FakeRunner(ExecResult(cmd="sleep 9", exit_code=124, timed_out=True))
    reg = _reg(tmp_path, runner)
    assert "exit 124" in _call(reg, "run", cmd="sleep 9", timeout=5).result
    assert "[timed out after 5s]" in _call(reg, "read_output", ref="out#1").result


@pytest.mark.parametrize("args", [{"cmd": "  "}, {"cmd": "x" * 5000}, {"cmd": "ls", "timeout": 0}, {"cmd": "ls", "timeout": 601}])
def test_run_rejects_bad_input(tmp_path: Path, args: dict) -> None:
    runner = _FakeRunner(ExecResult(cmd="x", exit_code=0))
    assert not _call(_reg(tmp_path, runner), "run", **args).ok
    assert runner.seen == []


def test_run_without_a_runner_is_an_error_not_a_crash(tmp_path: Path) -> None:
    res = _call(_reg(tmp_path, None), "run", cmd="ls")
    assert not res.ok and "no runner" in res.error


def test_read_output_selectors(tmp_path: Path) -> None:
    runner = _FakeRunner(ExecResult(cmd="c", exit_code=0, stdout="a\nERR b\nc\n"))
    reg = _reg(tmp_path, runner)
    _call(reg, "run", cmd="c")
    assert _call(reg, "read_output", ref="out#1", lines="2-3").result.count("\n") == 1
    assert _call(reg, "read_output", ref="out#1", grep="err").result.startswith("2:")
    assert _call(reg, "read_output", ref="out#1", grep="zzz").result == "no matches"
    assert "only one" in _call(reg, "read_output", ref="out#1", tail=1, grep="a").error
    assert "unknown output" in _call(reg, "read_output", ref="out#7").error
    assert "lines must look like" in _call(reg, "read_output", ref="out#1", lines="x-y").error


@pytest.mark.skipif(os.name == "nt", reason="needs a posix sh")
def test_run_through_the_real_local_backend(tmp_path: Path) -> None:
    reg = _reg(tmp_path, LocalSandbox(tmp_path))
    res = _call(reg, "run", cmd="echo hi; echo oops >&2; exit 3")
    assert "exit 3" in res.result and "oops" in res.result
