"""background jobs: a command keeps running while the model works, its output streams into the store."""

from __future__ import annotations

import codecs
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from harness.tools.registry import Param, Registry, Tool, ToolContext
from harness.tools.store import strip_ansi

MAX_JOBS = 5
MAX_CMD_CHARS = 4000
MAX_WAIT_S = 300
DEFAULT_TAIL = 30
WAIT_TAIL = 20
POLL_S = 0.1


@dataclass
class Job:
    id: str
    cmd: str
    ref: str
    proc: Any
    started: float = field(default_factory=time.monotonic)
    killed: bool = False


class JobManager:
    def __init__(self, ctx: ToolContext, max_jobs: int = MAX_JOBS):
        self.ctx = ctx
        self.max_jobs = max_jobs
        self.jobs: dict[str, Job] = {}
        self._seq = 0
        # sub-agents may start jobs from their own threads
        self._lock = threading.Lock()

    def _running(self) -> int:
        return sum(1 for j in self.jobs.values() if j.proc.poll() is None)

    def start(self, cmd: str) -> Job:
        runner = self.ctx.runner
        if runner is None or not hasattr(runner, "spawn"):
            raise ValueError("this sandbox backend cannot run background jobs (docker and local can)")
        cmd = cmd.strip()
        if not cmd or "\0" in cmd or len(cmd) > MAX_CMD_CHARS:
            raise ValueError(f"cmd must be 1..{MAX_CMD_CHARS} chars without NUL")
        with self._lock:
            if self._running() >= self.max_jobs:
                raise ValueError(f"{self.max_jobs} jobs are already running, kill one with job_kill first")
            entry = self.ctx.store.open(cmd)
            try:
                proc = runner.spawn(cmd)
            except OSError as exc:
                self.ctx.store.finish(entry.id, 127, 0)
                raise ValueError(f"cannot start the command: {exc}") from exc
            self._seq += 1
            job = Job(f"job{self._seq}", cmd, entry.id, proc)
            self.jobs[job.id] = job
        self.ctx.notify("job_started", {"job": job.id, "ref": entry.id, "cmd": cmd})
        threading.Thread(target=self._pump, args=(job,), daemon=True).start()
        return job

    def _pump(self, job: Job) -> None:
        # reader thread: output goes into the store as it arrives, the exit code closes the entry
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        stream = job.proc.stdout
        try:
            while stream is not None:
                chunk = stream.read1(4096) if hasattr(stream, "read1") else stream.read(4096)
                if not chunk:
                    break
                text = decoder.decode(chunk)
                self.ctx.store.append(job.ref, text)
                if text:
                    self.ctx.notify("job_output", {"job": job.id, "text": text})
        except (OSError, ValueError):
            pass
        self.ctx.store.append(job.ref, decoder.decode(b"", final=True))
        try:
            code = job.proc.proc.wait(timeout=5)
        except Exception:
            code = -9
        seconds = int(time.monotonic() - job.started)
        self.ctx.store.finish(job.ref, code, seconds * 1000)
        self.ctx.notify("job_finished", {"job": job.id, "code": code, "killed": job.killed, "seconds": seconds})

    def get(self, job_id: str) -> Job:
        job = self.jobs.get(job_id)
        if job is None:
            raise KeyError(f"unknown job {job_id}, known: {', '.join(self.jobs) or 'none'}")
        return job

    def state(self, job: Job) -> str:
        entry = self.ctx.store.get(job.ref)
        if entry.running:
            return "running"
        return "killed" if job.killed else f"exit {entry.exit_code}"

    def wait(self, job: Job, timeout_s: float, pattern: str = "") -> str:
        rx = re.compile(pattern, re.IGNORECASE) if pattern else None
        entry = self.ctx.store.get(job.ref)
        deadline = time.monotonic() + timeout_s
        scanned = 0
        while True:
            lines = list(entry.lines)
            if rx is not None:
                for n in range(scanned, len(lines)):
                    if rx.search(strip_ansi(lines[n])):
                        return f"matched on line {n + 1}"
                scanned = len(lines)
            if not entry.running:
                return self.state(job)
            if time.monotonic() >= deadline:
                return f"timeout after {timeout_s:g}s, still running"
            time.sleep(POLL_S)

    def kill(self, job: Job) -> None:
        job.killed = True
        job.proc.terminate()
        for _ in range(20):
            if job.proc.poll() is not None:
                return
            time.sleep(0.1)
        job.proc.kill()

    def close(self) -> None:
        for job in self.jobs.values():
            if job.proc.poll() is None:
                self.kill(job)


def register_jobs(registry: Registry) -> JobManager:
    mgr = JobManager(registry.ctx)

    def tail(job: Job, n: int) -> str:
        entry = registry.ctx.store.get(job.ref)
        if not entry.lines:
            return "(no output yet)"
        return registry.ctx.store.tail(job.ref, n)

    def job_start(ctx: ToolContext, args: dict[str, Any]) -> str:
        job = mgr.start(args["cmd"])
        return f"started {job.id}, output {job.ref}: read it live with job_tail, read_output or show_user"

    def job_status(ctx: ToolContext, args: dict[str, Any]) -> str:
        jobs = [mgr.get(args["id"])] if "id" in args else list(mgr.jobs.values())
        rows = []
        for j in jobs:
            entry = ctx.store.get(j.ref)
            secs = int(time.monotonic() - j.started) if entry.running else entry.duration_ms // 1000
            rows.append(f"{j.id} [{mgr.state(j)}] {secs}s, {len(entry.lines)} lines, {j.ref}: {j.cmd[:80]}")
        return "\n".join(rows) or "no jobs"

    def job_tail(ctx: ToolContext, args: dict[str, Any]) -> str:
        n = args.get("n", DEFAULT_TAIL)
        if not 1 <= n <= 500:
            raise ValueError("n must be 1..500")
        job = mgr.get(args["id"])
        return f"{job.id} [{mgr.state(job)}]\n{tail(job, n)}"

    def job_wait(ctx: ToolContext, args: dict[str, Any]) -> str:
        timeout = args.get("timeout", 30)
        if not 1 <= timeout <= MAX_WAIT_S:
            raise ValueError(f"timeout must be 1..{MAX_WAIT_S} seconds")
        pattern = args.get("pattern", "")
        if pattern:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"bad pattern: {exc}") from exc
        job = mgr.get(args["id"])
        reason = mgr.wait(job, float(timeout), pattern)
        return f"{job.id}: {reason}\n{tail(job, WAIT_TAIL)}"

    def job_kill(ctx: ToolContext, args: dict[str, Any]) -> str:
        job = mgr.get(args["id"])
        if job.proc.poll() is not None:
            return f"{job.id} already finished ({mgr.state(job)})"
        mgr.kill(job)
        return f"{job.id} stopped"

    registry.add(Tool("job_start", "start a command in the background, returns a job id and its output ref",
                      {"cmd": Param(str, "shell command")}, job_start))
    registry.add(Tool("job_status", "state of one job or all jobs", {"id": Param(str, "job id", False)}, job_status))
    registry.add(Tool("job_tail", "last lines of a job's output while it runs",
                      {"id": Param(str, "job id"), "n": Param(int, "lines, default 30", False)}, job_tail))
    registry.add(Tool("job_wait", "wait until the job exits, a line matches the pattern, or the timeout passes",
                      {"id": Param(str, "job id"), "timeout": Param(int, "seconds, default 30, max 300", False),
                       "pattern": Param(str, "regex to wait for in the output", False)}, job_wait))
    registry.add(Tool("job_kill", "stop a running job", {"id": Param(str, "job id")}, job_kill))
    return mgr
