"""text protocol for tool calls, a model answers with fenced tool blocks or plain text."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

# one call per block: ```tool {"tool": "read_file", "args": {"path": "a.py"}} ```
_BLOCK = re.compile(r"```tool[ \t]*\r?\n(.*?)```", re.DOTALL)


# a model that drifts to its own native syntax (deepseek DSML, xml invoke, openai-style function_call) would
# otherwise look like a final answer: the turn would end with the raw markup printed as the reply
_FOREIGN = re.compile(r"(?i)DSML|<\s*/?\s*(?:tool_call|function_call|invoke|antml:)|\"function_call\"|\binvoke name=")


class ToolFormatError(ValueError):
    # the message goes back to the model verbatim, so it must say what to fix
    pass


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any] = field(default_factory=dict)


def parse_tool_calls(text: str, max_calls: int = 8) -> list[ToolCall]:
    # no tool block means the model is answering the user, an empty list is the normal end of a turn
    calls: list[ToolCall] = []
    blocks = _BLOCK.findall(text)
    if not blocks and _FOREIGN.search(text):
        raise ToolFormatError(
            "that looks like a tool call in another syntax. use exactly a fenced block: "
            '```tool\n{"tool": "<name>", "args": {...}}\n```'
        )
    for raw in blocks:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ToolFormatError(f"tool block is not valid json: {exc}") from exc
        if not isinstance(data, dict) or not isinstance(data.get("tool"), str) or not data["tool"]:
            raise ToolFormatError('tool block needs {"tool": "<name>", "args": {...}}')
        args = data.get("args", {})
        if not isinstance(args, dict):
            raise ToolFormatError("tool args must be a json object")
        calls.append(ToolCall(data["tool"], args))
    if len(calls) > max_calls:
        raise ToolFormatError(f"too many tool calls in one turn: {len(calls)}, the limit is {max_calls}")
    return calls


def format_result(name: str, ok: bool, text: str) -> str:
    # what the model reads back, one header line so failures are impossible to miss
    return f"[tool {name}: {'ok' if ok else 'error'}]\n{text}"
