"""apply_patch: a unified diff over one or more files, checked in full in memory before anything is written."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from harness.tools.fs import MAX_WRITE_BYTES, _check_unchanged, _guarded, _sha
from harness.tools.registry import Param, Registry, Tool, ToolContext

MAX_PATCH_CHARS = 400_000
MAX_PATCH_FILES = 50
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_NULL = "/dev/null"


@dataclass
class Hunk:
    number: int
    header: str
    old_start: int
    lines: list[tuple[str, str]] = field(default_factory=list)
    # the "\ No newline at end of file" marker: which side it belongs to
    no_eol_new: bool = False


@dataclass
class FilePatch:
    old: str | None
    new: str | None
    hunks: list[Hunk] = field(default_factory=list)


def _path(raw: str) -> str | None:
    raw = raw.split("\t")[0].strip()
    if len(raw) >= 2 and raw[0] == raw[-1] == '"':
        raw = raw[1:-1]
    return None if raw == _NULL else raw


def _strip_prefix(old: str | None, new: str | None) -> tuple[str | None, str | None]:
    # git writes a/path and b/path, a plain diff does not: the prefixes go only when they are the git pair
    if old and new and old.startswith("a/") and new.startswith("b/"):
        return old[2:], new[2:]
    if old and new is None and old.startswith("a/"):
        return old[2:], None
    if new and old is None and new.startswith("b/"):
        return None, new[2:]
    return old, new


def parse_patch(patch: str) -> list[FilePatch]:
    lines = patch.replace("\r\n", "\n").split("\n")
    while lines and not lines[-1]:
        lines.pop()
    files: list[FilePatch] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith(("rename from", "rename to", "copy from", "copy to")):
            raise ValueError("renames and copies are not supported in apply_patch, use move_path")
        if line.startswith(("GIT binary patch", "Binary files")):
            raise ValueError("binary patches are not supported")
        if line.startswith("@@"):
            raise ValueError(f"patch line {i + 1}: a hunk without a --- and +++ file header")
        if line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            old, new = _strip_prefix(_path(line[4:]), _path(lines[i + 1][4:]))
            if old is None and new is None:
                raise ValueError(f"patch line {i + 1}: both sides are /dev/null")
            fp = FilePatch(old, new)
            i += 2
            while i < len(lines) and lines[i].startswith("@@"):
                i = _parse_hunk(lines, i, fp)
            files.append(fp)
            continue
        i += 1
    if not files:
        raise ValueError("no file changes found: expected a unified diff with --- and +++ headers and @@ hunks")
    return files


def _parse_hunk(lines: list[str], i: int, fp: FilePatch) -> int:
    match = _HUNK.match(lines[i])
    if match is None:
        raise ValueError(f"patch line {i + 1}: bad hunk header {lines[i][:60]!r}, expected @@ -a,b +c,d @@")
    hunk = Hunk(len(fp.hunks) + 1, lines[i].split(" @@")[0] + " @@", int(match.group(1)))
    i += 1
    while i < len(lines):
        line = lines[i]
        if line.startswith(("@@", "diff --git ")) or (line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ ")):
            break
        if line.startswith("\\"):
            if hunk.lines and hunk.lines[-1][0] in " +":
                hunk.no_eol_new = True
        elif line[:1] in (" ", "+", "-"):
            hunk.lines.append((line[0], line[1:]))
        elif line == "":
            # editors and models often strip the single space of an empty context line
            hunk.lines.append((" ", ""))
        else:
            raise ValueError(f"patch line {i + 1}: every hunk line starts with a space, + or -, got {line[:60]!r}")
        i += 1
    if not hunk.lines:
        raise ValueError(f"hunk {hunk.number} of {fp.new or fp.old} is empty")
    fp.hunks.append(hunk)
    return i


def _locate(lines: list[str], old: list[str], expected: int, cursor: int) -> int | None:
    # the hunk goes where it says if the lines match there, else to the only match after the previous hunk
    if not old:
        return min(max(expected, cursor), len(lines))
    n = len(old)
    for loose in (False, True):
        key = (lambda s: s.rstrip()) if loose else (lambda s: s)
        want = [key(s) for s in old]
        found = [p for p in range(cursor, len(lines) - n + 1) if [key(s) for s in lines[p:p + n]] == want]
        if not found:
            continue
        if expected in found:
            return expected
        # the numbers are wrong and the text sits in several places: guessing could patch the wrong one
        if len(found) > 1:
            raise ValueError("ambiguous")
        return found[0]
    return None


def _mismatch(lines: list[str], old: list[str]) -> str:
    stripped = {s.rstrip() for s in lines}
    for n, text in enumerate(old, 1):
        if text.rstrip() not in stripped:
            return f"line {n} of the hunk is not in the file: {text[:80]!r}"
    return "every line exists in the file, but not together in this order"


def apply_hunks(text: str, fp: FilePatch, rel: str) -> tuple[str, int, int]:
    # returns the new text and the numbers of added and removed lines
    eol = "\r\n" if "\r\n" in text else "\n"
    norm = text.replace("\r\n", "\n")
    lines = norm.split("\n")
    eof_nl = True
    if lines and lines[-1] == "":
        lines.pop()
    else:
        eof_nl = not norm
    cursor = shift = added = removed = 0
    for hunk in fp.hunks:
        old = [t for op, t in hunk.lines if op in " -"]
        new = [t for op, t in hunk.lines if op in " +"]
        base = hunk.old_start - 1 if old else hunk.old_start
        try:
            pos = _locate(lines, old, base + shift, cursor)
        except ValueError:
            raise ValueError(f"{rel}: hunk {hunk.number} ({hunk.header}) matches several places and its line numbers do not point at one, add more context lines") from None
        if pos is None:
            raise ValueError(
                f"{rel}: hunk {hunk.number} ({hunk.header}) does not match the file, {_mismatch(lines, old)}. "
                "read_file the file again and rebuild the patch from its exact lines. nothing was written"
            )
        lines[pos:pos + len(old)] = new
        shift = pos - base + len(new) - len(old)
        cursor = pos + len(new)
        added += sum(1 for op, _ in hunk.lines if op == "+")
        removed += sum(1 for op, _ in hunk.lines if op == "-")
        if cursor >= len(lines):
            if hunk.no_eol_new:
                eof_nl = False
            elif any(op == "+" for op, _ in hunk.lines):
                eof_nl = True
    out = "\n".join(lines) + ("\n" if eof_nl and lines else "")
    return out.replace("\n", eol) if eol == "\r\n" else out, added, removed


def _apply_patch(ctx: ToolContext, args: dict[str, Any]) -> str:
    patch = args["patch"]
    if len(patch) > MAX_PATCH_CHARS:
        raise ValueError(f"patch is over {MAX_PATCH_CHARS} characters, split it into several calls")
    files = parse_patch(patch)
    if len(files) > MAX_PATCH_FILES:
        raise ValueError(f"patch touches {len(files)} files, at most {MAX_PATCH_FILES} per call")
    # rel -> new text, None means delete; nothing is on disk until the whole patch has been checked
    state: dict[str, str | None] = {}
    notes: list[str] = []
    for fp in files:
        if fp.old is not None and fp.new is not None and fp.old != fp.new:
            raise ValueError(f"patch renames {fp.old} to {fp.new}: renames are not supported, use move_path")
        rel_arg = fp.new if fp.new is not None else fp.old
        target, rel = _guarded(ctx, rel_arg or "")
        if rel == "." or target.is_dir():
            raise ValueError(f"not a file path: {rel}")
        exists = state[rel] is not None if rel in state else target.exists()
        if fp.old is None:
            if exists:
                raise ValueError(f"patch creates {rel} but it already exists, use a change patch or edit_file")
            text = ""
        else:
            if not exists:
                raise ValueError(f"patch changes {rel} but it does not exist")
            if rel in state:
                text = state[rel] or ""
            else:
                _check_unchanged(ctx, rel, target)
                text = target.read_bytes().decode("utf-8")
        if fp.hunks:
            text, plus, minus = apply_hunks(text, fp, rel)
        else:
            plus = minus = 0
            if fp.old is not None and fp.new is not None:
                raise ValueError(f"{rel}: the patch has no hunks")
        if fp.new is None:
            if text.strip():
                raise ValueError(f"{rel}: a deleting patch must remove every line, {len(text.splitlines())} lines would be left. use delete_path to remove the file")
            state[rel] = None
            notes.append(f"deleted {rel}")
        else:
            if len(text.encode("utf-8")) > MAX_WRITE_BYTES:
                raise ValueError(f"{rel}: result over {MAX_WRITE_BYTES} bytes, nothing was written")
            state[rel] = text
            verb = "created" if fp.old is None else "changed"
            notes.append(f"{verb} {rel} ({len(fp.hunks)} hunks, +{plus} -{minus})")
    for rel, text in state.items():
        target = _guarded(ctx, rel)[0]
        if text is None:
            if target.exists():
                target.unlink()
            ctx.reads.pop(rel, None)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        data = text.encode("utf-8")
        target.write_bytes(data)
        # what we wrote counts as read, same as write_file
        ctx.reads[rel] = _sha(data)
    return "patch applied: " + "; ".join(notes)


def register_patch(registry: Registry) -> None:
    registry.add(Tool(
        "apply_patch", "apply a unified diff (--- and +++ headers, @@ hunks, /dev/null to create or delete) to one or more "
        "files, all checked before any write. files you change must have been read. best for edits across several files",
        {"patch": Param(str, "unified diff text")}, _apply_patch))
