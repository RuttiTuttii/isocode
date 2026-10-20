"""sandbox contracts, shared by docker and local backends."""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, Field

BackendName = Literal["auto", "docker", "wasi", "local", "vm"]


class SandboxSpec(BaseModel):
    # how to run untrusted commands, image only matters for docker
    backend: BackendName = "auto"
    image: str = "isocode/sandbox:0.1"
    network: str = "none"
    timeout_s: float = Field(default=120.0, gt=0, le=3600)


class ExecResult(BaseModel):
    # everything the worker needs to decide retry vs commit
    cmd: str
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    duration_ms: int = 0
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        # single flag so retry logic stays readable
        return not self.timed_out and self.exit_code == 0


class SandboxRunner(Protocol):
    # lifecycle every backend must honor, factory builds me, worker uses me
    name: str

    def start(self) -> None:
        # allocate the container or validate the fallback dir
        ...

    def stop(self) -> None:
        # release the container, local backend is a no-op here
        ...

    def exec(self, cmd: list[str] | str, timeout_s: float = 120.0) -> ExecResult:
        # run one command inside the sandbox, never on the bare host shell
        ...


class SnapshotCapable(SandboxRunner, Protocol):
    # optional extension: backends that can freeze and roll back guest state (vm today)
    supports_snapshots: bool

    def snapshot(self, name: str) -> str:
        # returns an opaque handle, name is the stable key for restore
        ...

    def restore(self, name: str) -> None:
        # roll the guest back, raises KeyError for an unknown name
        ...
