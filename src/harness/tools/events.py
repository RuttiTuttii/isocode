"""event stream for the desktop ui: ndjson events on stdout, json commands on stdin, one long-lived chat."""

from __future__ import annotations

import json
import queue
import re
import sys
import threading
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TextIO

from harness.providers.base import ProviderError
from harness.tools import attachments as att
from harness.tools.codemode import code_mode_blocker
from harness.tools.files import complete_files
from harness.tools.inputs import InputError, expand_input
from harness.tools.loop import ChatLoopError, ChatStopped
from harness.tools.session import ChatSession

STREAM_VERSION = 1
MODES = ("strict", "direct")
BUILTINS = (
    ("context", "show what fills the context window"),
    ("compact", "summarize the older messages"),
    ("compact-model", "choose the model that writes the summary"),
    ("skills", "list the skills"),
    ("code-mode", "let the model work through python scripts, on or off"),
)


class EventWriter:
    # one json object per line, same envelope as `harness stream`: v, seq, ts, type; a lock keeps lines whole across threads
    def __init__(self, stream: TextIO):
        self._stream = stream
        self._lock = threading.Lock()
        self._seq = 0
        # the reader of our stdout is gone (the window was closed): the chat ends instead of writing into the void
        self.broken = False

    def emit(self, type_: str, **fields: Any) -> None:
        with self._lock:
            self._seq += 1
            event = {"v": STREAM_VERSION, "seq": self._seq, "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                     "type": type_, **fields}
            try:
                self._stream.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
                self._stream.flush()
            except (OSError, ValueError):
                self.broken = True


def slash_items(session: ChatSession) -> list[dict[str, Any]]:
    # what the palette behind "/" offers: skills (with their load cost), the person's commands, built-ins
    items: list[dict[str, Any]] = []
    for skill in session.skills.skills:
        if skill.status in ("on", "off"):
            items.append({"kind": "skill", "name": f"skill:{skill.name}", "description": skill.description,
                          "tokens": skill.body_tokens, "disabled": skill.status == "off"})
    for name, (description, _) in sorted(session.commands.items()):
        items.append({"kind": "command", "name": name, "description": description or "command"})
    items.extend({"kind": "builtin", "name": name, "description": text} for name, text in BUILTINS)
    return items


def _note_event(writer: EventWriter, note: str) -> None:
    # expand_input reports what it did in words, the ui wants typed events
    if m := re.fullmatch(r"skill (.+) loaded", note):
        writer.emit("skill_loaded", name=m.group(1))
    elif m := re.fullmatch(r"attached (.+)", note):
        writer.emit("attached", path=m.group(1))
    elif m := re.fullmatch(r"command /(.+)", note):
        writer.emit("command_used", name=m.group(1))
    else:
        writer.emit("notice", level="info", message=note)


def run_events(
    make_session: Callable[[Callable[[str, dict[str, Any]], None], Callable[[list[dict[str, Any]]], dict[str, str] | None],
                            Callable[[], tuple[str, str] | None]], ChatSession],
    make_runner: Callable[[str], Any],
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
) -> int:
    stdin = stdin or sys.stdin
    writer = EventWriter(stdout or sys.stdout)
    answers: queue.Queue[dict[str, Any]] = queue.Queue()
    choices: queue.Queue[dict[str, Any]] = queue.Queue()
    commands: queue.Queue[dict[str, Any]] = queue.Queue()
    cancel = threading.Event()
    holder: dict[str, ChatSession] = {}

    def observer(kind: str, payload: dict[str, Any]) -> None:
        writer.emit(kind, **payload)

    def ask(questions: list[dict[str, Any]]) -> dict[str, str] | None:
        # the loop thread waits here until the person answers in the ui, a stop frees it
        qid = uuid.uuid4().hex[:8]
        writer.emit("ask_requested", id=qid, questions=questions)
        while not cancel.is_set() and not writer.broken:
            try:
                item = answers.get(timeout=0.25)
            except queue.Empty:
                continue
            if item.get("id") == qid:
                value = item.get("answers")
                return value if isinstance(value, dict) else None
            writer.emit("notice", level="warn", message=f"answer for an unknown question {item.get('id')!r}, still waiting for {qid}")
        return None

    def choose() -> tuple[str, str] | None:
        # the first compaction asks which model writes the summary: the plaque in the ui answers with compact_choice
        s = holder["s"]
        try:
            others = [m for m in s.loop.gateway.available_models(s.provider) if m != s.loop.model][:7]
        except Exception:
            others = []
        writer.emit("compact_choice_requested", provider=s.provider, current=s.loop.model, models=[s.loop.model, *others])
        while not cancel.is_set() and not writer.broken:
            try:
                item = choices.get(timeout=0.25)
            except queue.Empty:
                continue
            model = item.get("model")
            return (str(item.get("provider") or s.provider), model) if isinstance(model, str) and model else None
        return None

    session = make_session(observer, ask, choose)
    holder["s"] = session
    loop = session.loop
    loop.cancel = cancel

    def context() -> None:
        writer.emit("context", report=loop.context_report().as_dict())

    def reader() -> None:
        # commands that must act while a turn runs are handled here, the rest wait for the main thread
        for line in iter(stdin.readline, ""):
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
                name = cmd["cmd"]
            except (ValueError, KeyError, TypeError):
                writer.emit("notice", level="error", message="bad command line, expected json with a cmd field")
                continue
            if name == "stop":
                cancel.set()
            elif name == "answer":
                answers.put(cmd)
            elif name == "compact_choice":
                choices.put(cmd)
            elif name == "context":
                context()
            elif name == "slash":
                writer.emit("slash", items=slash_items(holder["s"]))
            elif name == "files":
                query = str(cmd.get("query", ""))
                writer.emit("files", query=query, items=complete_files(Path(holder["s"].registry.ctx.root), query))
            elif name in ("send", "compact", "set_mode", "set_code_mode", "quit"):
                if name == "quit":
                    # a turn waiting on ask_user or a tool would hold the queue: quitting stops it first
                    cancel.set()
                commands.put(cmd)
            else:
                writer.emit("notice", level="error", message=f"unknown command: {name}")
        # end of input: the window is gone, a pending question or turn must not keep the process alive
        cancel.set()
        commands.put({"cmd": "quit"})

    def turn(text: str, prepared: att.Prepared | None = None) -> None:
        cancel.clear()
        started = time.monotonic()
        tin, tout, tweighted = loop.prompt_tokens, loop.completion_tokens, loop.weighted_tokens
        status, error = "ok", ""
        prepared = prepared or att.Prepared()
        extra = {"attachments": prepared.saved} if prepared.saved else {}
        writer.emit("turn_started", text=text, **extra)
        try:
            expanded, notes = expand_input(text, session.registry.ctx, session.skills, session.commands)
            for note in notes:
                _note_event(writer, note)
            # attached files go to the model after the typed text, the typed text itself stays what was typed
            if prepared.extra_text:
                expanded = f"{expanded}\n\n{prepared.extra_text}".strip()
            loop.send(text, expanded if expanded != text else None, images=prepared.images)
        except InputError as exc:
            status, error = "error", str(exc)
            writer.emit("notice", level="error", message=error)
        except ChatStopped:
            status = "stopped"
        except (ChatLoopError, ProviderError) as exc:
            status, error = "error", str(exc)
        except Exception as exc:  # a bug must reach the person as an error, not kill the chat process
            status, error = "error", f"{type(exc).__name__}: {exc}"
        writer.emit("turn_finished", status=status, error=error, seconds=round(time.monotonic() - started, 1),
                    tokens_in=loop.prompt_tokens - tin, tokens_out=loop.completion_tokens - tout,
                    tokens_weighted=loop.weighted_tokens - tweighted,
                    cost_multiplier=loop.multiplier_for(loop.model), model=loop.model)
        context()

    def builtin(word: str, rest: str, text: str) -> None:
        writer.emit("turn_started", text=text)
        if word == "compact":
            try:
                writer.emit("notice", level="info", message=loop.compact(rest))
            except ChatLoopError as exc:
                writer.emit("notice", level="warn", message=str(exc))
        elif word == "compact-model":
            # forget the saved choice: the plaque with the models comes up before the next compaction
            loop.compact_target = None
            writer.emit("notice", level="info", message="the model for summaries will be asked before the next compaction")
        elif word == "skills":
            rows = [f"/skill:{s.name} [{s.status}] {s.description}" for s in session.skills.skills]
            writer.emit("notice", level="info", message="\n".join(rows) or "no skills found")
        writer.emit("turn_finished", status="ok", error="", seconds=0.0, tokens_in=0, tokens_out=0, model=loop.model)
        context()

    writer.emit("chat_started", chat=session.session_id, mode=session.mode, tools="native" if loop.native else "text",
                provider=session.provider, model=loop.model, window=loop.window, history=session.chats is not None,
                mcp=len(session.manager.specs), skills=sum(1 for s in session.skills.skills if s.status == "on"),
                code_mode=loop.code_mode)
    for note in session.notices:
        writer.emit("notice", level="warn", message=note)
    writer.emit("slash", items=slash_items(session))
    context()
    threading.Thread(target=reader, daemon=True).start()

    try:
        while not writer.broken:
            cmd = commands.get()
            name = cmd.get("cmd")
            if name == "quit":
                break
            if name == "send":
                effort = cmd.get("effort")
                if isinstance(effort, str):
                    loop.reasoning_effort = effort.strip()
                text = str(cmd.get("text", "")).strip()
                if m := re.fullmatch(r"/code-mode(?:\s+(on|off))?", text):
                    # a built-in of the palette: no model turn, but the ui waits for a closed one
                    on = (not loop.code_mode) if m.group(1) is None else m.group(1) == "on"
                    reason = loop.set_code_mode(on)
                    writer.emit("turn_started", text=text)
                    writer.emit("code_mode_changed", on=loop.code_mode, reason=reason)
                    writer.emit("notice", level="warn" if reason else "info",
                                message=reason or f"code mode {'on' if loop.code_mode else 'off'}")
                    writer.emit("turn_finished", status="ok", error="", seconds=0.0, tokens_in=0, tokens_out=0, model=loop.model)
                    continue
                if m := re.fullmatch(r"/(context|compact|compact-model|skills)(?:\s+(.*))?", text, re.S):
                    # the other built-ins of the palette: the ui sends them as text, the model never sees them
                    builtin(m.group(1), (m.group(2) or "").strip(), text)
                    continue
                try:
                    # limits are checked before anything is saved or sent, a refused message never reaches the model
                    prepared = att.prepare(Path(session.registry.ctx.root), session.session_id, cmd.get("attachments"))
                except (InputError, OSError) as exc:
                    # a closed turn, so the ui stops waiting; the loop never saw the message
                    writer.emit("turn_started", text=text)
                    writer.emit("turn_finished", status="error", error=f"message not sent: {exc}", seconds=0.0,
                                tokens_in=0, tokens_out=0, model=loop.model)
                    continue
                if text or prepared.saved:
                    turn(text, prepared)
                else:
                    writer.emit("notice", level="error", message="empty message")
            elif name == "compact":
                try:
                    loop.compact(str(cmd.get("focus", "")))
                except ChatLoopError as exc:
                    writer.emit("notice", level="warn", message=str(exc))
                context()
            elif name == "set_mode":
                mode = cmd.get("mode")
                if mode not in MODES:
                    writer.emit("notice", level="error", message="mode must be strict or direct")
                    continue
                try:
                    runner = make_runner(mode)
                    runner.start()
                except RuntimeError as exc:
                    writer.emit("notice", level="error", message=str(exc))
                    continue
                # jobs run inside the old runner, they end with it
                session.jobs.close()
                try:
                    session.runner.stop()
                except Exception:
                    pass
                session.runner, session.registry.ctx.runner, session.mode = runner, runner, mode
                writer.emit("mode_changed", mode=mode)
                if loop.code_mode and (why := code_mode_blocker(runner)):
                    # scripts need a channel the new sandbox cannot give: back to plain tool calls, said out loud
                    loop.set_code_mode(False)
                    writer.emit("code_mode_changed", on=False, reason=why)
            elif name == "set_code_mode":
                want = cmd.get("on")
                if not isinstance(want, bool):
                    writer.emit("notice", level="error", message="set_code_mode needs on: true or false")
                    continue
                reason = loop.set_code_mode(want)
                writer.emit("code_mode_changed", on=loop.code_mode, reason=reason)
    finally:
        session.close()
    return 0
