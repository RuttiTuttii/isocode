"""output store, raw tool output lives here and the model only sees stubs and numbered slices."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from harness.stream import redact

# csi sequences (colors, cursor moves), enough for compiler and test-runner output
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
# "out#3", "3" or a whole stub that starts with its ref ("out#3 cmd: ... exit 0"), as models pass it back
_REF = re.compile(r"^\s*(?:out#)?(\d+)(?:\s|$)")

STUB_CMD_MAX = 300
STUB_FAIL_TAIL = 20
# a runaway job must not eat the memory of the whole session
MAX_JOB_LINES = 100_000
CAP_NOTE = "[output capped, the job keeps running but nothing more is stored]"


def strip_ansi(text: str) -> str:
    # the model and grep never see color codes, the ui gets them raw
    return _ANSI.sub("", text)


def line_hash(line: str) -> str:
    # 3 hex chars over the visible line, anchors an edit to content instead of a bare number
    return hashlib.sha1(strip_ansi(line).encode()).hexdigest()[:3]


def number_line(n: int, text: str) -> str:
    # one model-facing row, shared by outputs and file reads so both quote the same way
    return f"{n}:{line_hash(text)}  {redact(strip_ansi(text))}"


@dataclass
class Entry:
    # lines stay raw (ansi kept), numbering is added only when text goes to the model
    id: str
    cmd: str
    exit_code: int | None
    duration_ms: int
    lines: list[str]
    # a background job still writing: exit_code is None until finish
    running: bool = False
    # the last line has no newline yet, the next chunk continues it
    partial: bool = False


class OutputStore:
    # in memory by default, pass a folder to survive between cli invocations
    def __init__(self, root: str | Path | None = None):
        self._root = Path(root) if root is not None else None
        self._entries: dict[str, Entry] = {}
        self._seq = 0
        self._lock = threading.Lock()
        if self._root is not None:
            self._root.mkdir(parents=True, exist_ok=True)
            ids = [int(p.stem) for p in self._root.glob("*.json") if p.stem.isdigit()]
            self._seq = max(ids, default=0)

    def put(self, cmd: str, text: str, exit_code: int | None = None, duration_ms: int = 0) -> Entry:
        # one entry per command or file read, id is what the model quotes back
        # the id is taken and the entry stored under one lock: parallel sub-agents put outputs at the same time
        with self._lock:
            self._seq += 1
            entry = Entry(f"out#{self._seq}", cmd, exit_code, duration_ms, text.split("\n"))
            if text.endswith("\n"):
                entry.lines.pop()
            self._entries[entry.id] = entry
        self._persist(entry)
        return entry

    def _persist(self, entry: Entry) -> None:
        if self._root is not None:
            payload = {"cmd": entry.cmd, "exit_code": entry.exit_code, "duration_ms": entry.duration_ms, "lines": entry.lines}
            (self._root / f"{entry.id[4:]}.json").write_text(json.dumps(payload, ensure_ascii=False))

    def open(self, cmd: str) -> Entry:
        # an entry that is still being written by a background job, saved to disk only when it finishes
        with self._lock:
            self._seq += 1
            entry = Entry(f"out#{self._seq}", cmd, None, 0, [], running=True)
            self._entries[entry.id] = entry
            return entry

    def append(self, ref: str, text: str) -> None:
        # chunks may end mid-line: the open last line is extended in place, so readers never see the list shrink
        entry = self.get(ref)
        if not text:
            return
        with self._lock:
            if len(entry.lines) >= MAX_JOB_LINES:
                if entry.lines[-1] != CAP_NOTE:
                    entry.lines.append(CAP_NOTE)
                    entry.partial = False
                return
            pieces = text.split("\n")
            if entry.partial and entry.lines:
                entry.lines[-1] += pieces.pop(0)
            elif entry.partial:
                entry.partial = False
            ended = text.endswith("\n")
            if ended:
                pieces.pop()
            entry.lines.extend(pieces)
            entry.partial = not ended and bool(pieces or entry.partial)

    def finish(self, ref: str, exit_code: int, duration_ms: int) -> None:
        entry = self.get(ref)
        with self._lock:
            entry.running, entry.partial = False, False
            entry.exit_code, entry.duration_ms = exit_code, duration_ms
        self._persist(entry)

    def get(self, ref: str) -> Entry:
        # accepts "out#3" or "3", unknown ids raise KeyError with a readable text
        match = _REF.match(ref.strip())
        if match is None:
            raise KeyError(f"bad output ref: {ref!r}, expected out#N")
        key = f"out#{match.group(1)}"
        if key not in self._entries and self._root is not None:
            path = self._root / f"{match.group(1)}.json"
            if path.is_file():
                data = json.loads(path.read_text())
                self._entries[key] = Entry(key, data["cmd"], data["exit_code"], data["duration_ms"], data["lines"])
        if key not in self._entries:
            raise KeyError(f"unknown output: {key}")
        return self._entries[key]

    def _slice(self, entry: Entry, start: int, end: int) -> list[tuple[int, str]]:
        # 1-based inclusive range, clamped to the output, empty or reversed ranges are a caller bug
        if start < 1 or end < start:
            raise ValueError(f"bad line range {start}-{end}")
        end = min(end, len(entry.lines))
        return [(n, entry.lines[n - 1]) for n in range(start, end + 1)]

    def numbered(self, ref: str, start: int = 1, end: int | None = None) -> str:
        # model-facing text: "42:a3f  line", a hint only, tools take numbers and anchors, never this text
        entry = self.get(ref)
        rows = self._slice(entry, start, end if end is not None else len(entry.lines))
        return "\n".join(number_line(n, text) for n, text in rows)

    def tail(self, ref: str, n: int = STUB_FAIL_TAIL) -> str:
        # last n lines with their real numbers, so show_user can quote the same range
        entry = self.get(ref)
        return self.numbered(ref, max(1, len(entry.lines) - n + 1), len(entry.lines))

    def grep(self, ref: str, pattern: str, max_hits: int = 50) -> str:
        # case-insensitive regex over visible text, a bad pattern surfaces as ValueError
        try:
            rx = re.compile(pattern, re.IGNORECASE)
        except re.error as exc:
            raise ValueError(f"bad pattern {pattern!r}: {exc}") from exc
        entry = self.get(ref)
        hits = [number_line(n, text) for n, text in enumerate(entry.lines, 1) if rx.search(strip_ansi(text))]
        return "\n".join(hits[:max_hits])

    def ui_lines(self, ref: str, start: int = 1, end: int | None = None) -> list[str]:
        # ui-facing slice: ansi kept for colors, secrets still scrubbed
        entry = self.get(ref)
        rows = self._slice(entry, start, end if end is not None else len(entry.lines))
        return [redact(text) for _, text in rows]

    def stub(self, ref: str) -> str:
        # what the model keeps in context instead of the output; failures get a tail, success does not
        entry = self.get(ref)
        cmd = entry.cmd
        if len(cmd) > STUB_CMD_MAX:
            cmd = f"{cmd[:STUB_CMD_MAX]} [cut, full text in {entry.id}]"
        size = sum(len(line) + 1 for line in entry.lines)
        state = "running" if entry.running else f"exit {entry.exit_code}"
        head = [
            f"{entry.id} cmd: {redact(cmd)}",
            f"{state} | {entry.duration_ms} ms | {len(entry.lines)} lines | {size} bytes",
        ]
        if entry.exit_code not in (0, None):
            head.append(f"tail ({STUB_FAIL_TAIL} lines, exit != 0):\n{self.tail(ref)}")
        return "\n".join(head)
