"""built-in sandbox: CPython compiled to WebAssembly, run under wasmtime. no docker, no admin rights, any OS.

The module sees exactly three directories (the task worktree, the python stdlib, site-packages), has no network,
no subprocess and no shell, and is stopped by a wall-clock timeout and a memory cap. Plan commands are not run by
a shell: a small interpreter handles `a && b` chains and a short list of commands (see SUPPORTED).
"""

from __future__ import annotations

import hashlib
import os
import shlex
import sys
import tempfile
import threading
import time
from pathlib import Path

from harness.sandbox import wasi_pip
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


def project_site(workdir: Path) -> Path:
    # packages from `pip install` live outside the project tree, one folder per project path, seen as /venv
    from harness.gitprovision import harness_home

    digest = hashlib.sha256(str(workdir.resolve()).encode("utf-8")).hexdigest()[:16]
    return harness_home() / "wasi-sites" / digest


class WasiSandbox:
    # cpython-in-wasm, same interface as the docker and local backends
    name = "wasi"
    capabilities = CAPABILITIES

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

    def exec(self, cmd: list[str] | str, timeout_s: float = 120.0) -> ExecResult:
        started = time.monotonic()
        label = shlex.join(cmd) if isinstance(cmd, list) else cmd
        shell = Shell(self.workdir, self._python, self._pip, started + timeout_s)
        try:
            res = shell.run(label)
        except ShellError as exc:
            res = Result(2, "", f"sh: {exc}\n")
        return ExecResult(
            cmd=label,
            exit_code=124 if res.timed_out else res.code,
            stdout=res.out[-8000:],
            stderr=res.err[-8000:],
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
