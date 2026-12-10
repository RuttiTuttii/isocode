"""built-in sandbox: CPython compiled to WebAssembly, run under wasmtime. no docker, no admin rights, any OS.

The module sees exactly three directories (the task worktree, the python stdlib, site-packages), has no network,
no subprocess and no shell, and is stopped by a wall-clock timeout and a memory cap. Plan commands are not run by
a shell: a small interpreter handles `a && b` chains and a short list of commands (see SUPPORTED).
"""

from __future__ import annotations

import hashlib
import os
import shlex
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

from harness.sandbox import wasi_pip
from harness.sandbox.guard import ControlGuard
from harness.sandbox.types import ExecResult
from harness.sandbox.wasi_shell import BUILTINS, WORKSPACE, Result, Shell, ShellError

SUPPORTED = BUILTINS
# what the model is told, so it plans commands this sandbox can actually run
CAPABILITIES = (
    "commands run in a built-in python sandbox (CPython 3.12 in WebAssembly): no network, no git, no compilers, "
    "no native packages. a small shell understands ;, &&, ||, pipes, > >> < 2>&1, quotes, $VAR, globs and "
    "VAR=value prefixes. commands: " + ", ".join(BUILTINS) + ". `pip install` takes pure-python packages "
    "from PyPI (no numpy, pandas or other native code)."
)

_PYTEST_OFF = ("cacheprovider", "faulthandler", "logging")  # these need os.dup or /dev/null, absent in wasi
_BOOT = (
    "import os,sys,runpy\n"
    "cwd=os.environ.pop('HARNESS_CWD','/workspace'); os.chdir(cwd)\n"
    "a=sys.argv[1:]\n"
    "if not a: sys.exit(0)\n"
    "if a[0]=='-m':\n"
    "    sys.path.insert(0,cwd); sys.argv=[a[1]]+a[2:]; runpy.run_module(a[1], run_name='__main__', alter_sys=True)\n"
    "elif a[0]=='-c':\n"
    "    sys.path.insert(0,cwd); sys.argv=['-c']+a[2:]; exec(compile(a[1],'<string>','exec'),{'__name__':'__main__'})\n"
    "else:\n"
    "    sys.path.insert(0,os.path.dirname(os.path.abspath(a[0]))); sys.argv=a; runpy.run_path(a[0], run_name='__main__')\n"
)


def _home() -> Path:
    # HARNESS_HOME moves the whole ~/.harness folder (tests, locked down profiles), images and probes included
    from harness.gitprovision import harness_home

    return harness_home()


def asset_candidates() -> list[Path]:
    # explicit override, the bundle next to a frozen binary, then a per-user cache
    found: list[Path] = []
    if os.environ.get("HARNESS_WASI_DIR"):
        found.append(Path(os.environ["HARNESS_WASI_DIR"]))
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        found.append(Path(meipass) / "wasi")
    found.append(_home() / "wasi")
    found.append(Path(__file__).resolve().parents[3] / "build" / "wasi-assets")
    return found


def _complete(root: Path) -> bool:
    return (root / "python.wasm").is_file() and (root / "usr" / "local" / "lib").is_dir() and (root / "site").is_dir()


def find_assets() -> Path | None:
    return next((c for c in asset_candidates() if _complete(c)), None)


def wasi_available() -> bool:
    if find_assets() is None:
        return False
    try:
        import wasmtime  # noqa: F401
    except ImportError:
        return False
    return True


_ENGINES: dict[str, tuple[object, object]] = {}
_ENGINE_LOCK = threading.Lock()
# code mode scripts get an engine each (stopping one is a tick of its epoch and must not reach another script), the
# compiled module is serialized once and loaded into every new engine
_SERIALIZED: dict[str, bytes] = {}


def _engine_and_module(assets: Path):
    # compiling python.wasm takes about a second, once per process is enough
    import wasmtime

    key = str(assets)
    with _ENGINE_LOCK:
        if key not in _ENGINES:
            config = wasmtime.Config()
            config.epoch_interruption = True
            engine = wasmtime.Engine(config)
            _ENGINES[key] = (engine, wasmtime.Module.from_file(engine, str(assets / "python.wasm")))
        return _ENGINES[key]


def _script_engine_and_module(assets: Path):
    import wasmtime

    key = str(assets)
    with _ENGINE_LOCK:
        blob = _SERIALIZED.get(key)
    if blob is None:
        _, module = _engine_and_module(assets)
        blob = module.serialize()
        with _ENGINE_LOCK:
            _SERIALIZED[key] = blob
    config = wasmtime.Config()
    config.epoch_interruption = True
    engine = wasmtime.Engine(config)
    return engine, wasmtime.Module.deserialize(engine, blob)


def project_site(workdir: Path) -> Path:
    # packages from `pip install` live outside the project tree, one folder per project path, seen as /venv
    from harness.gitprovision import harness_home

    digest = hashlib.sha256(str(workdir.resolve()).encode("utf-8")).hexdigest()[:16]
    return harness_home() / "wasi-sites" / digest


# ---- code mode: a script in wasm with a json bridge over named pipes ---------------------------------------------


def stdio_blocker() -> str:
    # empty when scripts can run in the built-in sandbox on this machine, otherwise why not
    if os.name == "nt":
        return ("the built-in sandbox reaches a script through named pipes (mkfifo) and Windows has none here. "
                "use docker, or --mode direct")
    return ""


def stdio_available() -> bool:
    return not stdio_blocker() and wasi_available()


class _FifoWriter:
    # the core's end of the guest's stdin. opened read-write, so opening never waits for the guest; writes poll so a
    # dead guest cannot hold a thread forever, close() is what gives the guest its end of input
    def __init__(self, fd: int, alive):
        self._fd, self._alive, self._closed = fd, alive, False
        self._lock = threading.Lock()
        os.set_blocking(fd, False)

    def write(self, data: bytes) -> int:
        import select

        view = memoryview(data)
        while view and not self._closed:
            try:
                with self._lock:
                    if self._closed:
                        break
                    sent = os.write(self._fd, view)
                view = view[sent:]
            except BlockingIOError:
                if not self._alive():
                    raise OSError("the script process is gone") from None
                with self._lock:
                    if not self._closed:
                        select.select([], [self._fd], [], 0.1)
        if self._closed:
            raise OSError("the pipe is closed")
        return len(data)

    def flush(self) -> None:
        pass

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                try:
                    os.close(self._fd)
                except OSError:
                    pass


class _FifoReader:
    # the core's end of a guest output pipe, also read-write for the same reason. readline polls and returns b"" once
    # the guest is gone and everything it wrote has been read
    def __init__(self, fd: int, finished, tail=lambda: b""):
        self._fd, self._finished, self._tail, self._buf, self._closed = fd, finished, tail, b"", False
        self._tail_given = False
        # a closed fd number is reused by the next pipe, a reader that kept polling it would steal that pipe's bytes
        self._lock = threading.Lock()
        os.set_blocking(fd, False)

    def readline(self, limit: int = -1) -> bytes:
        import select

        while True:
            cut = self._buf.find(b"\n") + 1
            if cut or (limit > 0 and len(self._buf) >= limit):
                n = cut if cut and (limit <= 0 or cut <= limit) else limit
                line, self._buf = self._buf[:n], self._buf[n:]
                return line
            if self._closed:
                return b""
            try:
                with self._lock:
                    if self._closed:
                        return b""
                    chunk = os.read(self._fd, 65536) if select.select([self._fd], [], [], 0.1)[0] else None
            except (BlockingIOError, InterruptedError):
                chunk = None
            except OSError:
                return b""
            if chunk:
                self._buf += chunk
            elif chunk is None and self._finished():
                # the guest ended: one more look for data it wrote last, then what is left
                try:
                    with self._lock:
                        last = b"" if self._closed else os.read(self._fd, 65536)
                except OSError:
                    last = b""
                if last:
                    self._buf += last
                    continue
                if not self._tail_given:
                    self._tail_given = True
                    self._buf += self._tail()
                    continue
                rest, self._buf = self._buf, b""
                return rest

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                try:
                    os.close(self._fd)
                except OSError:
                    pass


class WasiStdioProcess:
    # one script in a wasm interpreter on its own thread. no preopened project: it sees the stdlib and three named
    # pipes, nothing else. same surface as runner.StdioProcess (stdin, stdout, stderr, poll, kill, close)
    def __init__(self, assets: Path, bootstrap: str, memory_mb: int):
        import wasmtime

        self._engine, module = _script_engine_and_module(assets)
        self._dir = Path(tempfile.mkdtemp(prefix="isocode-wasi-"))
        paths = {name: str(self._dir / name) for name in ("in", "out", "err")}
        self._done = threading.Event()
        self._stopping = False
        self._stdin_path = paths["in"]
        self._note = ""
        self.code: int | None = None
        try:
            for path in paths.values():
                os.mkfifo(path, 0o600)
            # the core opens its ends first, read-write: nothing here can wait for the guest, and when the guest opens
            # its own end later (its stdin for reading, its output for writing) a peer is already there
            fds = {name: os.open(path, os.O_RDWR | os.O_NONBLOCK) for name, path in paths.items()}
        except OSError:
            self._cleanup()
            raise
        self.stdin = _FifoWriter(fds["in"], lambda: not self._done.is_set())
        # a stopped script counts as finished at once: a guest asleep in a host call cannot be woken, and nobody should wait for it
        gone = lambda: self._done.is_set() or self._stopping  # noqa: E731
        self.stdout = _FifoReader(fds["out"], gone)
        self.stderr = _FifoReader(fds["err"], gone, lambda: self._note.encode("utf-8", errors="replace"))

        def guest() -> None:
            store = None
            try:
                linker = wasmtime.Linker(self._engine)  # type: ignore[arg-type]
                linker.define_wasi()
                store = wasmtime.Store(self._engine)  # type: ignore[arg-type]
                store.set_limits(memory_size=memory_mb * 1024 * 1024)
                # a stop is one tick of this engine, nothing else runs on it
                store.set_epoch_deadline(1)
                config = wasmtime.WasiConfig()
                config.argv = ["python", "-c", bootstrap]
                config.env = [("PYTHONHOME", "/usr/local"), ("PYTHONPATH", ""), ("PYTHONDONTWRITEBYTECODE", "1"),
                              ("PYTHONUTF8", "1"), ("HOME", "/nonexistent")]
                config.preopen_dir(str(assets / "usr" / "local"), "/usr/local")
                # these opens happen here, on the guest thread: the pipes already have the core's ends open
                config.stdin_file = paths["in"]
                config.stdout_file = paths["out"]
                config.stderr_file = paths["err"]
                store.set_wasi(config)
                instance = linker.instantiate(store, module)  # type: ignore[arg-type]
                instance.exports(store)["_start"](store)
                self.code = 0
            except wasmtime.ExitTrap as exc:
                self.code = exc.code
            except wasmtime.Trap as exc:
                self.code = 124 if "interrupt" in str(exc).lower() else 1
                self._note = f"[sandbox] {'stopped' if self.code == 124 else 'trap'}: {str(exc).splitlines()[0][:160]}\n"
            except Exception as exc:  # a wasmtime error (memory over the cap) or a bad pipe: the person gets the text
                self.code = 1
                self._note = f"[sandbox] {str(exc).splitlines()[0][:160]}\n"
            finally:
                self._done.set()

        self._thread = threading.Thread(target=guest, daemon=True, name="wasi-script")
        self._thread.start()

    def poll(self) -> int | None:
        return self.code if self._done.is_set() else None

    def kill(self) -> None:
        # a guest in a read host call is out of reach of an epoch tick, so its stdin gets an end of input; a guest
        # that has not opened the pipe yet would wait for a writer forever, so until it is done a short-lived writer
        # keeps showing up. the tick stops a script that computes
        self.stdin.close()
        if self._done.is_set() or self._stopping:
            return
        self._stopping = True
        self._engine.increment_epoch()  # type: ignore[attr-defined]

        def nudge() -> None:
            deadline = time.monotonic() + 10
            while not self._done.is_set() and time.monotonic() < deadline:
                try:
                    os.close(os.open(self._stdin_path, os.O_WRONLY | os.O_NONBLOCK))
                except OSError:
                    pass  # no reader yet (the guest has not got there), try again
                self._done.wait(0.05)
                if not self._done.is_set():
                    self._engine.increment_epoch()  # type: ignore[attr-defined]

        threading.Thread(target=nudge, daemon=True, name="wasi-script-stop").start()

    def _cleanup(self) -> None:
        shutil.rmtree(self._dir, ignore_errors=True)

    def close(self) -> None:
        self.kill()
        # a guest inside a long host call (time.sleep) cannot be interrupted: it is left to end on its own, the pipes and
        # the temp folder do not wait for it
        self._thread.join(timeout=1)
        for pipe in (self.stdout, self.stderr):
            pipe.close()
        self._cleanup()


class WasiSandbox:
    # cpython-in-wasm, same interface as the docker and local backends
    name = "wasi"
    capabilities = CAPABILITIES
    # set when auto picked this sandbox in place of docker, shown to the person once at the start of a chat
    note = ""

    def __init__(
        self,
        workdir: str | Path,
        assets: str | Path | None = None,
        memory_mb: int = 512,
        pip: bool = True,
        site: str | Path | None = None,
    ):
        self.workdir = Path(workdir).resolve()
        self.assets = Path(assets) if assets else None
        self.memory_mb = memory_mb
        self.pip_enabled = pip
        self.site = Path(site) if site else project_site(self.workdir)

    def start(self) -> None:
        if not self.workdir.is_dir():
            raise RuntimeError(f"workdir missing: {self.workdir}")
        self.assets = self.assets or find_assets()
        if self.assets is None or not _complete(self.assets):
            raise RuntimeError("built-in sandbox files not found (python.wasm); run scripts/fetch_wasi_assets.py or set HARNESS_WASI_DIR")
        try:
            import wasmtime  # noqa: F401
        except ImportError as exc:
            raise RuntimeError("the wasmtime package is not installed, the built-in sandbox cannot start") from exc
        _engine_and_module(self.assets)

    def stop(self) -> None:
        pass

    def stdio_blocker(self) -> str:
        return stdio_blocker()

    def spawn_stdio(self, bootstrap: str, wasm_bootstrap: str = "") -> WasiStdioProcess:
        # code mode: the script runs in wasm with no access to the project, every file goes through the bridge
        reason = stdio_blocker()
        if reason:
            raise RuntimeError(reason)
        assert self.assets is not None
        return WasiStdioProcess(self.assets, wasm_bootstrap or bootstrap, self.memory_mb)

    def exec(self, cmd: list[str] | str, timeout_s: float = 120.0) -> ExecResult:
        started = time.monotonic()
        label = shlex.join(cmd) if isinstance(cmd, list) else cmd
        shell = Shell(self.workdir, self._python, self._pip, started + timeout_s)
        # python in the guest sees the project read-write; the guard undoes changes to the files that steer isolation
        with ControlGuard(self.workdir) as guard:
            try:
                res = shell.run(label)
            except ShellError as exc:
                res = Result(2, "", f"sh: {exc}\n")
        return ExecResult(
            cmd=label,
            exit_code=124 if res.timed_out else res.code,
            stdout=res.out[-8000:],
            stderr=(res.err + guard.note())[-8000:],
            duration_ms=int((time.monotonic() - started) * 1000),
            timed_out=res.timed_out,
        )

    # ---- python and pip, called by the shell ---------------------------------------------------------

    def _python(self, args: list[str], stdin: str, shell: Shell, env: dict[str, str], timeout_s: float) -> Result:
        if args[:2] == ["-m", "pytest"]:
            present = " ".join(args)
            extra: list[str] = ["-s"] if "-s" not in args and "--capture" not in present else []
            for plugin in _PYTEST_OFF:
                if f"no:{plugin}" not in present:
                    extra += ["-p", f"no:{plugin}"]
            args = [*args, *extra]
        cwd = shell.sandbox_path(shell.cwd)
        # PYTHONPATH from the command is read relative to the current folder, like on a real shell
        user_path = [p if p.startswith("/") else f"{cwd}/{p}".rstrip("/.") for p in env.get("PYTHONPATH", "").split(":") if p]
        passed = {k: v for k, v in env.items() if k not in ("PYTHONHOME", "PYTHONPATH")}
        code, out, err, timed_out = self._run_wasm(
            args, max(0.5, timeout_s), cwd=cwd, stdin=stdin, extra_env=passed, path=user_path,
        )
        return Result(code, out, err, timed_out)

    def _pip(self, args: list[str], stdin: str, shell: Shell, env: dict[str, str], timeout_s: float) -> Result:
        sub, rest = (args[0], args[1:]) if args else ("help", [])
        builtin = (self.assets / "site") if self.assets else None
        sites = [(self.site, "project")] + ([(builtin, "built-in")] if builtin else [])
        if sub in ("list", "freeze"):
            found = wasi_pip.installed(*sites)
            rows = [
                f"{i.name}=={i.version}" if sub == "freeze" else f"{i.name:<28} {i.version:<12} {i.where}"
                for i in sorted(found.values(), key=lambda i: i.name.lower())
            ]
            return Result(0, "\n".join(rows) + "\n")
        if sub == "show":
            found = wasi_pip.installed(*sites)
            lines = []
            for name in rest:
                info = found.get(wasi_pip.canonicalize_name(name))
                if info is None:
                    return Result(1, "", f"WARNING: package not found: {name}\n")
                lines.append(f"Name: {info.name}\nVersion: {info.version}\nLocation: {'/venv' if info.where == 'project' else '/site'}")
            return Result(0, "\n---\n".join(lines) + "\n")
        if sub == "uninstall":
            found = wasi_pip.installed((self.site, "project"))
            out = ""
            for name in [a for a in rest if not a.startswith("-")]:
                info = found.get(wasi_pip.canonicalize_name(name))
                if info is None:
                    return Result(1, out, f"{name} is not installed in this project (packages that ship with the sandbox stay)\n")
                wasi_pip.remove(info, self.site)
                out += f"Successfully uninstalled {info.name}-{info.version}\n"
            return Result(0, out)
        if sub != "install":
            return Result(1, "", "pip: supported here: install, uninstall, list, freeze, show\n")
        if not self.pip_enabled:
            return Result(1, "", "pip install is switched off for the built-in sandbox (sandbox.wasi_pip: false)\n")
        reqs: list[str] = []
        upgrade = False
        i = 0
        while i < len(rest):
            a = rest[i]
            if a in ("-U", "--upgrade"):
                upgrade = True
            elif a in ("-r", "--requirement") and i + 1 < len(rest):
                try:
                    reqs += wasi_pip.read_requirements(shell.path(rest[i + 1]).read_text(encoding="utf-8"))
                except (ShellError, OSError, wasi_pip.PipError) as exc:
                    return Result(1, "", f"pip: {exc}\n")
                i += 1
            elif a in ("-e", "--editable"):
                return Result(1, "", "pip: editable installs are not supported here, add the folder to PYTHONPATH instead\n")
            elif a.startswith("-"):
                pass  # -q, --user, --no-cache-dir and the like change nothing here
            else:
                reqs.append(a)
            i += 1
        if not reqs:
            return Result(1, "", "pip: nothing to install\n")
        lines: list[str] = []
        try:
            new = wasi_pip.install(reqs, self.site, builtin, upgrade=upgrade, log=lines.append)
        except wasi_pip.PipError as exc:
            return Result(1, "\n".join(lines) + ("\n" if lines else ""), f"ERROR: {exc}\n")
        done = "Successfully installed " + " ".join(n.replace("==", "-") for n in new) if new else "Requirement already satisfied"
        return Result(0, "\n".join([*lines, done]) + "\n")

    # ---- the wasm interpreter ----------------------------------------------------------------------

    def _run_wasm(
        self,
        args: list[str],
        timeout_s: float,
        cwd: str = WORKSPACE,
        stdin: str = "",
        extra_env: dict[str, str] | None = None,
        path: list[str] | None = None,
    ) -> tuple[int, str, str, bool]:
        import wasmtime

        assert self.assets is not None
        engine, module = _engine_and_module(self.assets)
        self.site.mkdir(parents=True, exist_ok=True)
        files = {}
        for kind in ("out", "err", "in"):
            handle, files[kind] = tempfile.mkstemp(suffix=f".{kind}")
            os.close(handle)
        Path(files["in"]).write_text(stdin, encoding="utf-8")
        linker = wasmtime.Linker(engine)  # type: ignore[arg-type]
        linker.define_wasi()
        store = wasmtime.Store(engine)  # type: ignore[arg-type]
        store.set_limits(memory_size=self.memory_mb * 1024 * 1024)
        store.set_epoch_deadline(1)
        wasi = wasmtime.WasiConfig()
        wasi.argv = ["python", "-c", _BOOT, *args]
        env = {"HOME": WORKSPACE, **(extra_env or {})}
        env.update({
            "PYTHONHOME": "/usr/local", "PYTHONPATH": ":".join([*(path or []), "/venv", "/site"]),
            "PYTHONDONTWRITEBYTECODE": "1", "PYTHONUTF8": "1", "HARNESS_CWD": cwd,
        })
        wasi.env = list(env.items())
        wasi.preopen_dir(str(self.assets / "usr" / "local"), "/usr/local")
        wasi.preopen_dir(str(self.assets / "site"), "/site")
        wasi.preopen_dir(str(self.site), "/venv")
        wasi.preopen_dir(str(self.workdir), WORKSPACE)
        wasi.stdin_file = files["in"]
        wasi.stdout_file = files["out"]
        wasi.stderr_file = files["err"]
        store.set_wasi(wasi)
        timer = threading.Timer(timeout_s, engine.increment_epoch)  # type: ignore[attr-defined]
        timer.start()
        code, timed_out, note = 0, False, ""
        try:
            instance = linker.instantiate(store, module)  # type: ignore[arg-type]
            instance.exports(store)["_start"](store)
        except wasmtime.ExitTrap as exc:
            code = exc.code
        except wasmtime.Trap as exc:
            text = str(exc)
            timed_out = "interrupt" in text.lower()
            code = 124 if timed_out else 1
            note = f"[sandbox] {'timed out' if timed_out else 'trap'}: {text.splitlines()[0][:160]}\n"
        except wasmtime.WasmtimeError as exc:
            # memory over the cap surfaces as a plain error from wasmtime, not a trap
            code, note = 1, f"[sandbox] {str(exc).splitlines()[0][:160]}\n"
        finally:
            timer.cancel()
        try:
            stdout = Path(files["out"]).read_text(encoding="utf-8", errors="replace")
            stderr = Path(files["err"]).read_text(encoding="utf-8", errors="replace") + note
        finally:
            for name in files.values():
                Path(name).unlink(missing_ok=True)
        return code, stdout, stderr, timed_out
