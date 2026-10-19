"""built-in wasm sandbox: command interpreter always, the real interpreter when its files are present."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.sandbox import wasi
from harness.sandbox.runner import build_runner, resolve_backend
from harness.sandbox.wasi import WasiSandbox

needs_assets = pytest.mark.skipif(not wasi.wasi_available(), reason="python.wasm assets missing (scripts/fetch_wasi_assets.py)")


def _box(tmp_path: Path) -> WasiSandbox:
    box = WasiSandbox(tmp_path)
    box.start()
    return box


def test_split_chain_only_understands_and():
    assert WasiSandbox._split_chain("test -f a && python -m pytest -q") == [["test", "-f", "a"], ["python", "-m", "pytest", "-q"]]
    assert WasiSandbox._split_chain("echo 'a b'") == [["echo", "a b"]]
    for bad in ("ls | cat", "ls; ls", "ls || true", "ls &"):
        with pytest.raises(ValueError):
            WasiSandbox._split_chain(bad)


@needs_assets
def test_builtins_are_confined_to_the_project(tmp_path: Path):
    (tmp_path / "a.txt").write_text("hi\n")
    box = _box(tmp_path)
    assert box.exec("test -f a.txt").ok
    assert not box.exec("test -f missing.txt").ok
    assert box.exec("cat a.txt").stdout == "hi\n"
    assert box.exec("ls").stdout == "a.txt\n"
    assert box.exec("echo one two").stdout == "one two\n"
    outside = box.exec("cat ../../etc/passwd")
    assert outside.exit_code == 1 and "outside the project" in outside.stderr
    unknown = box.exec("rm -rf a.txt")
    assert unknown.exit_code == 127 and (tmp_path / "a.txt").exists()
    assert box.exec("ls | cat").exit_code == 2
    assert box.exec("false && echo never").stdout == ""


@needs_assets
def test_python_and_pytest_run_inside_wasm(tmp_path: Path):
    (tmp_path / "greet.py").write_text("def greet(n):\n    return f'Hello, {n}!'\n")
    (tmp_path / "test_greet.py").write_text("from greet import greet\n\ndef test_ok():\n    assert greet('W') == 'Hello, W!'\n\ndef test_bad():\n    assert greet('W') == 'x'\n")
    box = _box(tmp_path)
    run = box.exec("python -c \"import sys; print(sys.platform)\"")
    assert run.ok and run.stdout.strip() == "wasi"
    assert box.exec("python -m pytest -q test_greet.py::test_ok").ok
    failed = box.exec("pytest -q")
    assert failed.exit_code == 1 and "1 failed, 1 passed" in failed.stdout
    assert box.exec("python -m unittest discover").exit_code in (0, 5)
    script = tmp_path / "s.py"
    script.write_text("import sys; print(sys.argv[1:]); sys.exit(3)\n")
    result = box.exec("python s.py x y")
    assert result.exit_code == 3 and "['x', 'y']" in result.stdout


@needs_assets
def test_isolation_no_network_no_subprocess_no_host_files(tmp_path: Path):
    (tmp_path / "probe.py").write_text(
        "import os\n"
        "print('dirs', [d for d in ('/workspace', '/etc', '/Users', '/tmp') if os.path.exists(d)])\n"
        "try:\n    import socket; socket.socket().connect(('1.1.1.1', 80)); print('NET')\nexcept OSError: print('no-net')\n"
        "try:\n    import subprocess; subprocess.run(['ls']); print('SUB')\nexcept OSError: print('no-sub')\n"
    )
    out = _box(tmp_path).exec("python probe.py").stdout
    assert "dirs ['/workspace']" in out and "no-net" in out and "no-sub" in out


@needs_assets
def test_timeout_kills_a_runaway_loop(tmp_path: Path):
    (tmp_path / "loop.py").write_text("while True:\n    pass\n")
    started = __import__("time").monotonic()
    result = _box(tmp_path).exec("python loop.py", timeout_s=2)
    assert result.timed_out and result.exit_code == 124
    assert __import__("time").monotonic() - started < 8


@needs_assets
def test_backend_selection_prefers_docker_then_wasi(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("harness.sandbox.runner.detect_runtime", lambda: "")
    assert resolve_backend("auto") == "wasi"
    assert build_runner("auto", tmp_path).name == "wasi"
    monkeypatch.setattr("harness.sandbox.runner.detect_runtime", lambda: "docker")
    assert resolve_backend("auto") == "docker"
    assert resolve_backend("wasi") == "wasi"


def test_no_isolation_is_an_explicit_error(monkeypatch):
    monkeypatch.setattr("harness.sandbox.runner.detect_runtime", lambda: "")
    monkeypatch.setattr("harness.sandbox.wasi.wasi_available", lambda: False)
    with pytest.raises(RuntimeError, match="no isolation available"):
        resolve_backend("auto")
    assert resolve_backend("local") == "local"
