"""code mode: one run_script tool, the model writes a python script that calls the other tools as functions.

the script never runs in the core. it runs in a separate interpreter started by the sandbox runner (inside the
session container for docker, a bare local process otherwise) and talks to the core over json lines on its
stdin and stdout. every tool call of the script goes back to the core and runs through the same Registry as a
direct call, so path checks, strict and direct mode, web policy and the rest apply unchanged. see docs/CODE_MODE.md.
"""

from __future__ import annotations

import json
import queue
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from harness.stream import redact
from harness.tools.registry import Param, Registry, Tool, ToolContext, ToolFailure

if TYPE_CHECKING:
    from harness.tools.loop import ChatLoop

DEFAULT_TIMEOUT_S = 120.0
DEFAULT_MAX_CALLS = 200
# tools a script cannot call, they stay normal tool calls of the model:
# - ask_user waits for the person, a script blocked on a form is a hung script and the person would not see why
# - agent_run starts whole model loops: the parallel limit and the token accounting belong to the model's own turn
# - run_script itself, scripts do not nest
SCRIPT_DENIED = ("ask_user", "agent_run", "run_script")
MAX_CODE_CHARS = 20_000
# printed text above this goes to the output store, the model gets a head, a tail and the ref
INLINE_MAX_CHARS = 6000
PREVIEW_HEAD = 2500
PREVIEW_TAIL = 1500
# what the script may collect in memory before the rest is dropped
CAPTURE_MAX_CHARS = 400_000
# one frame from the script and one result back, bigger ones are refused
MAX_FRAME_BYTES = 16 * 1024 * 1024
MAX_RESULT_CHARS = 2_000_000
# tool calls of one script that run at once in the core
BRIDGE_THREADS = 8
# the core kills the process this long after the script's own watchdog should have fired
KILL_GRACE_S = 3.0
PARAM_DOC_MAX = 40
LINE_DOC_MAX = 110
_JSON_TO_PY = {"string": "str", "integer": "int", "boolean": "bool", "array": "list", "object": "dict"}

CODE_HINT = """- code mode is on: for work with files, commands, git, the web or mcp, write a short python script and pass it to run_script.
  the script calls the tools as functions (the list is in the description of run_script), with loops, filters and
  threads or asyncio for parallel calls. use it when a task needs several tool calls or when you only need a digest of big results.
- only what the script prints or returns reaches you: print the lines you need, never whole files. a failed tool raises ToolError inside the script.
- ask_user and agent_run stay normal tool calls. limits per script: {timeout:g} s, {calls} tool calls, long output goes to out#N.
"""

# runs inside the sandbox as python -I -c. stdin and stdout of the process are the bridge and are detached from the
# script, which sees /dev/null there and a capture buffer as sys.stdout and sys.stderr
BOOTSTRAP = r"""
import sys, os, json, threading, ast, asyncio, re, time, traceback, concurrent.futures
_rpc = os.fdopen(os.dup(1), "w", encoding="utf-8")
_inp = os.fdopen(os.dup(0), "r", encoding="utf-8")
_nul = os.open(os.devnull, os.O_RDWR)
os.dup2(_nul, 0)
os.dup2(_nul, 1)
_wlock = threading.Lock()
_init = json.loads(_inp.readline())
_LIMIT = _init["capture"]


class _Capture:
    def __init__(self):
        self.parts, self.size, self.cut, self.lock = [], 0, False, threading.Lock()

    def write(self, text):
        with self.lock:
            room = _LIMIT - self.size
            if room <= 0:
                self.cut = True
            else:
                if len(text) > room:
                    text, self.cut = text[:room], True
                self.parts.append(text)
                self.size += len(text)
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False

    def text(self):
        return "".join(self.parts)


_cap = _Capture()
sys.stdout = sys.stderr = _cap


def _send(obj):
    line = json.dumps(obj, default=str)
    with _wlock:
        _rpc.write(line + "\n")
        _rpc.flush()


class ToolError(Exception):
    pass


_pending, _seq, _slock = {}, [0], threading.Lock()


def _call(name, args):
    with _slock:
        _seq[0] += 1
        i = _seq[0]
        slot = [threading.Event(), None]
        _pending[i] = slot
    _send({"t": "call", "id": i, "tool": name, "args": args})
    slot[0].wait()
    reply = slot[1]
    if not reply["ok"]:
        raise ToolError(reply["value"])
    return reply["value"]


def _reader():
    for line in _inp:
        msg = json.loads(line)
        if msg.get("t") == "res":
            slot = _pending.pop(msg["id"], None)
            if slot is not None:
                slot[1] = msg
                slot[0].set()
    # the core closed the pipe: nobody is left to answer
    os._exit(3)


def _make(name, params):
    def fn(*args, **kwargs):
        if len(args) > len(params):
            raise TypeError(name + "() takes at most " + str(len(params)) + " positional arguments")
        merged = dict(zip(params, args))
        for key in kwargs:
            if key in merged:
                raise TypeError(name + "() got multiple values for " + key)
        merged.update(kwargs)
        return _call(name, merged)
    fn.__name__ = name
    return fn


def output(ref):
    return _call("__output__", {"ref": ref})


_ROW = re.compile(r"^\d+:[0-9a-f]{3}  ", re.M)


def plain(text):
    # read_file and read_output rows look like "12:a3f  text": this gives the bare text back
    lines = text.split("\n")
    if lines and re.match(r"^\S+ \(\d+ lines\)$", lines[0]):
        lines = lines[1:]
    return _ROW.sub("", "\n".join(lines))


def pmap(fn, items, workers=8):
    # fn over items in threads, results in the order of items, the first error is raised
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, int(workers))) as pool:
        return list(pool.map(fn, items))


_scope = {"__name__": "__main__", "ToolError": ToolError, "output": output, "plain": plain, "pmap": pmap,
          "asyncio": asyncio, "json": json, "re": re}
for _name, _params in _init["tools"].items():
    _scope[_name] = _make(_name, _params)


_once = threading.Lock()


def _finish(ok, ret, error):
    # the watchdog and the main thread can both get here, only the first one reports
    if not _once.acquire(blocking=False):
        time.sleep(60)
    _send({"t": "done", "ok": ok, "out": _cap.text(), "cut": _cap.cut, "ret": ret, "error": error})
    os._exit(0)


def _watchdog():
    time.sleep(_init["timeout"])
    _finish(False, None, "timed out after %g s, the script was stopped" % _init["timeout"])


def _show(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=str, ensure_ascii=False)
    except Exception:
        return repr(value)


threading.Thread(target=_reader, daemon=True).start()
threading.Thread(target=_watchdog, daemon=True).start()
try:
    tree = ast.parse(_init["code"], "<script>", "exec")
    body = tree.body or [ast.Pass()]
    fn = ast.AsyncFunctionDef(
        name="__script__",
        args=ast.arguments(posonlyargs=[], args=[], kwonlyargs=[], kw_defaults=[], defaults=[]),
        body=body, decorator_list=[], returns=None, type_params=[],
    )
    module = ast.Module(body=[fn], type_ignores=[])
    ast.fix_missing_locations(module)
    exec(compile(module, "<script>", "exec"), _scope)
    result = asyncio.run(_scope["__script__"]())
except SystemExit:
    _finish(True, None, "")
except BaseException:
    _finish(False, None, traceback.format_exc()[-3000:])
_finish(True, _show(result), "")
"""


# the same contract for the built-in wasm sandbox: cpython-in-wasm has no threads, no dup2 and no asyncio loop, so this
# variant is single threaded. a tool call sends its request and blocks on stdin for the answer; asyncio, concurrent.futures
# and pmap are small stand-ins that send every request of a batch first (the core runs them in parallel) and collect after.
# the clock is checked at every tool call (partial output survives a timeout), the host also interrupts the guest
BOOTSTRAP_WASI = r"""
import sys, os, json, ast, re, time, traceback, types
_rpc, _inp = sys.__stdout__, sys.__stdin__
_init = json.loads(_inp.readline())
_LIMIT = _init["capture"]
_deadline = time.monotonic() + _init["timeout"]


class _Capture:
    def __init__(self):
        self.parts, self.size, self.cut = [], 0, False

    def write(self, text):
        room = _LIMIT - self.size
        if room <= 0:
            self.cut = True
        else:
            if len(text) > room:
                text, self.cut = text[:room], True
            self.parts.append(text)
            self.size += len(text)
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False

    def text(self):
        return "".join(self.parts)


_cap = _Capture()
sys.stdout = sys.stderr = _cap


def _send(obj):
    _rpc.write(json.dumps(obj, default=str) + "\n")
    _rpc.flush()


class ToolError(Exception):
    pass


def _finish(ok, ret, error):
    _send({"t": "done", "ok": ok, "out": _cap.text(), "cut": _cap.cut, "ret": ret, "error": error})
    os._exit(0)


_seq, _replies = [0], {}


def _post(name, args):
    if time.monotonic() > _deadline:
        _finish(False, None, "timed out after %g s, the script was stopped" % _init["timeout"])
    _seq[0] += 1
    _send({"t": "call", "id": _seq[0], "tool": name, "args": args})
    return _seq[0]


def _await(i):
    while i not in _replies:
        line = _inp.readline()
        if not line:
            _finish(False, None, "the core closed the bridge, the script was stopped")
        msg = json.loads(line)
        if msg.get("t") == "res":
            _replies[msg["id"]] = msg
    reply = _replies.pop(i)
    if not reply["ok"]:
        raise ToolError(reply["value"])
    return reply["value"]


def _make(name, params):
    def post(*args, **kwargs):
        if len(args) > len(params):
            raise TypeError(name + "() takes at most " + str(len(params)) + " positional arguments")
        merged = dict(zip(params, args))
        for key in kwargs:
            if key in merged:
                raise TypeError(name + "() got multiple values for " + key)
        merged.update(kwargs)
        return _post(name, merged)

    def fn(*args, **kwargs):
        return _await(post(*args, **kwargs))
    fn.__name__ = name
    fn._post = post
    return fn


def output(ref):
    return _await(_post("__output__", {"ref": ref}))


_ROW = re.compile(r"^\d+:[0-9a-f]{3}  ", re.M)


def plain(text):
    # read_file and read_output rows look like "12:a3f  text": this gives the bare text back
    lines = text.split("\n")
    if lines and re.match(r"^\S+ \(\d+ lines\)$", lines[0]):
        lines = lines[1:]
    return _ROW.sub("", "\n".join(lines))


def pmap(fn, items, workers=8):
    # a tool function over items: every request goes out first, so the core runs them in parallel. anything else runs in a row
    items = list(items)
    if hasattr(fn, "_post"):
        return [_await(i) for i in [fn._post(x) for x in items]]
    return [fn(x) for x in items]


@types.coroutine
def _yield():
    yield


def _drive(coro):
    try:
        while True:
            coro.send(None)
    except StopIteration as stop:
        return stop.value


async def _to_thread(fn, *args, **kwargs):
    if hasattr(fn, "_post"):
        i = fn._post(*args, **kwargs)
        await _yield()
        return _await(i)
    return fn(*args, **kwargs)


async def _gather(*aws, return_exceptions=False):
    async def wrap(aw):
        return await aw
    live = {i: (aw if hasattr(aw, "send") else wrap(aw)) for i, aw in enumerate(aws)}
    results = [None] * len(aws)
    while live:
        for i in list(live):
            try:
                live[i].send(None)
            except StopIteration as stop:
                results[i] = stop.value
                del live[i]
            except BaseException as exc:
                if not return_exceptions:
                    raise
                results[i] = exc
                del live[i]
        if live:
            await _yield()
    return results


async def _sleep(seconds, result=None):
    time.sleep(seconds)
    await _yield()
    return result


_aio = types.ModuleType("asyncio")
_aio.run, _aio.gather, _aio.sleep, _aio.to_thread = _drive, _gather, _sleep, _to_thread
sys.modules["asyncio"] = _aio


class _Done:
    def __init__(self, value=None, error=None):
        self._value, self._error = value, error

    def result(self, timeout=None):
        if self._error is not None:
            raise self._error
        return self._value

    def exception(self, timeout=None):
        return self._error

    def done(self):
        return True


class _Pool:
    def __init__(self, max_workers=None, **kwargs):
        pass

    def submit(self, fn, *args, **kwargs):
        try:
            return _Done(fn(*args, **kwargs))
        except Exception as exc:
            return _Done(error=exc)

    def map(self, fn, *iterables, timeout=None):
        return [fn(*args) for args in zip(*iterables)]

    def shutdown(self, wait=True, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


_cf = types.ModuleType("concurrent.futures")
_cf.ThreadPoolExecutor = _Pool
_cf.as_completed = lambda futures, timeout=None: iter(list(futures))
sys.modules["concurrent.futures"] = _cf
sys.modules["concurrent"] = types.ModuleType("concurrent")
sys.modules["concurrent"].futures = _cf


def _show(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=str, ensure_ascii=False)
    except Exception:
        return repr(value)


_scope = {"__name__": "__main__", "ToolError": ToolError, "output": output, "plain": plain, "pmap": pmap,
          "asyncio": _aio, "json": json, "re": re}
for _name, _params in _init["tools"].items():
    _scope[_name] = _make(_name, _params)
try:
    tree = ast.parse(_init["code"], "<script>", "exec")
    body = tree.body or [ast.Pass()]
    fn = ast.AsyncFunctionDef(
        name="__script__",
        args=ast.arguments(posonlyargs=[], args=[], kwonlyargs=[], kw_defaults=[], defaults=[]),
        body=body, decorator_list=[], returns=None, type_params=[],
    )
    module = ast.Module(body=[fn], type_ignores=[])
    ast.fix_missing_locations(module)
    exec(compile(module, "<script>", "exec"), _scope)
    result = _drive(_scope["__script__"]())
except SystemExit:
    _finish(True, None, "")
except BaseException:
    _finish(False, None, traceback.format_exc()[-3000:])
_finish(True, _show(result), "")
"""


def run_worker() -> int:
    # the hidden `harness codemode-worker` command of a packaged build: there is no python to start, so the harness
    # itself becomes the script process. stdin and stdout are the bridge, exactly as with `python -I -c`
    exec(compile(BOOTSTRAP, "<codemode>", "exec"), {"__name__": "__main__"})
    return 0


class ScriptError(RuntimeError):
    pass


def code_mode_blocker(runner: Any) -> str:
    # empty when scripts can run on this sandbox, otherwise the reason in words for the person
    if runner is None:
        return "code mode needs a command runner, and this chat has none"
    if not hasattr(runner, "spawn_stdio"):
        return (
            f"code mode is not available on the {getattr(runner, 'name', 'this')} sandbox: it cannot keep an interactive channel "
            "to a script open. use docker or podman, or --mode direct"
        )
    # a sandbox that has the method can still be unable to use it on this machine (the wasm one on Windows)
    why = getattr(runner, "stdio_blocker", None)
    return why() if callable(why) else ""


def cheat_sheet(registry: Registry, skip: tuple[str, ...] = SCRIPT_DENIED) -> str:
    # one line per tool, built from the same specs native calling uses: name(params) and the first sentence of the doc
    lines = []
    for spec in registry.specs():
        if spec.name in skip or not spec.name.isidentifier():
            continue
        props = spec.parameters.get("properties", {})
        required = set(spec.parameters.get("required", []))
        params = ", ".join(f"{k}{'' if k in required else '?'}: {_JSON_TO_PY.get(p.get('type', ''), 'any')}" for k, p in props.items())
        notes = "; ".join(f"{k}: {p['description']}" for k, p in props.items()
                          if p.get("description") and len(p["description"]) <= PARAM_DOC_MAX)
        doc = re.split(r"(?<=[.!?])\s", " ".join(spec.description.split()), maxsplit=1)[0]
        if len(doc) > LINE_DOC_MAX:
            doc = doc[:LINE_DOC_MAX - 3].rstrip() + "..."
        lines.append(f"{spec.name}({params})  {doc}" + (f" [{notes}]" if notes else ""))
    return "\n".join(lines)


def describe(registry: Registry, timeout_s: float, max_calls: int) -> str:
    # the whole description of run_script: how it works and the function list, this is what the model reads
    return (
        "run a short python script (python 3, standard library only). it calls the tools below as functions with keyword "
        "or positional args. the script runs in an empty sandbox: open, os, pathlib and subprocess see no project files, "
        "reach the project only through these functions. every function returns ONE string (glob, grep and list_dir give "
        "one entry per line, use .splitlines()), and raises ToolError when the tool fails. run returns a stub that starts "
        "with out#N, pass it or out#N to read_output. you get what the "
        "script prints plus its return value, so print digests, not whole files. loops, filters, threads and asyncio work "
        "(top-level await and return are allowed; parallel: asyncio.gather(asyncio.to_thread(f, ...)) or pmap(f, items)). "
        f"limits: {timeout_s:g} s, {max_calls} tool calls, output over {INLINE_MAX_CHARS} chars goes to out#N. "
        "helpers: output(ref) full text of out#N, plain(text) strips the N:hash prefixes of read_file rows. functions:\n"
        + cheat_sheet(registry)
    )


class ScriptHub:
    # owns the scripts of one chat: ids, limits, the bridge to the tools and the tool entry itself
    def __init__(self, timeout_s: float = DEFAULT_TIMEOUT_S, max_calls: int = DEFAULT_MAX_CALLS) -> None:
        self.loop: ChatLoop | None = None
        self.timeout_s = timeout_s
        self.max_calls = max_calls
        self._seq = 0
        self._lock = threading.Lock()

    def prompt_hint(self) -> str:
        return CODE_HINT.format(timeout=self.timeout_s, calls=self.max_calls)

    def install(self, registry: Registry) -> None:
        # run_script joins the tools only while code mode is on, with a cheat sheet of the tools as they are now
        registry.remove("run_script")
        registry.add(Tool(
            "run_script", describe(registry, self.timeout_s, self.max_calls),
            {"code": Param(str, "python source of the script")},
            lambda ctx, args: self.run(ctx, args),
        ))

    def uninstall(self, registry: Registry) -> None:
        registry.remove("run_script")

    def _next_id(self) -> str:
        with self._lock:
            self._seq += 1
            return f"s{self._seq}"

    def _output_text(self, ctx: ToolContext, ref: str) -> str:
        # the whole text of a stored output, for scripts that need to filter it themselves
        entry = ctx.store.get(str(ref))
        return "\n".join(redact(line) for line in entry.lines)

    def run(self, ctx: ToolContext, args: dict[str, Any]) -> str:
        loop = self.loop
        if loop is None:
            raise ToolFailure("run_script is not bound to a chat loop")
        code = str(args["code"])
        if not code.strip():
            raise ToolFailure("code must not be empty")
        if len(code) > MAX_CODE_CHARS:
            raise ToolFailure(f"script is {len(code)} chars, the limit is {MAX_CODE_CHARS}: split it")
        reason = code_mode_blocker(ctx.runner)
        if reason:
            raise ToolFailure(reason)
        script_id = self._next_id()
        registry = loop.registry
        tools = {}
        for spec in registry.specs():
            if spec.name not in SCRIPT_DENIED and spec.name.isidentifier():
                tools[spec.name] = list(spec.parameters.get("properties", {}))
        loop._notify("script_started", {
            "script_id": script_id, "code": redact(code), "tools": len(tools),
            "timeout_s": self.timeout_s, "max_calls": self.max_calls,
        })
        started = time.monotonic()
        try:
            outcome = self._execute(ctx, loop, script_id, code, tools)
        except Exception as exc:  # a bug in the bridge must still close the block and tell the model
            outcome = {"done": None, "error": f"code mode failed: {type(exc).__name__}: {exc}", "calls": 0, "refused": 0}
        seconds = round(time.monotonic() - started, 1)
        text, ok, error = self._shape(ctx, outcome, script_id, seconds)
        loop._notify("script_finished", {
            "script_id": script_id, "ok": ok, "tool_calls": outcome["calls"], "seconds": seconds,
            "error": redact(error)[:300], "summary": " ".join(redact(text).split())[:200],
        })
        if not ok:
            raise ToolFailure(text)
        return text

    def _execute(self, ctx: ToolContext, loop: ChatLoop, script_id: str, code: str, tools: dict[str, list[str]]) -> dict[str, Any]:
        # returns {"done": frame or None, "error": why it ended without a frame, "calls": n, "refused": n}
        outcome: dict[str, Any] = {"done": None, "error": "", "calls": 0, "refused": 0}
        try:
            proc = ctx.runner.spawn_stdio(BOOTSTRAP, BOOTSTRAP_WASI)  # type: ignore[union-attr]
        except (RuntimeError, OSError) as exc:
            outcome["error"] = f"could not start the script process: {exc}"
            return outcome
        frames: queue.Queue[bytes | None] = queue.Queue()
        stderr_tail: deque[str] = deque(maxlen=40)

        def read_stdout() -> None:
            try:
                while True:
                    line = proc.stdout.readline(MAX_FRAME_BYTES + 1)
                    if not line:
                        break
                    frames.put(line)
            except (OSError, ValueError):
                pass
            frames.put(None)

        def read_stderr() -> None:
            try:
                for line in iter(proc.stderr.readline, b""):
                    stderr_tail.append(line.decode("utf-8", errors="replace"))
            except (OSError, ValueError):
                pass

        for target in (read_stdout, read_stderr):
            threading.Thread(target=target, daemon=True).start()
        write_lock = threading.Lock()

        def send(obj: dict[str, Any]) -> None:
            data = (json.dumps(obj, default=str) + "\n").encode("utf-8")
            with write_lock:
                try:
                    proc.stdin.write(data)
                    proc.stdin.flush()
                except (OSError, ValueError):
                    pass

        pool = ThreadPoolExecutor(max_workers=BRIDGE_THREADS)

        def serve(msg: dict[str, Any]) -> None:
            # one tool call of the script, through the loop so the events and the registry checks are the usual ones
            name, call_args = str(msg.get("tool", "")), msg.get("args")
            if name == "__output__":
                try:
                    ok, value = True, self._output_text(ctx, str((call_args or {}).get("ref", "")))
                except (KeyError, ValueError) as exc:
                    ok, value = False, str(exc.args[0] if exc.args else exc)
            elif name not in tools:
                ok, value = False, f"{name} cannot be called from a script"
            elif not isinstance(call_args, dict):
                ok, value = False, "arguments must be a dict"
            else:
                ok, value = loop.observed_call(name, call_args, {"script_id": script_id})
            if len(value) > MAX_RESULT_CHARS:
                value = value[:MAX_RESULT_CHARS] + f"\n[cut at {MAX_RESULT_CHARS} chars]"
            send({"t": "res", "id": msg.get("id"), "ok": ok, "value": value})

        try:
            send({"t": "init", "code": code, "tools": tools, "timeout": self.timeout_s, "capture": CAPTURE_MAX_CHARS})
            deadline = time.monotonic() + self.timeout_s + KILL_GRACE_S
            while True:
                if loop.cancel is not None and loop.cancel.is_set():
                    outcome["error"] = "stopped by the person, the script was killed"
                    break
                if time.monotonic() > deadline:
                    outcome["error"] = f"timed out after {self.timeout_s:g} s, the script was killed and its output is lost"
                    break
                try:
                    raw = frames.get(timeout=0.1)
                except queue.Empty:
                    continue
                if raw is None:
                    tail = "".join(stderr_tail).strip()[-800:]
                    outcome["error"] = "the script process ended without a result" + (f": {redact(tail)}" if tail else "")
                    break
                if len(raw) > MAX_FRAME_BYTES:
                    outcome["error"] = "the script sent a message over the size limit and was killed"
                    break
                try:
                    msg = json.loads(raw)
                    kind = msg["t"]
                except (ValueError, KeyError, TypeError):
                    outcome["error"] = "the script process sent a broken message and was killed"
                    break
                if kind == "done":
                    outcome["done"] = msg
                    break
                if kind != "call":
                    continue
                if outcome["calls"] >= self.max_calls:
                    outcome["refused"] += 1
                    send({"t": "res", "id": msg.get("id"), "ok": False,
                          "value": f"tool call limit reached ({self.max_calls} per script), stop calling tools"})
                    continue
                outcome["calls"] += 1
                pool.submit(serve, msg)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
            proc.close()
        return outcome

    def _shape(self, ctx: ToolContext, outcome: dict[str, Any], script_id: str, seconds: float) -> tuple[str, bool, str]:
        # what the model reads: prints, the return value, the error, a footer; long text goes to the output store
        frame = outcome["done"]
        if frame is None:
            error = outcome["error"]
            body, ok = f"[error] {error}", False
        else:
            out = str(frame.get("out", ""))
            if frame.get("cut"):
                out += f"\n[output over {CAPTURE_MAX_CHARS} chars, the rest was dropped]"
            if frame.get("ret") is not None:
                out += ("" if not out or out.endswith("\n") else "\n") + f"[return] {frame['ret']}"
            error = str(frame.get("error", ""))
            ok = bool(frame.get("ok")) and not error
            if error:
                out += ("" if not out or out.endswith("\n") else "\n") + f"[error]\n{error}"
            body = out
        body = redact(body)
        if len(body) > INLINE_MAX_CHARS:
            entry = ctx.store.put(f"script {script_id}", body, exit_code=0 if ok else 1, duration_ms=int(seconds * 1000))
            omitted = len(body) - PREVIEW_HEAD - PREVIEW_TAIL
            body = (f"{body[:PREVIEW_HEAD]}\n[... {omitted} chars omitted, {entry.id} holds all {len(body)}: "
                    f"read_output(ref, lines|tail|grep) or output('{entry.id}') in a script ...]\n{body[-PREVIEW_TAIL:]}")
        notes = []
        if outcome["refused"]:
            notes.append(f"{outcome['refused']} calls refused over the limit of {self.max_calls}")
        footer = f"[script {script_id}: {outcome['calls']} tool calls, {seconds} s" + ("".join(f", {n}" for n in notes)) + "]"
        return (body + "\n" if body.strip() else "") + footer, ok, error or (outcome["error"] if frame is None else "")


def register_codemode(registry: Registry, timeout_s: float = DEFAULT_TIMEOUT_S, max_calls: int = DEFAULT_MAX_CALLS) -> ScriptHub:
    # the hub is bound now, run_script itself is added by ChatLoop.set_code_mode, so a chat without code mode sees nothing new
    hub = ScriptHub(timeout_s, max_calls)
    registry.scripts = hub
    return hub
