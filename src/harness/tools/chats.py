"""past chats: every chat is kept in the project database, searchable by words and readable by line range."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from harness.db import connect, init_db
from harness.stream import redact
from harness.tools.registry import Param, Registry, Tool, ToolContext
from harness.tools.store import number_line, strip_ansi

PREFIX = "chat:"
AGENT_ROLE = "CHAT"
# one message in the stored copy: a tool result can be tens of kilobytes, search and reading need far less
MAX_STORED_CHARS = 6000
MAX_LINES_PER_MESSAGE = 40
MAX_LINE_CHARS = 300
DEFAULT_OPEN = "1-120"
MAX_OPEN_LINES = 400
MAX_HITS = 15


def normalize(chat_id: str) -> str:
    chat_id = chat_id.strip()
    if not re.fullmatch(r"(chat:)?[0-9a-f]{4,16}", chat_id):
        raise ValueError(f"bad chat id: {chat_id!r}, expected chat:xxxxxxxx")
    return chat_id if chat_id.startswith(PREFIX) else PREFIX + chat_id


def _or_query(text: str) -> str:
    # natural questions rarely have every word in one message, so terms are alternatives and bm25 sorts them
    terms = [t for t in re.findall(r"\w+", text, flags=re.UNICODE) if len(t) > 1]
    return " OR ".join(f'"{t}"*' for t in terms[:12])


class ChatStore:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        init_db(self.db_path)

    @contextmanager
    def _db(self) -> Iterator[Any]:
        # one short transaction, closed at the end: an open handle would lock the project folder on windows
        conn = connect(self.db_path)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def new_session() -> str:
        return PREFIX + uuid.uuid4().hex[:8]

    def record(self, session: str, role: str, content: str, tool_name: str | None = None) -> None:
        text = redact(content)
        if len(text) > MAX_STORED_CHARS:
            text = text[:MAX_STORED_CHARS] + f"\n[stored copy cut, {len(content) - MAX_STORED_CHARS} more characters]"
        with self._db() as conn:
            conn.execute("INSERT INTO messages(task_id, session_id, agent_role, role, content, tool_name) VALUES (NULL, ?, ?, ?, ?, ?)",
                         (session, AGENT_ROLE, role, text, tool_name))

    def sessions(self, limit: int = 30) -> list[dict[str, Any]]:
        sql = (
            "SELECT session_id, MIN(created_at) AS started, MAX(created_at) AS last, COUNT(*) AS messages,"
            " (SELECT content FROM messages f WHERE f.session_id = m.session_id AND f.role = 'user' ORDER BY f.id LIMIT 1) AS first_user"
            " FROM messages m WHERE session_id LIKE ? AND agent_role = ? GROUP BY session_id ORDER BY MAX(id) DESC LIMIT ?"
        )
        with self._db() as conn:
            rows = conn.execute(sql, (PREFIX + "%", AGENT_ROLE, limit)).fetchall()
        return [{"id": r["session_id"], "started": r["started"], "last": r["last"], "messages": r["messages"],
                 "title": " ".join((r["first_user"] or "").split())[:80]} for r in rows]

    def _rows(self, session: str) -> list[Any]:
        with self._db() as conn:
            return conn.execute("SELECT id, role, tool_name, content FROM messages WHERE session_id = ? AND agent_role = ? ORDER BY id",
                                (session, AGENT_ROLE)).fetchall()

    def transcript(self, session: str) -> tuple[list[str], dict[int, int]]:
        # readable lines of a whole chat plus the first line number of every message, for search hits
        lines: list[str] = []
        first: dict[int, int] = {}
        for row in self._rows(session):
            first[row["id"]] = len(lines) + 1
            label = f"[{row['role']}{' ' + row['tool_name'] if row['tool_name'] else ''}]"
            body = strip_ansi(row["content"]).splitlines() or [""]
            shown = body[:MAX_LINES_PER_MESSAGE]
            for i, text in enumerate(shown):
                lines.append(f"{label if i == 0 else '   '} {text[:MAX_LINE_CHARS]}".rstrip())
            if len(body) > MAX_LINES_PER_MESSAGE:
                lines.append(f"    [... {len(body) - MAX_LINES_PER_MESSAGE} more lines]")
        return lines, first

    def search(self, query: str, exclude: str = "", limit: int = 8) -> list[dict[str, Any]]:
        match = _or_query(query)
        if not match:
            return []
        sql = (
            "SELECT m.id, m.session_id, m.role, m.tool_name, m.created_at,"
            " snippet(messages_fts, 0, '[', ']', '...', 14) AS snippet"
            " FROM messages_fts JOIN messages m ON m.id = messages_fts.rowid"
            " WHERE messages_fts MATCH ? AND m.session_id LIKE ? AND m.agent_role = ? AND m.session_id != ?"
            " ORDER BY bm25(messages_fts) LIMIT ?"
        )
        with self._db() as conn:
            rows = conn.execute(sql, (match, PREFIX + "%", AGENT_ROLE, exclude, limit * 4)).fetchall()
        hits: list[dict[str, Any]] = []
        per_chat: dict[str, int] = {}
        cache: dict[str, dict[int, int]] = {}
        for row in rows:
            session = row["session_id"]
            if per_chat.get(session, 0) >= 2:
                continue
            per_chat[session] = per_chat.get(session, 0) + 1
            if session not in cache:
                cache[session] = self.transcript(session)[1]
            hits.append({"chat": session, "when": row["created_at"], "role": row["role"], "tool": row["tool_name"] or "",
                         "snippet": " ".join(row["snippet"].split()), "line": cache[session].get(row["id"], 1)})
            if len(hits) >= limit:
                break
        return hits

    def delete(self, session: str) -> int:
        with self._db() as conn:
            return conn.execute("DELETE FROM messages WHERE session_id = ? AND agent_role = ?", (session, AGENT_ROLE)).rowcount


def register_chats(registry: Registry, store: ChatStore, current: str) -> None:
    def chat_search(ctx: ToolContext, args: dict[str, Any]) -> str:
        limit = args.get("limit", 6)
        if not 1 <= limit <= MAX_HITS:
            raise ValueError(f"limit must be 1..{MAX_HITS}")
        hits = store.search(args["query"], exclude=current, limit=limit)
        if not hits:
            return "no past chats match, try other words"
        rows = []
        for h in hits:
            start = max(1, h["line"] - 3)
            who = h["role"] + (f" {h['tool']}" if h["tool"] else "")
            rows.append(f"{h['chat']} {h['when'][:16]} {who}: {redact(h['snippet'])[:220]}\n   open: chat_open {h['chat']} lines={start}-{start + 25}")
        return "\n".join(rows)

    def chat_open(ctx: ToolContext, args: dict[str, Any]) -> str:
        session = normalize(args["chat"])
        if session == current:
            raise ValueError("that is the current chat, its messages are already in your context")
        lines, _ = store.transcript(session)
        if not lines:
            raise ValueError(f"unknown chat {session}, find one with chat_search")
        match = re.fullmatch(r"(\d+)-(\d+)", args.get("lines", DEFAULT_OPEN))
        if match is None or int(match.group(1)) < 1 or int(match.group(2)) < int(match.group(1)):
            raise ValueError("lines must look like 40-80")
        start, end = int(match.group(1)), min(int(match.group(2)), len(lines), int(match.group(1)) + MAX_OPEN_LINES - 1)
        body = "\n".join(number_line(n, lines[n - 1]) for n in range(start, end + 1)) if start <= len(lines) else "(past the end)"
        tail = f"\n[more: lines {end + 1}-{len(lines)}]" if end < len(lines) else ""
        return f"{session} ({len(lines)} lines)\n{body}{tail}"

    registry.add(Tool("chat_search", "search past chats of this project by words, returns chat ids with a ready chat_open call",
                      {"query": Param(str, "words"), "limit": Param(int, "1..15, default 6", False)}, chat_search))
    registry.add(Tool("chat_open", "read a slice of a past chat by line range, found with chat_search",
                      {"chat": Param(str, "chat id like chat:1a2b3c4d"), "lines": Param(str, "range a-b, default 1-120", False)}, chat_open))
