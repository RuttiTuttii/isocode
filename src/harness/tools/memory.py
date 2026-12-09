"""persistent memory: two scopes, every entry keeps where it came from and what the person said."""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from harness.stream import redact

SCOPES = ("global", "project")
MAX_TEXT = 500
MAX_ENTRIES = 200
# the person typed it, or the agent concluded it: the ui must never mix the two up
SOURCES = ("user_said", "inferred")


@dataclass
class MemoryEntry:
    id: str
    scope: str
    text: str
    source: str
    # the person's exact words, set only for user_said
    quote: str = ""
    # index of the person's message in the chat, -1 when the entry is inferred or added by hand
    message_id: int = -1
    created_at: float = 0.0
    enabled: bool = True
    # the chat the quote came from (chat:xxxxxxxx), so the ui can open the source message; empty when typed by hand
    chat: str = ""


class MemoryStore:
    # one json file per scope, small enough to rewrite whole on every change
    def __init__(self, path: str | Path, scope: str):
        if scope not in SCOPES:
            raise ValueError(f"unknown memory scope: {scope}")
        self.path = Path(path)
        self.scope = scope

    def _load(self) -> list[MemoryEntry]:
        if not self.path.is_file():
            return []
        return [MemoryEntry(**row) for row in json.loads(self.path.read_text(encoding="utf-8"))]

    def _mark_path(self) -> Path:
        return self.path.with_name(self.path.stem + ".last_id")

    def _high_water(self) -> int:
        try:
            return int(self._mark_path().read_text(encoding="utf-8").strip() or 0)
        except (OSError, ValueError):
            return 0

    def _save(self, entries: list[MemoryEntry]) -> None:
        # write next to the file and swap, a crash must not leave half a memory behind
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(e) for e in entries], ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)
        top = max((int(e.id[1:]) for e in entries if e.id[1:].isdigit()), default=0)
        if top > self._high_water():
            self._mark_path().write_text(str(top), encoding="utf-8")

    def list(self, enabled_only: bool = True) -> list[MemoryEntry]:
        return [e for e in self._load() if e.enabled or not enabled_only]

    def add(self, text: str, source: str, quote: str = "", message_id: int = -1, chat: str = "") -> MemoryEntry:
        text = text.strip()
        if not text or len(text) > MAX_TEXT:
            raise ValueError(f"memory text must be 1..{MAX_TEXT} chars")
        if source not in SOURCES:
            raise ValueError(f"unknown source: {source}")
        # keys and tokens must never be written down, the file is meant to be read and edited by people
        if redact(text) != text:
            raise ValueError("text looks like a secret, memory does not store those")
        entries = self._load()
        for existing in entries:
            if existing.text == text:
                return existing
        if len(entries) >= MAX_ENTRIES:
            raise ValueError(f"memory is full ({MAX_ENTRIES} entries), the person has to remove some")
        # ids are never reused: a removed p1 must not come back as a different p1 in a quote or a log
        seq = max(max((int(e.id[1:]) for e in entries), default=0), self._high_water()) + 1
        entry = MemoryEntry(f"{self.scope[0]}{seq}", self.scope, text, source, quote, message_id, time.time(), True, chat)
        self._save([*entries, entry])
        return entry

    def update(self, entry_id: str, text: str | None = None, enabled: bool | None = None) -> MemoryEntry:
        entries = self._load()
        for entry in entries:
            if entry.id == entry_id:
                if text is not None:
                    if not text.strip() or len(text) > MAX_TEXT:
                        raise ValueError(f"memory text must be 1..{MAX_TEXT} chars")
                    # a hand edit makes it the person's own entry, the old quote no longer matches the text
                    entry.text, entry.source, entry.quote, entry.message_id, entry.chat = text.strip(), "user_said", "", -1, ""
                if enabled is not None:
                    entry.enabled = enabled
                self._save(entries)
                return entry
        raise KeyError(f"unknown memory entry: {entry_id}")

    def delete(self, entry_id: str) -> None:
        entries = self._load()
        kept = [e for e in entries if e.id != entry_id]
        if len(kept) == len(entries):
            raise KeyError(f"unknown memory entry: {entry_id}")
        self._save(kept)


def memory_block(stores: dict[str, MemoryStore], budget: int = 3000) -> str:
    # what goes into the system prompt, trimmed to a character budget so memory cannot eat the context
    rows: list[str] = []
    used = 0
    for scope in SCOPES:
        store = stores.get(scope)
        for entry in store.list() if store else []:
            tag = "user" if entry.source == "user_said" else "inferred"
            row = f"- {entry.id} [{scope}, {tag}] {entry.text}"
            if used + len(row) > budget:
                rows.append("- [more entries not shown, use recall]")
                return _wrap(rows)
            rows.append(row)
            used += len(row) + 1
    return _wrap(rows) if rows else ""


def _wrap(rows: list[str]) -> str:
    head = ("memory, the person can edit it. entries tagged user hold their words, entries tagged inferred are "
            "your own earlier guesses: never present those as something the person said.")
    return head + "\n" + "\n".join(rows)
