"""sandbox backends, docker for real isolation, local as an honest fallback."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import time
import uuid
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
    runtime = detect_runtime()
    if runtime:
        return runtime
    if wasi_available():
        return "wasi"
    raise RuntimeError("no isolation available: install Docker/Podman, add the built-in sandbox files, or explicitly choose backend=local")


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


def _image_present(runtime: str, ref: str) -> bool:
    from harness.sandbox.image import image_present

    return image_present(runtime, ref)


class DockerSandbox:
    # real isolation, worktree mounted at /workspace, host stays untouched
    name = "docker"

    def __init__(
        self,
        workdir: str | Path,
        image: str = "isocode/sandbox:0.1",
        network: str = "none",
        runtime: str = "docker",
    ):
        # container id is random per task so parallel workers never collide
        self.workdir = Path(workdir).resolve()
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
            subprocess.run(
                [
                    self.runtime, "run", "-d", "--rm",
                    "--name", self.container,
                    "--network", self.network,
                    # the worktree is the only writable surface that matters; no extra caps, no setuid, bounded
                    "--cap-drop", "ALL",
                    "--security-opt", "no-new-privileges",
                    "--pids-limit", "256",
                    "--memory", "1g",
                    "-e", "PYTHONDONTWRITEBYTECODE=1",
                    "-v", f"{self.workdir}:/workspace",
                    "-w", "/workspace",
                    self.image, "sleep", "infinity",
                ],
                capture_output=True,
                text=True,
                timeout=120,
                check=True,
            )
        except subprocess.CalledProcessError as exc:
            # surface daemon stderr, bare exit codes are undebuggable
            detail = (exc.stderr or exc.stdout or str(exc)).strip()[:800]
            raise RuntimeError(f"container start failed: {detail}") from exc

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
        try:
            completed = subprocess.run(
                [self.runtime, "exec", "-w", "/workspace", self.container, "sh", "-c", inner],
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
        except subprocess.TimeoutExpired:
            elapsed = int((time.monotonic() - started) * 1000)
            return ExecResult(cmd=label, exit_code=124, duration_ms=elapsed, timed_out=True)
        elapsed = int((time.monotonic() - started) * 1000)
        return ExecResult(
            cmd=label,
            exit_code=completed.returncode,
            stdout=completed.stdout[-8000:],
            stderr=completed.stderr[-8000:],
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


def build_runner(
    backend: str,
    workdir: str | Path,
    image: str = "isocode/sandbox:0.1",
    network: str = "none",
) -> SandboxRunner:
    # single factory so cli and worker never branch on backend names
    resolved = resolve_backend(backend)
    if resolved == "local":
        return LocalSandbox(workdir)
    if resolved == "vm":
        from harness.sandbox.vm import VmSandbox

        return VmSandbox(workdir, network=network)
    if resolved == "wasi":
        from harness.sandbox.wasi import WasiSandbox

        return WasiSandbox(workdir)
    return DockerSandbox(workdir, image=image, network=network, runtime=resolved)
