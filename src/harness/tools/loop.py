"""chat loop: the model asks for tools in text, the core runs them and feeds the results back."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from harness.mcp.types import ToolResult
from harness.providers.base import ChatMessage, ChatRequest
from harness.skills import SkillManager
from harness.stream import clip_lines, redact
from harness.tools.memory import memory_block
from harness.tools.protocol import ToolCall, ToolFormatError, format_result, parse_tool_calls
from harness.tools.registry import Registry

MAX_STEPS = 20
MAX_FORMAT_ERRORS = 3
# one result in the history, bigger ones are cut, the full text stays in the output store
MAX_RESULT_CHARS = 30_000

_RULES = """- read a file before you edit or overwrite it. edit_file takes one exact unique piece of text.
- run returns only a short stub. use read_output(ref, lines|tail|grep) when you need details.
- to show the person output or code, call show_user with a reference (out#N or a file path and lines). never retype it.
- ask_user for choices only you cannot make. remember only lasting facts, and pass quote only with their exact words.
"""

# text mode: the model asks for tools in fenced blocks, works with any model
SYSTEM_PROMPT = (
    """you work inside a project folder and can use tools.
- to use a tool, answer with a fenced block and nothing else of value after it:
```tool
{"tool": "read_file", "args": {"path": "src/a.py"}}
```
- several blocks in one answer run in order. you get the results in the next message.
"""
    + _RULES
    + "- when the task is done, answer in plain text without a tool block.\n"
)

# native mode: tools come as schemas in the request, the prompt only keeps the working rules
NATIVE_PROMPT = (
    "you work inside a project folder and can use tools.\n" + _RULES + "- when the task is done, answer in plain text without calling a tool.\n"
)


class ChatLoopError(RuntimeError):
    # the loop gave up, the message says why and how far it got
    pass


@dataclass
class ChatLoop:
    gateway: Any
    provider: str
    model: str
    registry: Registry
    # empty picks the prompt that fits the mode
    system_prompt: str = ""
    # native: tools travel as schemas and calls come back structured; text: fenced blocks, any model
    native: bool = False
    max_steps: int = MAX_STEPS
    max_tokens: int = 4096
    # optional (event_type, payload) hook, same shapes as Hub.observer so the ui timeline reuses its blocks
    observer: Callable[[str, dict[str, Any]], None] | None = None
    history: list[ChatMessage] = field(default_factory=list)
    # only what the person typed, tool results and format errors are also user-role messages but not theirs
    typed: list[str] = field(default_factory=list)
    # skills whose one-line listing rides in the system prompt, the full text comes through skill_load
    skills: SkillManager | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def _notify(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.observer is None:
            return
        try:
            self.observer(event_type, payload)
        except Exception:
            # a broken listener must never stop the agent
            pass

    def __post_init__(self) -> None:
        # tools reach the timeline and the person's words through the loop that owns them
        ctx = self.registry.ctx
        if ctx.emit is None:
            ctx.emit = self._notify
        ctx.user_texts = lambda: list(self.typed)

    def _messages(self) -> list[ChatMessage]:
        prompt = self.system_prompt or (NATIVE_PROMPT if self.native else SYSTEM_PROMPT)
        # in native mode the schemas already describe the tools, listing them again would only cost tokens
        listing = "" if self.native else self.registry.prompt()
        skills = self.skills.block() if self.skills else ""
        system = "\n".join(p for p in (prompt, listing, skills, memory_block(self.registry.ctx.memory)) if p)
        return [ChatMessage(role="system", content=system), *self.history]

    def send(self, text: str, expanded: str | None = None) -> str:
        # one user turn: loops until the model answers without a tool call. `text` is what the person typed,
        # `expanded` is what the model gets (a skill, a command or attached files): quotes are checked against
        # the typed text only, otherwise the content of an attached file could pass as the person's words
        self.typed.append(text)
        self.history.append(ChatMessage(role="user", content=expanded if expanded is not None else text))
        format_errors = 0
        for _ in range(self.max_steps):
            resp = self.gateway.chat(
                self.provider,
                ChatRequest(
                    messages=self._messages(), model=self.model, max_tokens=self.max_tokens,
                    tools=self.registry.specs() if self.native else [],
                ),
            )
            self.prompt_tokens += resp.prompt_tokens
            self.completion_tokens += resp.completion_tokens
            self._notify("usage", {"input": resp.prompt_tokens, "output": resp.completion_tokens, "model": resp.model})
            if self.native:
                self.history.append(ChatMessage(role="assistant", content=resp.text, tool_calls=resp.tool_calls))
                if not resp.tool_calls:
                    return resp.text
                # every call gets exactly one answer by id, a provider rejects a history with a dangling call
                for call in resp.tool_calls:
                    body = self._run(ToolCall(call.name, call.args), bad_args=call.error)
                    self.history.append(ChatMessage(role="tool", content=body, tool_call_id=call.id))
                continue
            self.history.append(ChatMessage(role="assistant", content=resp.text))
            try:
                calls = parse_tool_calls(resp.text)
            except ToolFormatError as exc:
                format_errors += 1
                if format_errors >= MAX_FORMAT_ERRORS:
                    raise ChatLoopError(f"model kept breaking the tool format: {exc}") from exc
                self.history.append(ChatMessage(role="user", content=f"[format error] {exc}. fix the block and try again."))
                continue
            format_errors = 0
            if not calls:
                return resp.text
            results = []
            for call in calls:
                results.append(self._run(call))
            self.history.append(ChatMessage(role="user", content="\n\n".join(results)))
        raise ChatLoopError(f"step limit reached ({self.max_steps}) without a final answer")

    def _run(self, call: ToolCall, bad_args: str = "") -> str:
        # observed wrapper around one tool call, the registry itself never raises
        call_id = uuid.uuid4().hex[:8]
        args_text = redact(json.dumps(call.args, default=str, ensure_ascii=False))[:200]
        self._notify("tool_call_started", {"call_id": call_id, "server": "builtin", "tool": call.name, "args": args_text})
        started = time.monotonic()
        if bad_args:
            # the model sent arguments that are not a json object, tell it instead of running with empty ones
            result = ToolResult(tool=call.name, ok=False, error=f"bad arguments: {bad_args}")
        else:
            result = self.registry.call(call)
        body = result.result if result.ok else result.error
        text = body if isinstance(body, str) else json.dumps(body, default=str, ensure_ascii=False)
        self._notify(
            "tool_call_finished",
            {
                "call_id": call_id,
                "server": "builtin",
                "tool": call.name,
                "ok": result.ok,
                "fallback": False,
                "error": redact(result.error)[:200],
                "result": clip_lines(text, max_lines=8, max_chars=160),
                "duration_ms": int((time.monotonic() - started) * 1000),
            },
        )
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + f"\n[cut at {MAX_RESULT_CHARS} chars, ask for a narrower slice]"
        return format_result(call.name, result.ok, text)
