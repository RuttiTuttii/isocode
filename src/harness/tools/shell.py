"""shell tools: run a command through the runner, keep the output in the store, hand the model a stub."""

from __future__ import annotations

from typing import Any

from harness.tools.registry import Param, Registry, Tool, ToolContext

DEFAULT_TIMEOUT_S = 120
MAX_TIMEOUT_S = 600
MAX_CMD_CHARS = 4000
READ_MAX_LINES = 500
DEFAULT_TAIL = 50


def _run(ctx: ToolContext, args: dict[str, Any]) -> str:
    if ctx.runner is None:
        raise ValueError("no runner configured, commands are disabled in this session")
    cmd = args["cmd"].strip()
    if not cmd or "\0" in cmd or len(cmd) > MAX_CMD_CHARS:
        raise ValueError(f"cmd must be 1..{MAX_CMD_CHARS} chars without NUL")
    timeout = args.get("timeout", DEFAULT_TIMEOUT_S)
    if not 1 <= timeout <= MAX_TIMEOUT_S:
        raise ValueError(f"timeout must be 1..{MAX_TIMEOUT_S} seconds")
    result = ctx.runner.exec(cmd, timeout_s=float(timeout))
    # stdout first, then stderr: the backends capture them apart, so real interleaving is not available
    text = result.stdout + result.stderr
    if result.timed_out:
        text += f"\n[timed out after {timeout}s]"
    entry = ctx.store.put(cmd, text, exit_code=result.exit_code, duration_ms=result.duration_ms)
    return ctx.store.stub(entry.id)


def _read_output(ctx: ToolContext, args: dict[str, Any]) -> str:
    chosen = [k for k in ("lines", "tail", "grep") if k in args]
    if len(chosen) > 1:
        raise ValueError("pass only one of lines, tail, grep")
    ref = args["ref"]
    if "grep" in args:
        text = ctx.store.grep(ref, args["grep"])
        return text or "no matches"
    if "lines" in args:
        a, _, b = args["lines"].partition("-")
        if not (a.isdigit() and b.isdigit()):
            raise ValueError("lines must look like 40-80")
        text = ctx.store.numbered(ref, int(a), int(b))
    else:
        tail = args.get("tail", DEFAULT_TAIL)
        if tail < 1:
            raise ValueError("tail must be at least 1")
        text = ctx.store.tail(ref, tail)
    rows = text.split("\n")
    if len(rows) > READ_MAX_LINES:
        rows = rows[:READ_MAX_LINES] + [f"[cut at {READ_MAX_LINES} lines, ask for a narrower range]"]
    return "\n".join(rows)


def register_shell(registry: Registry) -> None:
    # a sandbox with limits (the built-in one) says what it can run, so the model plans commands that work
    caps = getattr(registry.ctx.runner, "capabilities", "")
    doc = "run a shell command in the worktree, returns a short stub with exit code and an out#N ref"
    registry.add(Tool("run", f"{doc}. {caps}" if caps else doc,
                      {"cmd": Param(str, "shell command"), "timeout": Param(int, "seconds, default 120", False)}, _run))
    registry.add(Tool("read_output", "read stored command output: lines=a-b, tail=N or grep=regex",
                      {"ref": Param(str, "out#N"), "lines": Param(str, "range a-b", False),
                       "tail": Param(int, "last N lines", False), "grep": Param(str, "regex", False)}, _read_output))
