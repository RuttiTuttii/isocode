"""tools that talk to the person: show_user, ask_user, todo_write, remember and recall."""

from __future__ import annotations

import json
import re
from typing import Any

from harness.stream import redact
from harness.tools.fs import _RANGE, _guarded, _lines, _sha
from harness.tools.memory import SCOPES
from harness.tools.registry import Param, Registry, Tool, ToolContext
from harness.tools.store import strip_ansi

KINDS = ("terminal", "file:new", "file:excerpt", "diff", "output")
MAX_SHOWN_LINES = 400
MAX_QUESTIONS = 6
MAX_OPTIONS = 8
MAX_TODOS = 30
TODO_STATES = ("pending", "in_progress", "completed")
_OUT_REF = re.compile(r"^(?:out#)?\d+$")


def _pick_range(args: dict[str, Any], total: int) -> list[int]:
    # which 1-based line numbers to show, grep is handled by the caller because it needs the text
    chosen = [k for k in ("lines", "tail") if k in args]
    if len(chosen) > 1:
        raise ValueError("pass only one of lines, tail, grep")
    if "lines" in args:
        match = _RANGE.match(args["lines"])
        if match is None or int(match.group(1)) < 1 or int(match.group(2)) < int(match.group(1)):
            raise ValueError("lines must look like 40-80")
        return list(range(int(match.group(1)), min(int(match.group(2)), total) + 1))
    if "tail" in args:
        if args["tail"] < 1:
            raise ValueError("tail must be at least 1")
        return list(range(max(1, total - args["tail"] + 1), total + 1))
    return list(range(1, total + 1))


def _show_user(ctx: ToolContext, args: dict[str, Any]) -> str:
    # the text is copied here, on the core side: the model passes a reference and never retypes it
    src = args["src"].strip()
    if "grep" in args and ("lines" in args or "tail" in args):
        raise ValueError("pass only one of lines, tail, grep")
    kind = args.get("kind")
    if kind is not None and kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if _OUT_REF.match(src):
        entry = ctx.store.get(src)
        raw, source, sha = entry.lines, entry.id, ""
        kind = kind or "terminal"
    else:
        target, rel = _guarded(ctx, src)
        if not target.is_file():
            raise ValueError(f"not a file: {rel}")
        data = target.read_bytes()
        if b"\0" in data[:8192]:
            raise ValueError(f"binary file: {rel}")
        raw, source, sha = _lines(data), rel, _sha(data)
        kind = kind or "file:excerpt"
    if "grep" in args:
        try:
            rx = re.compile(args["grep"], re.IGNORECASE)
        except re.error as exc:
            raise ValueError(f"bad pattern: {exc}") from exc
        numbers = [n for n, line in enumerate(raw, 1) if rx.search(strip_ansi(line))]
    else:
        numbers = _pick_range(args, len(raw))
    if not numbers:
        raise ValueError("nothing to show for that selection")
    cut = len(numbers) > MAX_SHOWN_LINES
    numbers = numbers[:MAX_SHOWN_LINES]
    # secrets are scrubbed, colors stay: the ui renders ansi itself
    payload = {
        "kind": kind, "title": args.get("title", source), "source": source, "sha": sha,
        "numbers": numbers, "lines": [redact(raw[n - 1]) for n in numbers], "truncated": cut,
    }
    ctx.notify("snippet", payload)
    note = f", cut at {MAX_SHOWN_LINES} lines" if cut else ""
    return f"shown to the person: {source} lines {numbers[0]}-{numbers[-1]} ({len(numbers)} lines{note})"


def _check_questions(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_QUESTIONS:
        raise ValueError(f"questions must be a list of 1..{MAX_QUESTIONS} items")
    seen: set[str] = set()
    for q in raw:
        if not isinstance(q, dict) or not isinstance(q.get("id"), str) or not isinstance(q.get("prompt"), str):
            raise ValueError("each question needs string id and prompt")
        if q["id"] in seen:
            raise ValueError(f"duplicate question id: {q['id']}")
        seen.add(q["id"])
        options = q.get("options", [])
        if not isinstance(options, list) or len(options) > MAX_OPTIONS:
            raise ValueError(f"options must be a list of at most {MAX_OPTIONS}")
        for opt in options:
            if not isinstance(opt, dict) or not isinstance(opt.get("value"), str) or not isinstance(opt.get("label"), str):
                raise ValueError("each option needs string value and label")
    return raw


def _ask_user(ctx: ToolContext, args: dict[str, Any]) -> str:
    if ctx.ask is None:
        raise ValueError("nobody can answer right now: pick a reasonable option and say what you assumed")
    questions = _check_questions(args["questions"])
    answers = ctx.ask(questions)
    if answers is None:
        return "the person skipped the questions"
    return json.dumps(answers, ensure_ascii=False)


def _todo_write(ctx: ToolContext, args: dict[str, Any]) -> str:
    items = args["items"]
    if not isinstance(items, list) or len(items) > MAX_TODOS:
        raise ValueError(f"items must be a list of at most {MAX_TODOS}")
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("content"), str) or item.get("status") not in TODO_STATES:
            raise ValueError(f"each item needs a string content and status in {', '.join(TODO_STATES)}")
    if sum(1 for i in items if i["status"] == "in_progress") > 1:
        raise ValueError("only one item can be in_progress")
    ctx.todos[:] = [{"content": i["content"], "status": i["status"]} for i in items]
    ctx.notify("todo", {"items": list(ctx.todos)})
    done = sum(1 for i in items if i["status"] == "completed")
    return f"todo updated: {len(items)} items, {done} done"


def _todo_read(ctx: ToolContext, args: dict[str, Any]) -> str:
    if not ctx.todos:
        return "the todo list is empty"
    return "\n".join(f"{n}. [{i['status']}] {i['content']}" for n, i in enumerate(ctx.todos, 1))


def _remember(ctx: ToolContext, args: dict[str, Any]) -> str:
    scope = args["scope"]
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {', '.join(SCOPES)}")
    store = ctx.memory.get(scope)
    if store is None:
        raise ValueError(f"{scope} memory is switched off")
    quote = args.get("quote", "").strip()
    source, message_id = "inferred", -1
    if quote:
        # a quote is only trusted when it really is a piece of something the person typed
        texts = ctx.user_texts()
        hits = [i for i, t in enumerate(texts) if quote in t]
        if len(quote) < 3 or not hits:
            raise ValueError("quote is not an exact piece of the person's messages: pass their words as typed, or omit quote")
        source, message_id = "user_said", hits[-1]
    entry = store.add(args["text"], source, quote, message_id, ctx.chat if source == "user_said" else "")
    ctx.notify("memory_saved", {"id": entry.id, "scope": entry.scope, "source": entry.source, "text": entry.text,
                               "quote": entry.quote, "chat": entry.chat})
    kind = "the person's words" if entry.source == "user_said" else "your own inference"
    return f"remembered {entry.id} ({scope}, {kind})"


def _recall(ctx: ToolContext, args: dict[str, Any]) -> str:
    scopes = [args["scope"]] if "scope" in args else list(SCOPES)
    words = [w for w in re.findall(r"\w+", args.get("query", "").lower()) if len(w) > 2]
    rows: list[tuple[int, str]] = []
    for scope in scopes:
        store = ctx.memory.get(scope)
        for entry in store.list() if store else []:
            haystack = f"{entry.text} {entry.quote}".lower()
            score = sum(w in haystack for w in words)
            # an empty query lists everything, otherwise at least one word has to hit
            if score or not words:
                tag = "user" if entry.source == "user_said" else "inferred"
                rows.append((score, f"{entry.id} [{scope}, {tag}] {entry.text}"))
    rows.sort(key=lambda r: -r[0])
    return "\n".join(r for _, r in rows[:20]) or "nothing remembered for that"


def register_interact(registry: Registry) -> None:
    registry.add(Tool(
        "show_user", "show the person a piece of an output (out#N) or a file, copied by the core, not retyped by you",
        {"src": Param(str, "out#N or relative file path"), "lines": Param(str, "range a-b", False),
         "tail": Param(int, "last N lines", False), "grep": Param(str, "regex", False),
         "kind": Param(str, "terminal|file:new|file:excerpt|diff|output", False),
         "title": Param(str, "short label", False)}, _show_user))
    registry.add(Tool(
        "ask_user", "ask the person questions: [{id, prompt, options: [{value, label}]}], answers come back as {id: value}",
        {"questions": Param(list, "1..6 questions")}, _ask_user))
    registry.add(Tool(
        "todo_write", "replace the task list: [{content, status: pending|in_progress|completed}], one in_progress at most",
        {"items": Param(list, "all items")}, _todo_write))
    registry.add(Tool("todo_read", "show the current task list, for example after a long stretch of work", {}, _todo_read))
    registry.add(Tool(
        "remember", "save a lasting fact. scope global (about the person) or project. pass quote only if it is their exact words",
        {"scope": Param(str, "global|project"), "text": Param(str, "the fact"),
         "quote": Param(str, "exact words of the person", False)}, _remember))
    registry.add(Tool(
        "recall", "search saved memory", {"query": Param(str, "words", False), "scope": Param(str, "global|project", False)},
        _recall))
