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
    # auto means the safe default: never silently execute untrusted code on host
    if preference == "docker":
        runtime = detect_runtime()
        if not runtime:
            raise RuntimeError("docker backend requested but no docker/podman binary found")
        return runtime
    if preference == "local":
        return "local"
    if preference == "vm":
        # assets are checked in VmSandbox.start with precise messages
        return "vm"
    runtime = detect_runtime()
    if not runtime:
        raise RuntimeError("no container runtime found; install Docker/Podman or explicitly choose backend=local")
    return runtime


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
        return {k: v for k, v in os.environ.items() if k in _KEPT_VARS and k not in _SCRUBBED_VARS}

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


class DockerSandbox:
    # real isolation, worktree mounted at /workspace, host stays untouched
    name = "docker"

    def __init__(
        self,
        workdir: str | Path,
        image: str = "python:3.12-slim",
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
        try:
            subprocess.run(
                [
                    self.runtime, "run", "-d", "--rm",
                    "--name", self.container,
                    "--network", self.network,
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


def build_runner(
    backend: str,
    workdir: str | Path,
    image: str = "python:3.12-slim",
    network: str = "none",
) -> SandboxRunner:
    # single factory so cli and worker never branch on backend names
    resolved = resolve_backend(backend)
    if resolved == "local":
        return LocalSandbox(workdir)
    if resolved == "vm":
        from harness.sandbox.vm import VmSandbox

        return VmSandbox(workdir, network=network)
    return DockerSandbox(workdir, image=image, network=network, runtime=resolved)
