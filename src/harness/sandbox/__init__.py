"""sandbox package, isolated command execution for untrusted worker code."""

from harness.sandbox.runner import LocalSandbox, build_runner, detect_runtime
from harness.sandbox.types import ExecResult, SandboxSpec
from harness.sandbox.worker import WorkerError, WorkerLoop, WorkerOutcome

__all__ = [
    "ExecResult",
    "LocalSandbox",
    "SandboxSpec",
    "WorkerError",
    "WorkerLoop",
    "WorkerOutcome",
    "build_runner",
    "detect_runtime",
]
