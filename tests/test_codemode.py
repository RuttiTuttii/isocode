"""code mode: the json-rpc bridge, tool calls from a script, limits, cancel, isolation and that nothing changes when it is off."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from harness.providers.base import ChatRequest, ChatResponse, ToolCallRequest
from harness.sandbox import wasi
from harness.sandbox.runner import DockerSandbox, LocalSandbox
from harness.sandbox.wasi import WasiSandbox, WasiStdioProcess
from harness.tools.agents import register_agents
from harness.tools.codemode import BOOTSTRAP, BOOTSTRAP_WASI, SCRIPT_DENIED, cheat_sheet, code_mode_blocker, register_codemode
from harness.tools.fs import register_fs
from harness.tools.git import register_git
from harness.tools.interact import register_interact
from harness.tools.loop import ChatLoop
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.shell import register_shell
from harness.tools.store import OutputStore


@pytest.fixture(params=["local", "wasi"], autouse=True)
def engine(request, monkeypatch) -> str:
    # every test runs twice with the direct-mode runner: once with the script in a local python (the fallback), once in
    # the built-in wasm sandbox (what LocalSandbox picks when its files are there)
    if request.node.name.startswith("test_strict_docker") and request.param == "wasi":
        pytest.skip("does not use the local runner")
    if request.param == "wasi":
        if not wasi.stdio_available():
            pytest.skip("needs the wasm assets (scripts/fetch_wasi_assets.py or HARNESS_WASI_DIR) and a posix host")
    else:
        monkeypatch.setattr(wasi, "stdio_available", lambda: False)
    return request.param


class _Gateway:
    # one scripted answer per request; records every request so the tool set and the prompt can be read back
    def __init__(self, *answers: ChatResponse | str):
        self.answers = list(answers)
        self.requests: list[ChatRequest] = []

    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        self.requests.append(request.model_copy(deep=True))
        answer = self.answers.pop(0) if self.answers else "done"
        if isinstance(answer, str):
            return ChatResponse(text=answer, model="m", prompt_tokens=10, completion_tokens=5)
        return answer


def _registry(root: Path, runner: Any = None, with_code: bool = True, timeout_s: float = 20.0, max_calls: int = 200) -> Registry:
    reg = Registry(ToolContext(root=root, store=OutputStore(), runner=runner if runner is not None else LocalSandbox(root), memory={}))
    register_fs(reg)
    register_shell(reg)
    register_git(reg)
    register_interact(reg)
    register_agents(reg)
    if with_code:
        register_codemode(reg, timeout_s, max_calls)
    return reg


def _loop(root: Path, gw: Any = None, events: list | None = None, native: bool = True, **kw: Any) -> ChatLoop:
    reg = kw.pop("registry", None) or _registry(root)
    observer = (lambda kind, payload: events.append((kind, payload))) if events is not None else None
    loop = ChatLoop(gateway=gw or _Gateway(), provider="p", model="m", registry=reg, native=native, observer=observer, **kw)
    return loop


def _script(loop: ChatLoop, code: str):
    return loop.registry.call(ToolCall("run_script", {"code": code}))


def _on(root: Path, **kw: Any) -> ChatLoop:
    loop = _loop(root, **kw)
    assert loop.set_code_mode(True) == ""
    return loop


def test_script_prints_returns_and_calls_tools_through_the_bridge(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("alpha\nbeta\n")
    loop = _on(tmp_path)
    res = _script(loop, "text = plain(read_file(path='a.txt'))\nprint(text.upper())\nreturn {'lines': len(text.splitlines())}")
    assert res.ok, res.error
    assert "ALPHA\nBETA" in res.result and '[return] {"lines": 2}' in res.result
    assert "[script s1: 1 tool calls" in res.result


def test_positional_arguments_and_top_level_await_work(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("x\n")
    res = _script(_on(tmp_path), "await asyncio.sleep(0)\nprint(read_file('a.txt').splitlines()[0])")
    assert res.ok and "a.txt (1 lines)" in res.result


def test_a_failing_tool_is_an_exception_inside_the_script(tmp_path: Path) -> None:
    loop = _on(tmp_path)
    caught = _script(loop, "try:\n    read_file(path='missing.txt')\nexcept ToolError as exc:\n    print('caught', exc)")
    assert caught.ok and "caught ValueError: not a file: missing.txt" in caught.result
    # not caught: the script fails, the person and the model see the traceback and the prints before it
    bad = _script(loop, "print('before')\nread_file(path='missing.txt')")
    assert not bad.ok and "before" in bad.error and "ToolError" in bad.error and "[error]" in bad.error


def test_paths_are_still_checked_by_the_registry(tmp_path: Path) -> None:
    (tmp_path.parent / "outside.txt").write_text("secret")
    res = _script(_on(tmp_path), "try:\n    print(read_file(path='../outside.txt'))\nexcept ToolError as exc:\n    print('refused', exc)")
    assert "refused" in res.result and "outside the worktree" in res.result and "secret" not in res.result


def test_syntax_error_and_denied_tools_are_reported(tmp_path: Path) -> None:
    loop = _on(tmp_path)
    assert "SyntaxError" in _script(loop, "def (:").error
    res = _script(loop, "for name in ('ask_user', 'agent_run', 'run_script', 'nope'):\n    try:\n        globals()[name]\n    except KeyError:\n        print('no', name)")
    assert res.ok and res.result.count("no ") == 4


def test_calls_in_parallel_with_threads_and_asyncio(tmp_path: Path) -> None:
    loop = _on(tmp_path)
    started = time.monotonic()
    res = _script(loop, (
        "async def one(i):\n"
        "    return await asyncio.to_thread(run, cmd='sleep 1')\n"
        "stubs = await asyncio.gather(*(one(i) for i in range(4)))\n"
        "more = pmap(run, ['sleep 1'] * 4)\n"
        "print(len(stubs), len(more))"
    ))
    assert res.ok and "4 4" in res.result and "8 tool calls" in res.result
    # eight one-second commands in two waves of four, not in a row
    assert time.monotonic() - started < 6


def test_timeout_kills_the_script_and_keeps_what_it_printed(tmp_path: Path) -> None:
    loop = _loop(tmp_path, registry=_registry(tmp_path, timeout_s=1.0))
    loop.set_code_mode(True)
    started = time.monotonic()
    res = _script(loop, "print('partial')\nwhile True:\n    run(cmd='sleep 0.3')")
    assert not res.ok and "timed out after 1 s" in res.error and "partial" in res.error
    assert time.monotonic() - started < 6
    # a script that never calls a tool cannot check the clock: the process is killed instead and its output is lost
    started = time.monotonic()
    spin = _script(loop, "while True:\n    pass")
    assert not spin.ok and "timed out after 1 s" in spin.error
    assert time.monotonic() - started < 9


def test_call_limit_fails_the_calls_over_it(tmp_path: Path) -> None:
    loop = _loop(tmp_path, registry=_registry(tmp_path, max_calls=3))
    loop.set_code_mode(True)
    res = _script(loop, (
        "done = 0\n"
        "for i in range(6):\n"
        "    try:\n"
        "        list_dir()\n"
        "        done += 1\n"
        "    except ToolError as exc:\n"
        "        last = str(exc)\n"
        "print(done, last)"
    ))
    assert res.ok and "3 tool call limit reached (3 per script)" in res.result and "3 calls refused" in res.result


def test_stop_kills_the_script(tmp_path: Path) -> None:
    cancel = threading.Event()
    loop = _on(tmp_path, cancel=cancel)
    threading.Timer(0.6, cancel.set).start()
    started = time.monotonic()
    res = _script(loop, "import time\ntime.sleep(30)")
    assert not res.ok and "stopped by the person" in res.error
    assert time.monotonic() - started < 5


def test_long_output_goes_to_the_store_with_a_ref(tmp_path: Path) -> None:
    loop = _on(tmp_path)
    res = _script(loop, "for i in range(3000):\n    print('row', i)")
    assert res.ok and "omitted" in res.result and "out#1" in res.result and len(res.result) < 6000
    store = loop.registry.ctx.store
    assert store.get("out#1").lines[2999] == "row 2999"
    # a later script reads the whole text back and filters it itself
    again = _script(loop, "print(len([l for l in output('out#1').splitlines() if l.endswith('7')]))")
    assert again.ok and "300" in again.result


def test_the_script_has_no_environment_and_no_project_cwd(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ISOCODE_TEST_SECRET", "hunter2")
    res = _script(_on(tmp_path), (
        "import os\nprint(sorted(os.environ))\n"
        "try:\n    print(os.getcwd())\n    print(os.listdir('.'))\nexcept OSError:\n    print('no cwd')"
    ))
    assert res.ok, res.error
    assert "ISOCODE_TEST_SECRET" not in res.result and "hunter2" not in res.result
    assert str(tmp_path) not in res.result and ("[]" in res.result or "no cwd" in res.result)


def test_events_carry_the_script_id(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("x\n")
    events: list = []
    loop = _on(tmp_path, events=events)
    call = ToolCallRequest(id="c1", name="run_script", args={"code": "print(read_file(path='a.txt'))\nprint(len(list_dir()))"})
    loop.gateway = _Gateway(ChatResponse(text="", tool_calls=[call], model="m", prompt_tokens=10, completion_tokens=5), "done")
    assert loop.send("go") == "done"
    kinds = [k for k, _ in events]
    assert kinds.index("script_started") < kinds.index("script_finished")
    started = next(p for k, p in events if k == "script_started")
    assert started["script_id"] == "s1" and "read_file" in started["code"]
    inner = [p for k, p in events if k in ("tool_call_started", "tool_call_finished") and p.get("script_id")]
    assert [p["tool"] for p in inner] == ["read_file", "read_file", "list_dir", "list_dir"] or len(inner) == 4
    assert {p["script_id"] for p in inner} == {"s1"}
    outer = [p for k, p in events if k == "tool_call_started" and p["tool"] == "run_script"]
    assert len(outer) == 1 and "script_id" not in outer[0]
    finished = next(p for k, p in events if k == "script_finished")
    assert finished["ok"] is True and finished["tool_calls"] == 2
    # the answer of run_script reached the history like any tool result
    assert "[script s1: 2 tool calls" in next(m.content for m in loop.history if m.role == "tool")


def test_text_mode_runs_a_script_from_a_fenced_block(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("hello\n")
    block = '```tool\n' + json.dumps({"tool": "run_script", "args": {"code": "print(plain(read_file('a.txt')))"}}) + '\n```'
    gw = _Gateway(block, "done")
    loop = _loop(tmp_path, gw, native=False)
    loop.set_code_mode(True)
    assert loop.send("go") == "done"
    assert any("hello" in m.content for m in loop.history if m.role == "user")
    listing = gw.requests[0].messages[0].content
    assert "- run_script(code)" in listing and "- read_file(" not in listing and "read_file(path: str" in listing
    assert "- ask_user(" in listing and "- agent_run(" in listing


def test_the_model_sees_run_script_and_the_tools_a_script_cannot_call(tmp_path: Path) -> None:
    gw = _Gateway("done")
    loop = _on(tmp_path, gw=gw)
    loop.send("go")
    request = gw.requests[0]
    assert {t.name for t in request.tools} == set(SCRIPT_DENIED)
    description = next(t.description for t in request.tools if t.name == "run_script")
    assert "read_file(path: str, lines?: str" in description
    assert "ask_user(" not in description and "agent_run(" not in description and "run_script(" not in description
    system = request.messages[0].content
    assert "code mode is on" in system and "20 s" in system and "200 tool calls" in system
    # the sheet comes from the registry specs, so a new tool shows up without touching anything here
    assert cheat_sheet(loop.registry) in description


def test_with_code_mode_off_nothing_changes(tmp_path: Path) -> None:
    reference = _loop(tmp_path, registry=_registry(tmp_path, with_code=False))
    for native in (True, False):
        plain_loop = _loop(tmp_path, registry=_registry(tmp_path, with_code=False), native=native)
        wired = _loop(tmp_path, registry=_registry(tmp_path), native=native)
        assert wired.code_mode is False and not wired.registry.has("run_script")
        assert wired._messages()[0].content == plain_loop._messages()[0].content
        assert [s.model_dump() for s in wired._visible_specs()] == [s.model_dump() for s in plain_loop._visible_specs()]
        assert wired.registry.names() == plain_loop.registry.names()
        # switched on and off again it is back to the very same text
        wired.set_code_mode(True)
        assert wired._messages()[0].content != plain_loop._messages()[0].content
        wired.set_code_mode(False)
        assert wired._messages()[0].content == plain_loop._messages()[0].content
        assert wired.registry.names() == plain_loop.registry.names()
    assert reference.code_mode is False
    gw = _Gateway("done")
    _loop(tmp_path, gw, registry=_registry(tmp_path)).send("go")
    assert "run_script" not in {t.name for t in gw.requests[0].tools} and "code mode" not in gw.requests[0].messages[0].content


class _NoChannel:
    # a runner like the built-in wasm sandbox: it runs commands but cannot keep a pipe open
    name = "wasi"

    def start(self) -> None: ...
    def stop(self) -> None: ...


def test_a_sandbox_without_an_interactive_channel_refuses_code_mode_with_a_reason(tmp_path: Path) -> None:
    reg = _registry(tmp_path, runner=_NoChannel())
    loop = _loop(tmp_path, registry=reg)
    reason = loop.set_code_mode(True)
    assert "wasi" in reason and "docker" in reason and loop.code_mode is False and not reg.has("run_script")
    assert code_mode_blocker(LocalSandbox(tmp_path)) == "" and "needs a command runner" in code_mode_blocker(None)


def test_children_of_agent_run_do_not_get_run_script(tmp_path: Path) -> None:
    from harness.tools.agents import CHILD_DENIED

    assert "run_script" in CHILD_DENIED


def test_direct_mode_picks_the_wasm_sandbox_when_it_is_there_and_a_local_python_when_not(tmp_path: Path, engine: str) -> None:
    proc = LocalSandbox(tmp_path).spawn_stdio(BOOTSTRAP, BOOTSTRAP_WASI)
    try:
        assert isinstance(proc, WasiStdioProcess) == (engine == "wasi")
    finally:
        proc.close()


def _wasi_box(tmp_path: Path) -> WasiSandbox:
    box = WasiSandbox(tmp_path, site=tmp_path.parent / f"{tmp_path.name}-venv")
    box.start()
    return box


def test_strict_wasi_the_script_has_no_project_no_host_files_no_processes(tmp_path: Path, engine: str) -> None:
    if engine == "local":
        pytest.skip("wasm only")
    project = tmp_path / "project"
    project.mkdir()
    (project / "a.txt").write_text("inside\n")
    secret = tmp_path / "host-secret.txt"
    secret.write_text("outside")
    loop = _loop(project, registry=_registry(project, runner=_wasi_box(project)))
    assert loop.set_code_mode(True) == ""
    res = _script(loop, (
        "import os\n"
        f"for path in ({str(secret)!r}, {str(project / 'a.txt')!r}, '/workspace/a.txt', 'a.txt', '/etc/passwd'):\n"
        "    try:\n        open(path)\n        print('READ', path)\n    except OSError:\n        print('closed', path)\n"
        "try:\n    import subprocess\n    subprocess.run(['ls'])\n    print('SPAWNED')\nexcept Exception:\n    print('no processes')\n"
        "try:\n    import socket\n    socket.create_connection(('1.1.1.1', 80), timeout=2)\n    print('NET')\nexcept Exception:\n    print('no network')\n"
        "print('bridge:', plain(read_file(path='a.txt')).strip())\n"
        "print('run:', run(cmd='echo hi').splitlines()[1])"
    ))
    assert res.ok, res.error
    assert "READ" not in res.result and res.result.count("closed") == 5
    assert "SPAWNED" not in res.result and "NET" not in res.result
    assert "bridge: inside" in res.result and "run: exit 0" in res.result


def test_wasm_script_pipes_do_not_deadlock_in_any_order(tmp_path: Path, engine: str) -> None:
    if engine == "local":
        pytest.skip("wasm only")
    box = _wasi_box(tmp_path)
    # stopped at once, before the guest got to open its ends, and stopped while it waits for its first line
    for delay in (0.0, 0.05, 0.6):
        proc = box.spawn_stdio(BOOTSTRAP, BOOTSTRAP_WASI)
        time.sleep(delay)
        started = time.monotonic()
        proc.close()
        assert time.monotonic() - started < 4
        deadline = time.monotonic() + 5
        while proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert proc.poll() is not None, f"the guest did not end after a stop at delay {delay}"


def test_wasm_script_survives_a_big_result_and_a_big_print(tmp_path: Path, engine: str) -> None:
    if engine == "local":
        pytest.skip("wasm only")
    (tmp_path / "big.txt").write_text("x" * 300_000 + "\n")
    loop = _on(tmp_path)
    res = _script(loop, "text = read_file(path='big.txt')\nprint(len(text) > 0)\nprint('y' * 500000)")
    assert res.ok, res.error
    assert res.ok and "the rest was dropped" in res.result


def test_the_wasm_stand_ins_run_a_batch_in_parallel_and_keep_order(tmp_path: Path, engine: str) -> None:
    if engine == "local":
        pytest.skip("wasm only")
    loop = _on(tmp_path)
    started = time.monotonic()
    res = _script(loop, (
        "import asyncio\nfrom concurrent.futures import ThreadPoolExecutor\n"
        "got = await asyncio.gather(*(asyncio.to_thread(run, cmd='sleep 1; echo ' + str(i)) for i in range(4)))\n"
        "print([g.splitlines()[0][:6] for g in got])\n"
        "with ThreadPoolExecutor(2) as pool:\n    print(list(pool.map(lambda x: x * 2, [1, 2, 3])))"
    ))
    assert res.ok, res.error
    assert "[2, 4, 6]" in res.result and time.monotonic() - started < 3.5


def test_wasm_sandbox_that_cannot_open_pipes_says_so(tmp_path: Path, monkeypatch, engine: str) -> None:
    if engine == "local":
        pytest.skip("wasm only")
    box = _wasi_box(tmp_path)
    monkeypatch.setattr(wasi, "stdio_blocker", lambda: "no named pipes here")
    loop = _loop(tmp_path, registry=_registry(tmp_path, runner=box))
    assert loop.set_code_mode(True) == "no named pipes here" and loop.code_mode is False


def test_the_packaged_build_runs_the_bootstrap_through_its_hidden_command(tmp_path: Path, engine: str) -> None:
    if engine == "wasi":
        pytest.skip("one run is enough")
    import os
    import sys

    import harness

    from harness.sandbox.runner import _script_env

    # the same bare environment the core gives a script (on windows it keeps SYSTEMROOT, without it sockets fail to load)
    env = {**_script_env(), "PYTHONPATH": str(Path(harness.__file__).resolve().parents[1]), "PATH": os.environ.get("PATH", "")}
    proc = subprocess.Popen([sys.executable, "-m", "harness", "codemode-worker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env, cwd=tmp_path)
    init = {"t": "init", "code": "print('from the worker')\nreturn 7", "tools": {}, "timeout": 20, "capture": 1000}
    # stdin stays open until the answer is read: the worker exits as soon as the core hangs up
    proc.stdin.write((json.dumps(init) + "\n").encode())
    proc.stdin.flush()
    frame = json.loads(proc.stdout.readline())
    proc.stdin.close()
    proc.wait(timeout=30)
    assert frame["t"] == "done" and frame["ok"] is True and frame["out"] == "from the worker\n" and frame["ret"] == "7"


def _docker_ready(image: str = "python:3.12-slim") -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0


@pytest.mark.skipif(not _docker_ready(), reason="needs docker and the python:3.12-slim image")
def test_strict_docker_the_script_sees_only_the_project_and_the_bridge(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "a.txt").write_text("inside\n")
    secret = tmp_path / "host-secret.txt"
    secret.write_text("outside")
    sandbox = DockerSandbox(project, image="python:3.12-slim", network="none")
    sandbox.start()
    try:
        loop = _loop(project, registry=_registry(project, runner=sandbox))
        assert loop.set_code_mode(True) == ""
        res = _script(loop, (
            "import os, socket\n"
            f"try:\n    open({str(secret)!r})\n    print('READ OUTSIDE')\nexcept OSError:\n    print('outside file: not found')\n"
            "print('bridge:', plain(read_file(path='a.txt')).strip())\n"
            "print('env:', sorted(os.environ))\n"
            "print('cwd:', os.getcwd())\n"
            "try:\n    socket.create_connection(('1.1.1.1', 80), timeout=2)\n    print('NET')\nexcept OSError:\n    print('no network')\n"
        ))
        assert res.ok, res.error
        assert "outside file: not found" in res.result and "READ OUTSIDE" not in res.result
        assert "bridge: inside" in res.result and "no network" in res.result and "cwd: /tmp" in res.result
        assert "HS_SCRIPT" in res.result and "HOME" not in res.result.split("env:")[1].splitlines()[0]
        # a timeout leaves nothing running in the container, not even a child the script started
        loop.registry.scripts.timeout_s = 1.0
        _script(loop, "import subprocess, time\nsubprocess.Popen(['sleep', '77'])\ntime.sleep(60)")
        time.sleep(0.5)
        scan = "import glob;print(sum(1 for p in glob.glob('/proc/[0-9]*/cmdline') if b'sleep\\x0077' in open(p,'rb').read()))"
        out = subprocess.run([sandbox.runtime, "exec", sandbox.container, "python3", "-c", scan], capture_output=True, text=True)
        assert out.stdout.strip() == "0"
    finally:
        sandbox.stop()
