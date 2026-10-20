"""built-in sandbox: CPython compiled to WebAssembly, run under wasmtime. no docker, no admin rights, any OS.

The module sees exactly three directories (the task worktree, the python stdlib, site-packages), has no network,
no subprocess and no shell, and is stopped by a wall-clock timeout and a memory cap. Plan commands are not run by
a shell: a small interpreter handles `a && b` chains and a short list of commands (see SUPPORTED).
"""

from __future__ import annotations

import os
import shlex
import sys
import tempfile
import threading
import time
from pathlib import Path

from harness.sandbox.types import ExecResult

SUPPORTED = ("python", "python3", "pytest", "test", "ls", "cat", "echo", "true", "false")
# what the model is told, so it plans commands this sandbox can actually run
CAPABILITIES = (
    "verification commands run in a built-in python-only sandbox (no shell, no network, no git): "
    "allowed are `python` / `python3` (script, -m module, -c code), `pytest`, `test -f|-d|-e PATH`, "
    "`ls`, `cat`, `echo`, `true`, `false`, chained only with &&. pure-python packages only."
)

_PYTEST_OFF = ("cacheprovider", "faulthandler", "logging")  # these need os.dup or /dev/null, absent in wasi
_BOOT = (
    "import os,sys,runpy\n"
    "os.chdir('/workspace'); sys.path.insert(0,'/workspace')\n"
    "a=sys.argv[1:]\n"
    "if not a: sys.exit(0)\n"
    "if a[0]=='-m':\n"
    "    sys.argv=[a[1]]+a[2:]; runpy.run_module(a[1], run_name='__main__', alter_sys=True)\n"
    "elif a[0]=='-c':\n"
    "    sys.argv=['-c']+a[2:]; exec(compile(a[1],'<string>','exec'),{'__name__':'__main__'})\n"
    "else:\n"
    "    sys.argv=a; runpy.run_path(a[0], run_name='__main__')\n"
)


def asset_candidates() -> list[Path]:
    # explicit override, the bundle next to a frozen binary, then a per-user cache
    found: list[Path] = []
    if os.environ.get("HARNESS_WASI_DIR"):
        found.append(Path(os.environ["HARNESS_WASI_DIR"]))
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        found.append(Path(meipass) / "wasi")
    found.append(Path.home() / ".harness" / "wasi")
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


class WasiSandbox:
    # cpython-in-wasm, same interface as the docker and local backends
    name = "wasi"
    capabilities = CAPABILITIES

    def __init__(self, workdir: str | Path, assets: str | Path | None = None, memory_mb: int = 512):
        self.workdir = Path(workdir).resolve()
        self.assets = Path(assets) if assets else None
        self.memory_mb = memory_mb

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

    # ---- shell-less command interpreter ------------------------------------------------------------

    def exec(self, cmd: list[str] | str, timeout_s: float = 120.0) -> ExecResult:
        started = time.monotonic()
        label = shlex.join(cmd) if isinstance(cmd, list) else cmd
        try:
            chain = [list(cmd)] if isinstance(cmd, list) else self._split_chain(cmd)
        except ValueError as exc:
            return ExecResult(cmd=label, exit_code=2, stderr=f"{exc}\n(built-in sandbox, supported: {', '.join(SUPPORTED)})")
        out_parts: list[str] = []
        err_parts: list[str] = []
        code = 0
        timed_out = False
        for argv in chain:
            code, out, err, timed_out = self._run_one(argv, max(1.0, timeout_s - (time.monotonic() - started)))
            out_parts.append(out)
            err_parts.append(err)
            if code != 0:
                break  # `&&` semantics
        return ExecResult(
            cmd=label,
            exit_code=code,
            stdout="".join(out_parts)[-8000:],
            stderr="".join(err_parts)[-8000:],
            duration_ms=int((time.monotonic() - started) * 1000),
            timed_out=timed_out,
        )

    @staticmethod
    def _split_chain(command: str) -> list[list[str]]:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        chain: list[list[str]] = [[]]
        for token in lexer:
            if token == "&&":
                chain.append([])
            elif token and all(ch in "();<>|&" for ch in token):
                raise ValueError(f"unsupported shell operator {token!r}, only && is understood")
            else:
                chain[-1].append(token)
        if any(not part for part in chain):
            raise ValueError("empty command in chain")
        return chain

    def _inside(self, raw: str) -> Path:
        target = (self.workdir / raw).resolve()
        if target != self.workdir and self.workdir not in target.parents:
            raise ValueError(f"path outside the project: {raw}")
        return target

    def _run_one(self, argv: list[str], timeout_s: float) -> tuple[int, str, str, bool]:
        name, args = argv[0], argv[1:]
        try:
            if name in ("python", "python3"):
                return self._python(args, timeout_s)
            if name == "pytest":
                return self._python(["-m", "pytest", *args], timeout_s)
            if name == "true":
                return 0, "", "", False
            if name == "false":
                return 1, "", "", False
            if name == "echo":
                return 0, " ".join(args) + "\n", "", False
            if name == "test":
                return self._test(args)
            if name == "ls":
                return self._ls(args)
            if name == "cat":
                return self._cat(args)
        except ValueError as exc:
            return 1, "", f"{name}: {exc}\n", False
        return 127, "", f"{name}: not available in the built-in sandbox (supported: {', '.join(SUPPORTED)})\n", False

    def _test(self, args: list[str]) -> tuple[int, str, str, bool]:
        if len(args) != 2 or args[0] not in ("-f", "-d", "-e"):
            raise ValueError("usage: test -f|-d|-e PATH")
        path = self._inside(args[1])
        ok = {"-f": path.is_file, "-d": path.is_dir, "-e": path.exists}[args[0]]()
        return (0 if ok else 1), "", "", False

    def _ls(self, args: list[str]) -> tuple[int, str, str, bool]:
        paths = [a for a in args if not a.startswith("-")] or ["."]
        lines: list[str] = []
        for raw in paths:
            path = self._inside(raw)
            if not path.exists():
                return 2, "", f"ls: {raw}: No such file or directory\n", False
            lines += sorted(p.name for p in path.iterdir()) if path.is_dir() else [path.name]
        return 0, "\n".join(lines) + ("\n" if lines else ""), "", False

    def _cat(self, args: list[str]) -> tuple[int, str, str, bool]:
        if not args:
            raise ValueError("usage: cat FILE...")
        text = ""
        for raw in args:
            path = self._inside(raw)
            if not path.is_file():
                return 1, text, f"cat: {raw}: No such file\n", False
            text += path.read_text(encoding="utf-8", errors="replace")
        return 0, text, "", False

    # ---- the wasm interpreter ----------------------------------------------------------------------

    def _python(self, args: list[str], timeout_s: float) -> tuple[int, str, str, bool]:
        if args[:2] == ["-m", "pytest"]:
            present = " ".join(args)
            extra: list[str] = ["-s"] if "-s" not in args and "--capture" not in present else []
            for plugin in _PYTEST_OFF:
                if f"no:{plugin}" not in present:
                    extra += ["-p", f"no:{plugin}"]
            args = [*args, *extra]
        return self._run_wasm(args, timeout_s)

    def _run_wasm(self, args: list[str], timeout_s: float) -> tuple[int, str, str, bool]:
        import wasmtime

        assert self.assets is not None
        engine, module = _engine_and_module(self.assets)
        out = tempfile.NamedTemporaryFile(delete=False, suffix=".out")
        err = tempfile.NamedTemporaryFile(delete=False, suffix=".err")
        out.close()
        err.close()
        linker = wasmtime.Linker(engine)  # type: ignore[arg-type]
        linker.define_wasi()
        store = wasmtime.Store(engine)  # type: ignore[arg-type]
        store.set_limits(memory_size=self.memory_mb * 1024 * 1024)
        store.set_epoch_deadline(1)
        wasi = wasmtime.WasiConfig()
        wasi.argv = ["python", "-c", _BOOT, *args]
        wasi.env = [("PYTHONHOME", "/usr/local"), ("PYTHONPATH", "/site"), ("PYTHONDONTWRITEBYTECODE", "1"), ("PYTHONUTF8", "1")]
        wasi.preopen_dir(str(self.assets / "usr" / "local"), "/usr/local")
        wasi.preopen_dir(str(self.assets / "site"), "/site")
        wasi.preopen_dir(str(self.workdir), "/workspace")
        wasi.stdout_file = out.name
        wasi.stderr_file = err.name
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
        finally:
            timer.cancel()
        try:
            stdout = Path(out.name).read_text(encoding="utf-8", errors="replace")
            stderr = Path(err.name).read_text(encoding="utf-8", errors="replace") + note
        finally:
            Path(out.name).unlink(missing_ok=True)
            Path(err.name).unlink(missing_ok=True)
        return code, stdout, stderr, timed_out
