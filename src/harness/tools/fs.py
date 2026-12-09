"""file tools: numbered read, write, exact-match edit, grep, glob and list, all jailed to the worktree."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

# same protected list the plan-based worker enforces, one source of truth for control files and secrets
from harness.sandbox.worker import _is_protected_path
from harness.tools.registry import Param, Registry, Tool, ToolContext
from harness.tools.store import number_line

# limits follow pi's read tool (2000 lines or 50 KB, whichever comes first)
MAX_LINES = 2000
MAX_BYTES = 50 * 1024
MAX_WRITE_BYTES = 200_000
MAX_GREP_FILE_BYTES = 1_000_000
MAX_HITS = 100
MAX_LISTED = 200
GREP_LINE_MAX = 500
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", ".harness"}
_RANGE = re.compile(r"^(\d+)-(\d+)$")


def _inside(ctx: ToolContext, rel: str) -> Path:
    # resolve first, then compare: symlinks and ".." both end up outside and are rejected
    if not rel or "\0" in rel:
        raise ValueError("empty path")
    root = ctx.root.resolve()
    target = (root / rel).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"path outside the worktree: {rel}")
    return target


def _rel(ctx: ToolContext, target: Path) -> str:
    return target.relative_to(ctx.root.resolve()).as_posix()


def _guarded(ctx: ToolContext, arg: str, read: bool = False) -> tuple[Path, str]:
    # secrets and control state are closed for reads too, a key read once lands in the provider's logs;
    # the one exception is what the person attached (.harness/uploads), which tools may read but not change
    target = _inside(ctx, arg)
    rel = _rel(ctx, target)
    if read and rel.startswith(".harness/uploads/") and not _is_protected_path(rel):
        return target, rel
    if rel != "." and (_is_protected_path(rel) or rel.startswith(".harness/")):
        raise ValueError(f"protected path: {rel}")
    return target, rel


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _lines(data: bytes) -> list[str]:
    lines = data.decode("utf-8", errors="replace").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    # in a CRLF file the \r is a line ending, not part of the line: it must not reach the model or the hash
    return [line[:-1] if line.endswith("\r") else line for line in lines]


def _read_file(ctx: ToolContext, args: dict[str, Any]) -> str:
    target, rel = _guarded(ctx, args["path"], read=True)
    if not target.is_file():
        raise ValueError(f"not a file: {rel}")
    data = target.read_bytes()
    if b"\0" in data[:8192]:
        raise ValueError(f"binary file: {rel}")
    # a partial read still counts: the worker rule is "seen before changed", not "seen in full"
    ctx.reads[rel] = _sha(data)
    lines = _lines(data)
    start, end = 1, len(lines)
    if "lines" in args:
        match = _RANGE.match(args["lines"])
        if match is None or int(match.group(1)) < 1 or int(match.group(2)) < int(match.group(1)):
            raise ValueError("lines must look like 40-80, from 1, end not before start")
        start, end = int(match.group(1)), min(int(match.group(2)), len(lines))
    rows: list[str] = []
    size = 0
    stopped = 0
    for n in range(start, end + 1):
        row = number_line(n, lines[n - 1])
        size += len(row.encode()) + 1
        if len(rows) >= MAX_LINES or size > MAX_BYTES:
            stopped = n
            break
        rows.append(row)
    head = f"{rel} ({len(lines)} lines)"
    if stopped:
        rows.append(f"[cut at line {stopped}, continue with lines={stopped}-{end}]")
    return head + "\n" + "\n".join(rows)


def _check_unchanged(ctx: ToolContext, rel: str, target: Path) -> None:
    # same rule as validate_plan: unread files and files changed after the read are off limits
    if rel not in ctx.reads:
        raise ValueError(f"refusing to change unread file: {rel}, read_file it first")
    if _sha(target.read_bytes()) != ctx.reads[rel]:
        raise ValueError(f"file changed after read: {rel}, read_file it again")


def _write_file(ctx: ToolContext, args: dict[str, Any]) -> str:
    target, rel = _guarded(ctx, args["path"])
    if rel == "." or target.is_dir():
        raise ValueError(f"not a file path: {rel}")
    content = args["content"]
    existing = target.read_bytes() if target.exists() else b""
    if target.exists():
        _check_unchanged(ctx, rel, target)
    # a file that used CRLF keeps it, otherwise a rewrite would turn every line into a diff
    if b"\r\n" in existing and "\r\n" not in content:
        content = content.replace("\n", "\r\n")
    data = content.encode("utf-8")
    if len(data) > MAX_WRITE_BYTES:
        raise ValueError(f"content over {MAX_WRITE_BYTES} bytes, split the file")
    target.parent.mkdir(parents=True, exist_ok=True)
    # bytes in, the same bytes on disk and in the hash: write_text would turn \n into \r\n on windows
    target.write_bytes(data)
    # what we just wrote counts as read, so a follow-up edit does not need a second read_file
    ctx.reads[rel] = _sha(data)
    return f"wrote {rel} ({args['content'].count(chr(10)) + 1} lines)"


def _edit_file(ctx: ToolContext, args: dict[str, Any]) -> str:
    target, rel = _guarded(ctx, args["path"])
    if not target.is_file():
        raise ValueError(f"not a file: {rel}")
    _check_unchanged(ctx, rel, target)
    old, new = args["old"], args["new"]
    if not old:
        raise ValueError("old must not be empty, use write_file for new content")
    text = target.read_bytes().decode("utf-8")
    # the model writes \n, the file may use \r\n: both texts are fitted to the file, its endings stay as they are
    eol = "\r\n" if "\r\n" in text else "\n"
    old, new = (s.replace("\r\n", "\n").replace("\n", eol) for s in (old, new))
    count = text.count(old)
    if count == 0:
        raise ValueError("old text not found, copy it exactly from read_file without the line prefix")
    if count > 1:
        raise ValueError(f"old text matches {count} places, add neighbouring lines to make it unique")
    data = text.replace(old, new, 1).encode("utf-8")
    if len(data) > MAX_WRITE_BYTES:
        raise ValueError(f"result over {MAX_WRITE_BYTES} bytes")
    target.write_bytes(data)
    ctx.reads[rel] = _sha(data)
    return f"edited {rel}"


def _iter_files(ctx: ToolContext, base: Path) -> Iterator[Path]:
    root = ctx.root.resolve()
    if base.is_file():
        yield base
        return
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            rel = path.relative_to(root).as_posix()
            if _is_protected_path(rel):
                continue
            # a file symlink may point out of the jail, os.walk only guards directory links
            if path.is_symlink() and root not in path.resolve().parents:
                continue
            yield path


def _grep(ctx: ToolContext, args: dict[str, Any]) -> str:
    try:
        rx = re.compile(args["pattern"], re.IGNORECASE if args.get("ignore_case") else 0)
    except re.error as exc:
        raise ValueError(f"bad pattern: {exc}") from exc
    base, _ = _guarded(ctx, args.get("path", "."))
    name_glob = args.get("glob", "*")
    hits: list[str] = []
    for path in _iter_files(ctx, base):
        if not fnmatch.fnmatch(path.name, name_glob) or path.stat().st_size > MAX_GREP_FILE_BYTES:
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue
        rel = _rel(ctx, path)
        for n, line in enumerate(_lines(data), 1):
            if rx.search(line):
                hits.append(f"{rel}:{number_line(n, line[:GREP_LINE_MAX])}")
                if len(hits) >= MAX_HITS:
                    return "\n".join(hits) + f"\n[stopped at {MAX_HITS} hits, narrow the pattern or path]"
    return "\n".join(hits) if hits else "no matches"


def _glob(ctx: ToolContext, args: dict[str, Any]) -> str:
    pattern = args["pattern"]
    if pattern.startswith("/") or ".." in pattern.replace("\\", "/").split("/"):
        raise ValueError("pattern must be relative and stay inside the worktree")
    root = ctx.root.resolve()
    found: list[str] = []
    for path in sorted(root.glob(pattern)):
        if not path.is_file() or (path.resolve() != path and root not in path.resolve().parents):
            continue
        rel = path.relative_to(root).as_posix()
        if SKIP_DIRS & set(rel.split("/")) or _is_protected_path(rel):
            continue
        found.append(rel)
        if len(found) >= MAX_LISTED:
            found.append(f"[stopped at {MAX_LISTED}, narrow the pattern]")
            break
    return "\n".join(found) if found else "no files"


def _list_dir(ctx: ToolContext, args: dict[str, Any]) -> str:
    target, rel = _guarded(ctx, args.get("path", "."), read=True)
    if not target.is_dir():
        raise ValueError(f"not a directory: {rel}")
    entries = sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name))
    names = [p.name + ("/" if p.is_dir() else "") for p in entries if p.name not in SKIP_DIRS]
    if len(names) > MAX_LISTED:
        names = names[:MAX_LISTED] + [f"[stopped at {MAX_LISTED}]"]
    return "\n".join(names) if names else "empty"


def register_fs(registry: Registry) -> None:
    # one place that knows the file tool set, chat and tests share it
    registry.add(Tool("read_file", "numbered lines 'n:hash  text', args.lines like 40-80",
                      {"path": Param(str, "relative path"), "lines": Param(str, "range a-b", False)}, _read_file))
    registry.add(Tool("write_file", "create a file, or overwrite one you have read",
                      {"path": Param(str, "relative path"), "content": Param(str, "full text")}, _write_file))
    registry.add(Tool("edit_file", "replace one unique exact text in a file you have read",
                      {"path": Param(str, "relative path"), "old": Param(str, "exact text"),
                       "new": Param(str, "replacement")}, _edit_file))
    registry.add(Tool("grep", "regex search, returns path:line:hash  text",
                      {"pattern": Param(str, "regex"), "path": Param(str, "dir or file", False),
                       "glob": Param(str, "file name filter like *.py", False),
                       "ignore_case": Param(bool, "case-insensitive", False)}, _grep))
    registry.add(Tool("glob", "files by pattern like src/**/*.py", {"pattern": Param(str, "glob")}, _glob))
    registry.add(Tool("list_dir", "entries of a directory, folders end with /",
                      {"path": Param(str, "relative dir", False)}, _list_dir))
