"""sandbox backends, docker for real isolation, local as an honest fallback."""

from __future__ import annotations

import math
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from harness.sandbox.types import ExecResult, SandboxRunner

# env vars we never pass into the fallback shell, secrets stay outside
_SCRUBBED_VARS = {
    "SSH_AUTH_SOCK",
    "SSH_AGENT_PID",
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GITHUB_TOKEN",
    "GITLAB_TOKEN",
}

# minimal safe env for the fallback, enough for compilers and test runners
_KEPT_VARS = {"PATH", "HOME", "LANG", "LC_ALL", "TERM", "TMPDIR", "PYTHONPATH"}


def detect_runtime() -> str:
    # prefer docker, accept podman as a docker alias, empty means no container runtime
    for binary in ("docker", "podman"):
        if shutil.which(binary):
            return binary
    return ""


def resolve_backend(preference: str) -> str:
    # auto means the safe default: never silently execute untrusted code on host.
    # order: a container runtime if one is installed, else the built-in wasm sandbox, else an explicit choice
    from harness.sandbox.wasi import wasi_available

    if preference == "docker":
        runtime = detect_runtime()
        if not runtime:
            raise RuntimeError("docker backend requested but no docker/podman binary found")
        return runtime
    if preference == "wasi":
        if not wasi_available():
            raise RuntimeError("built-in sandbox requested but its files or the wasmtime package are missing")
        return "wasi"
    if preference == "local":
        return "local"
    if preference == "vm":
        # assets are checked in VmSandbox.start with precise messages
        return "vm"
    if preference not in ("", "auto"):
        # a typo must not quietly fall through to auto and pick some other isolation
        raise RuntimeError(f"unknown sandbox backend {preference!r}, use auto, docker, wasi, local or vm")
    runtime = detect_runtime()
    if runtime:
        return runtime
    if wasi_available():
        return "wasi"
    raise RuntimeError("no isolation available: install Docker/Podman, add the built-in sandbox files, or explicitly choose backend=local")


@dataclass(frozen=True)
class Limits:
    # resource caps of one sandbox, see SandboxConfig for what each backend does with them
    cpus: float = 2.0
    memory_mb: int = 1024
    pids: int = 256
    wasi_pip: bool = True

    def docker_args(self, with_cpus: bool = True) -> list[str]:
        cpu = ["--cpus", f"{self.cpus:g}"] if with_cpus else []
        # memory-swap equal to memory: no swap on top, the cap is real
        return [*cpu, "--memory", f"{self.memory_mb}m", "--memory-swap", f"{self.memory_mb}m", "--pids-limit", str(self.pids)]


class SpawnedProcess:
    # a long-running command whose output can be read while it runs, used for background jobs
    def __init__(self, proc: subprocess.Popen[bytes], on_stop=None):
        self.proc = proc
        self.stdout = proc.stdout
        # extra cleanup for backends where killing the local client does not kill the real process
        self._on_stop = on_stop

    def poll(self) -> int | None:
        return self.proc.poll()

    def _signal(self, sig: int) -> None:
        import signal

        try:
            if os.name != "nt":
                os.killpg(self.proc.pid, sig)
            elif sig == signal.SIGTERM:
                self.proc.terminate()
            else:
                self.proc.kill()
        except (OSError, ProcessLookupError):
            pass

    def terminate(self) -> None:
        import signal

        if self._on_stop is not None:
            self._on_stop()
        self._signal(signal.SIGTERM)

    def kill(self) -> None:
        import signal

        if self._on_stop is not None:
            self._on_stop()
        self._signal(getattr(signal, "SIGKILL", signal.SIGTERM))


class LocalSandbox:
    # dev fallback without container isolation, never pretend it is zero-trust
    name = "local"

    def __init__(self, workdir: str | Path):
        # workdir is the task worktree, the only place we ever execute in
        self.workdir = Path(workdir).resolve()

    def start(self) -> None:
        # validate early so worker fails fast on a missing tree
        if not self.workdir.is_dir():
            raise RuntimeError(f"workdir missing: {self.workdir}")

    def stop(self) -> None:
        # nothing allocated, nothing to release
        pass

    def _scrubbed_env(self) -> dict[str, str]:
        # strip secrets, keep the toolchain working
        env = {k: v for k, v in os.environ.items() if k in _KEPT_VARS and k not in _SCRUBBED_VARS}
        # test runs must not drop __pycache__ into the tree, the worker flags every undeclared path
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def exec(self, cmd: list[str] | str, timeout_s: float = 120.0) -> ExecResult:
        # run in the worktree with a scrubbed env, no shell=True ever
        argv = list(cmd) if isinstance(cmd, list) else ["sh", "-c", cmd]
        label = shlex.join(argv)
        started = time.monotonic()
        try:
            completed = subprocess.run(
                argv,
                cwd=str(self.workdir),
                env=self._scrubbed_env(),
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired as exc:
            elapsed = int((time.monotonic() - started) * 1000)
            out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return ExecResult(cmd=label, exit_code=124, stdout=out, stderr=err, duration_ms=elapsed, timed_out=True)
        elapsed = int((time.monotonic() - started) * 1000)
        return ExecResult(
            cmd=label,
            exit_code=completed.returncode,
            stdout=completed.stdout[-8000:],
            stderr=completed.stderr[-8000:],
            duration_ms=elapsed,
        )


    def spawn(self, cmd: str) -> SpawnedProcess:
        # same scrubbed env and worktree as exec, but streaming: stderr is merged so the order is real
        proc = subprocess.Popen(
            ["sh", "-c", cmd], cwd=str(self.workdir), env=self._scrubbed_env(),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
        )
        return SpawnedProcess(proc)

    def spawn_stdio(self, bootstrap: str, wasm_bootstrap: str = ""):
        # the script goes into the built-in wasm sandbox when it is there: no project, no network, no subprocess, so
        # even in direct mode it can only do what the tools do. without its files (or on Windows, no named pipes)
        # it falls back to a local interpreter, which is as trusted as `run` is here
        from harness.sandbox import wasi

        if wasm_bootstrap and wasi.stdio_available():
            assets = wasi.find_assets()
            if assets is not None:
                return wasi.WasiStdioProcess(assets, wasm_bootstrap, 512)
        return self._spawn_local_stdio(bootstrap)

    def _spawn_local_stdio(self, bootstrap: str) -> StdioProcess:
        # a bare interpreter (-I ignores PYTHONPATH and the user site), an empty environment and an empty temp folder
        # as cwd. the tools reach the project only over the bridge. the packaged sidecar has no python to start, so
        # there the harness itself runs the bootstrap through its hidden `codemode-worker` command
        tmp = tempfile.mkdtemp(prefix="isocode-script-")
        argv = [sys.executable, "codemode-worker"] if getattr(sys, "frozen", False) else [_host_python(), "-I", "-c", bootstrap]
        try:
            proc = subprocess.Popen(
                argv, cwd=tmp, env=_script_env(),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                start_new_session=os.name != "nt",
            )
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
        return StdioProcess(proc, cleanup=lambda: shutil.rmtree(tmp, ignore_errors=True))

class StdioProcess(SpawnedProcess):
    # a child with all three pipes open, used by code mode: the script talks json lines over stdin and stdout
    def __init__(self, proc: subprocess.Popen[bytes], on_stop=None, cleanup=None):
        super().__init__(proc, on_stop)
        self.stdin = proc.stdin
        self.stderr = proc.stderr
        self._cleanup = cleanup

    def close(self) -> None:
        # kill what is left, close the pipes, drop the temp folder; safe to call twice
        # always: a script that ended on its own can have left children behind, and they hold the pipes open
        self.kill()
        for pipe in (self.stdin, self.stdout, self.stderr):
            try:
                if pipe is not None:
                    pipe.close()
            except (OSError, ValueError):
                pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass
        if self._cleanup is not None:
            self._cleanup()
            self._cleanup = None


def _script_env() -> dict[str, str]:
    # nothing from the core's environment: no keys, no tokens, no PATH to pick binaries from
    env = {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    if os.name == "nt":
        # python on windows does not start without these
        env.update({k: v for k, v in os.environ.items() if k.upper() in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP")})
    return env


def _host_python() -> str:
    # a packaged sidecar is not a python interpreter, so there the system one is looked up
    if not getattr(sys, "frozen", False) and sys.executable:
        return sys.executable
    found = shutil.which("python3") or shutil.which("python")
    if not found:
        raise RuntimeError("no python interpreter found on this machine, code mode needs one to run scripts")
    return found


def _image_present(runtime: str, ref: str) -> bool:
    from harness.sandbox.image import image_present

    return image_present(runtime, ref)


def _cpu_controller_missing(detail: str) -> bool:
    # rootless podman and some docker setups refuse --cpus when the cgroup cpu controller is not delegated
    text = detail.lower()
    return "cpu" in text and ("cgroup" in text or "controller" in text or "nanocpus" in text)


def _owner_args() -> list[str]:
    # with every capability dropped, root inside cannot write files owned by the person: run as their uid instead.
    # docker desktop (macOS, Windows) maps ownership itself, only a linux daemon needs this
    if sys.platform != "linux" or not hasattr(os, "getuid"):
        return []
    return ["--user", f"{os.getuid()}:{os.getgid()}", "-e", "HOME=/tmp"]


class DockerSandbox:
    # real isolation, worktree mounted at /workspace, host stays untouched
    name = "docker"

    def __init__(
        self,
        workdir: str | Path,
        image: str = "isocode/sandbox:0.1",
        network: str = "none",
        runtime: str = "docker",
        limits: Limits | None = None,
    ):
        # container id is random per task so parallel workers never collide
        self.workdir = Path(workdir).resolve()
        self.limits = limits or Limits()
        # set when the cpu cap could not be applied (rootless podman without the cgroup cpu controller)
        self.limits_note = ""
        self.image = image
        self.network = network
        self.runtime = runtime
        self.container = f"harness-{uuid.uuid4().hex[:8]}"

    def start(self) -> None:
        # detached sleep-infinity keeps the container warm between exec calls
        if not self.workdir.is_dir():
            raise RuntimeError(f"workdir missing: {self.workdir}")
        if self.image.startswith("isocode/") and not _image_present(self.runtime, self.image):
            # our own images are not on a public registry, a bare `run` would fail with a confusing pull error
            raise RuntimeError(f"sandbox image {self.image} not found; run `harness sandbox image pull` or scripts/build-sandbox-image.sh")
        try:
            self._run_container(with_cpus=True)
        except subprocess.CalledProcessError as exc:
            # surface daemon stderr, bare exit codes are undebuggable
            detail = (exc.stderr or exc.stdout or str(exc)).strip()[:800]
            if not _cpu_controller_missing(detail):
                raise RuntimeError(f"container start failed: {detail}") from exc
            # graceful degradation: memory and process caps stay, the cpu cap is reported as missing
            try:
                self._run_container(with_cpus=False)
            except subprocess.CalledProcessError as again:
                detail = (again.stderr or again.stdout or str(again)).strip()[:800]
                raise RuntimeError(f"container start failed: {detail}") from again
            self.limits_note = "cpu cap not applied: the container runtime has no cgroup cpu controller"

    def _run_container(self, with_cpus: bool) -> None:
        # detached sleep-infinity keeps the container warm between exec calls
        subprocess.run(
            [
                self.runtime, "run", "-d", "--rm",
                "--name", self.container,
                "--network", self.network,
                # the worktree is the only writable surface that matters; no extra caps, no setuid, bounded
                "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges",
                *self.limits.docker_args(with_cpus),
                "-e", "PYTHONDONTWRITEBYTECODE=1",
                *_owner_args(),
                "-v", f"{self.workdir}:/workspace",
                # harness state (keys in secrets.env, outputs, the database) is not the sandbox's business
                "--mount", "type=tmpfs,destination=/workspace/.harness",
                "-w", "/workspace",
                self.image, "sleep", "infinity",
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )

    def stop(self) -> None:
        # best effort removal, rm -f covers already-dead containers
        subprocess.run(
            [self.runtime, "rm", "-f", self.container],
            capture_output=True,
            text=True,
            timeout=30,
        )

    def exec(self, cmd: list[str] | str, timeout_s: float = 120.0) -> ExecResult:
        # wrap in sh -c inside the container so strings and argvs behave alike
        inner = shlex.join(list(cmd)) if isinstance(cmd, list) else cmd
        label = inner
        started = time.monotonic()
        from harness.sandbox.guard import ControlGuard

        # the project is mounted read-write: config.yaml and git hooks changed inside are put back afterwards
        with ControlGuard(self.workdir) as guard:
            try:
                completed = subprocess.run(
                    [self.runtime, "exec", "-w", "/workspace", self.container, "sh", "-c", inner],
                    capture_output=True,
                    text=True,
                    timeout=timeout_s,
                )
            except subprocess.TimeoutExpired:
                completed = None
        elapsed = int((time.monotonic() - started) * 1000)
        if completed is None:
            return ExecResult(cmd=label, exit_code=124, stderr=guard.note(), duration_ms=elapsed, timed_out=True)
        return ExecResult(
            cmd=label,
            exit_code=completed.returncode,
            stdout=completed.stdout[-8000:],
            stderr=(completed.stderr + guard.note())[-8000:],
            duration_ms=elapsed,
        )


    def spawn(self, cmd: str) -> SpawnedProcess:
        # the pid goes to a file inside the container: killing the local `docker exec` client alone would
        # leave the real process running there
        job = uuid.uuid4().hex[:8]
        pidfile = f"/tmp/hj-{job}.pid"
        script = f'echo $$ > {pidfile}; exec "$@"'
        proc = subprocess.Popen(
            [self.runtime, "exec", "-w", "/workspace", self.container, "sh", "-c", script, "sh", "sh", "-c", cmd],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
            start_new_session=os.name != "nt",
        )

        # children first, then the shell: killing only the recorded pid would orphan whatever it started.
        # pure sh over /proc, the image needs neither ps nor setsid
        tree_kill = (
            'kt() { for c in $(cat /proc/$1/task/$1/children 2>/dev/null); do kt $c; done; kill -TERM $1 2>/dev/null; }; '
            f"kt $(cat {pidfile})"
        )

        def stop_inside() -> None:
            subprocess.run([self.runtime, "exec", self.container, "sh", "-c", tree_kill], capture_output=True, timeout=15)

        return SpawnedProcess(proc, on_stop=stop_inside)

    def spawn_stdio(self, bootstrap: str, wasm_bootstrap: str = "") -> StdioProcess:
        # the script runs inside the session container: same mounts, limits and network as `run`, so the bridge is its
        # only extra door. empty environment (env -i), temp cwd, a marker in the environment so a timeout can find the whole tree
        job = uuid.uuid4().hex[:8]
        marker = f"HS_SCRIPT={job}"
        script = f'exec env -i PATH="$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1 {marker} "$@"'
        proc = subprocess.Popen(
            [self.runtime, "exec", "-i", "-w", "/tmp", self.container, "sh", "-c", script, "sh",
             "python3", "-I", "-c", bootstrap],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=os.name != "nt",
        )
        # every process of the script (children, grandchildren, orphans) carries the marker in its environment, which
        # nothing but an explicit env -i inside the script can drop: they are found there and killed. pure sh over /proc
        tree_kill = (
            "for p in /proc/[0-9]*; do "
            f'if tr "\\0" "\\n" < $p/environ 2>/dev/null | grep -qx {marker}; then kill -KILL "${{p#/proc/}}" 2>/dev/null; fi; done'
        )

        def stop_inside() -> None:
            try:
                subprocess.run([self.runtime, "exec", self.container, "sh", "-c", tree_kill], capture_output=True, timeout=15)
            except (OSError, subprocess.SubprocessError):
                pass

        return StdioProcess(proc, on_stop=stop_inside)


def build_runner(
    backend: str,
    workdir: str | Path,
    image: str = "isocode/sandbox:0.1",
    network: str = "none",
    limits: Limits | None = None,
) -> SandboxRunner:
    # single factory so cli and worker never branch on backend names
    resolved = resolve_backend(backend)
    lim = limits or Limits()
    if resolved == "local":
        return LocalSandbox(workdir)
    if resolved == "vm":
        from harness.sandbox.vm import VmSandbox

        # the guest kernel and userland need some room, below 512 MB it does not boot reliably
        return VmSandbox(workdir, network=network, memory_mb=max(512, lim.memory_mb), cpus=max(1, math.ceil(lim.cpus)))
    if resolved == "wasi":
        from harness.sandbox.wasi import WasiSandbox

        return WasiSandbox(workdir, memory_mb=lim.memory_mb, pip=lim.wasi_pip)
    if backend in ("", "auto") and image.startswith("isocode/") and not _image_present(resolved, image):
        # docker is installed but our image was never pulled: auto means "isolated", the wasm sandbox is that
        # too and needs no download, an explicit backend: docker still fails with the pull hint
        from harness.sandbox.wasi import WasiSandbox, wasi_available

        if wasi_available():
            box = WasiSandbox(workdir, memory_mb=lim.memory_mb, pip=lim.wasi_pip)
            box.note = (f"sandbox image {image} is not pulled, using the built-in wasm sandbox; "
                        f"`harness sandbox image pull` gets docker")
            return box
    return DockerSandbox(workdir, image=image, network=network, runtime=resolved, limits=lim)


def limits_from(config: object) -> Limits:
    # the sandbox section of HarnessConfig, duck-typed so runner.py does not import the config module
    sandbox = getattr(config, "sandbox", config)
    return Limits(
        cpus=float(getattr(sandbox, "cpus", 2.0)),
        memory_mb=int(getattr(sandbox, "memory_mb", 1024)),
        pids=int(getattr(sandbox, "pids", 256)),
        wasi_pip=bool(getattr(sandbox, "wasi_pip", True)),
    )
