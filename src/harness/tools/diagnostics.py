"""diagnostics: run the linter or type checker the project has, through the same runner as run."""

from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harness.tools.fs import SKIP_DIRS, _guarded
from harness.tools.registry import Param, Registry, Tool, ToolContext

TIMEOUT_S = 120.0
PREVIEW_LINES = 40
SCAN_LIMIT = 20000
MAX_DEPTH = 3
MAX_PROJECTS = 3
_TS_SUFFIXES = (".ts", ".tsx", ".mts", ".cts")

# no ruff: parse every file with the stdlib, nothing is written (compileall would leave .pyc files behind)
_SYNTAX_SCRIPT = """
import ast, os, sys
skip = {'.git', 'node_modules', '.venv', 'venv', '__pycache__', '.harness'}
top = sys.argv[1]
files = []
if os.path.isfile(top):
    files = [top]
else:
    for d, dirs, names in os.walk(top):
        dirs[:] = [x for x in dirs if x not in skip]
        files += [os.path.join(d, n) for n in names if n.endswith('.py')]
bad = 0
for f in sorted(files):
    try:
        with open(f, 'rb') as fh:
            ast.parse(fh.read(), f)
    except SyntaxError as e:
        bad += 1
        print(f'{f}:{e.lineno}: SyntaxError: {e.msg}')
print(f'checked {len(files)} files, {bad} syntax errors (ruff is not installed, only syntax was checked)')
sys.exit(1 if bad else 0)
"""


@dataclass
class Check:
    label: str
    # tried in order until one of them is installed, no shell conditionals: the built-in sandbox shell has none
    cmds: list[str]


def _upwards(root: Path, start: Path, name: str) -> Path | None:
    # the nearest folder from start up to the project root that holds the marker file
    here = start
    while True:
        if (here / name).is_file():
            return here
        if here == root or root not in here.parents:
            return None
        here = here.parent


def _projects(root: Path, base: Path, name: str, is_file: bool) -> list[Path]:
    # the project that holds the path; for a folder without one, the projects below it (a few levels, a few of them)
    up = _upwards(root, base, name)
    if up is not None or is_file:
        return [up] if up is not None else []
    found: list[Path] = []
    for dirpath, dirs, names in os.walk(base):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        depth = len(Path(dirpath).relative_to(base).parts)
        if name in names:
            found.append(Path(dirpath))
            # a project owns its subfolders
            dirs[:] = []
        elif depth >= MAX_DEPTH:
            dirs[:] = []
        if len(found) >= MAX_PROJECTS:
            break
    return found


def _has_python(base: Path) -> bool:
    seen = 0
    for _, dirs, names in os.walk(base):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        if any(n.endswith(".py") for n in names):
            return True
        seen += len(names)
        if seen > SCAN_LIMIT:
            # a huge tree: assume python, ruff skips what it does not know
            return True
    return False


def _cd(root: Path, folder: Path, cmd: str) -> str:
    rel = folder.relative_to(root).as_posix()
    return cmd if rel == "." else f"cd {shlex.quote(rel)} && {cmd}"


def plan_checks(root: Path, target: Path, rel: str) -> tuple[list[Check], list[str]]:
    # what can be checked under the path, and what was found but cannot run (with the reason)
    checks: list[Check] = []
    skipped: list[str] = []
    is_file = target.is_file()
    base = target.parent if is_file else target
    suffix = target.suffix.lower()
    quoted = shlex.quote(rel)

    if (is_file and suffix == ".py") or (not is_file and _has_python(base)):
        script = shlex.quote(_SYNTAX_SCRIPT)
        checks.append(Check("python (ruff, or a syntax check without it)", [
            f"ruff check --no-fix --output-format concise {quoted}",
            f"python3 -c {script} {quoted}",
            f"python -c {script} {quoted}",
        ]))

    for ts_dir in _projects(root, base, "tsconfig.json", is_file):
        if is_file and suffix not in _TS_SUFFIXES:
            break
        where = ts_dir.relative_to(root).as_posix()
        if (ts_dir / "node_modules" / ".bin" / "tsc").exists():
            checks.append(Check(f"typescript in {where} (tsc --noEmit)", [_cd(root, ts_dir, "node_modules/.bin/tsc --noEmit")]))
        else:
            skipped.append(f"typescript in {where}: tsconfig.json found, but node_modules/.bin/tsc is missing, run npm install first")

    if not is_file or suffix == ".go":
        for go_dir in _projects(root, base, "go.mod", is_file):
            checks.append(Check(f"go in {go_dir.relative_to(root).as_posix()} (go vet)", [_cd(root, go_dir, "go vet ./...")]))

    if not is_file or suffix == ".rs":
        for cargo_dir in _projects(root, base, "Cargo.toml", is_file):
            checks.append(Check(f"rust in {cargo_dir.relative_to(root).as_posix()} (cargo check)", [_cd(root, cargo_dir, "cargo check --message-format short")]))
    return checks, skipped


def _missing(result: Any) -> bool:
    # the program is not there: shells answer 127, other sandboxes only say so in words
    if result.exit_code == 127:
        return True
    text = result.stdout + result.stderr
    return result.exit_code != 0 and len(text) < 300 and bool(re.search(r"not found|no such file|unknown command|not installed", text, re.I))


def _diagnostics(ctx: ToolContext, args: dict[str, Any]) -> str:
    if ctx.runner is None:
        raise ValueError("no runner configured, commands are disabled in this session")
    root = ctx.root.resolve()
    target, rel = _guarded(ctx, args.get("path") or ".", read=True)
    if not target.exists():
        raise ValueError(f"path does not exist: {rel}")
    checks, skipped = plan_checks(root, target, rel)
    if not checks:
        reason = "; ".join(skipped) if skipped else "no python files, tsconfig.json, go.mod or Cargo.toml found there"
        return f"nothing to check {rel} with: {reason}. there is no checker for this path, run the project's own test or build command with run"
    blocks: list[str] = []
    for check in checks:
        for cmd in check.cmds:
            result = ctx.runner.exec(cmd, timeout_s=TIMEOUT_S)
            if not _missing(result):
                break
        text = result.stdout + result.stderr
        if result.timed_out:
            text += f"\n[timed out after {TIMEOUT_S:g}s]"
        entry = ctx.store.put(cmd if len(cmd) < 200 else check.label, text, exit_code=result.exit_code,
                              duration_ms=result.duration_ms)
        if _missing(result):
            verdict = "tool not installed, nothing was checked"
        elif result.ok:
            verdict = "no problems found"
        else:
            verdict = "problems found" if not result.timed_out else "timed out"
        block = f"{check.label}: {verdict}\n{ctx.store.stub(entry.id)}"
        if not result.ok and not _missing(result) and text.strip():
            block += "\n" + ctx.store.numbered(entry.id, 1, min(PREVIEW_LINES, len(entry.lines)))
        blocks.append(block)
    blocks.extend(f"not run: {note}" for note in skipped)
    return "\n\n".join(blocks)


def register_diagnostics(registry: Registry) -> None:
    registry.add(Tool(
        "diagnostics", "run the project's linter or type checker (ruff or a syntax check for python, tsc, go vet, cargo check) "
        "on a file or folder, output goes to an out#N ref. use it after edits, it does not change files",
        {"path": Param(str, "file or folder, default the whole project", False)}, _diagnostics))
