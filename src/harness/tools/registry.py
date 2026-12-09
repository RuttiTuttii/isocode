"""tool registry, schema check and dispatch, errors come back as results and never raise."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness.mcp.types import ToolResult
from harness.providers.base import ImagePart, ToolSpec
from harness.sandbox.types import SandboxRunner
from harness.tools.memory import MemoryStore
from harness.tools.protocol import ToolCall
from harness.tools.store import OutputStore


_JSON_TYPES = {str: "string", int: "integer", bool: "boolean", list: "array", dict: "object"}


class ToolFailure(Exception):
    # a tool failure whose text is already the whole message: the registry does not prefix it with the class name
    pass


@dataclass
class ToolContext:
    # what every tool may touch: the worktree jail, the output store and the files already read
    root: Path
    store: OutputStore
    # path -> sha256 at read time, edits are refused for unread or changed files
    reads: dict[str, str] = field(default_factory=dict)
    # where commands run: sandbox in strict mode, the local backend in direct mode, none means no `run`
    runner: SandboxRunner | None = None
    # (event_type, payload) hook for the ui timeline, the chat loop wires it
    emit: Callable[[str, dict[str, Any]], None] | None = None
    # asks the person a form and returns {question id: answer}, None when nobody can answer
    ask: Callable[[list[dict[str, Any]]], dict[str, str] | None] | None = None
    # what the person typed so far, memory checks quotes against it before calling them their words
    user_texts: Callable[[], list[str]] = field(default=lambda: [])
    # scope name -> store, missing scope means that kind of memory is off
    memory: dict[str, MemoryStore] = field(default_factory=dict)
    # the current todo list, replaced whole on every todo_write
    todos: list[dict[str, str]] = field(default_factory=list)
    # id of the running chat (chat:xxxxxxxx), empty when history is off
    chat: str = ""
    # pictures a tool wants the model to see, the chat loop moves them into the next message
    images: list[ImagePart] = field(default_factory=list)

    def notify(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.emit is not None:
            self.emit(event_type, payload)


@dataclass
class Param:
    type: type | tuple[type, ...]
    doc: str
    required: bool = True


@dataclass
class Tool:
    name: str
    doc: str
    params: dict[str, Param]
    fn: Callable[[ToolContext, dict[str, Any]], str]


class Registry:
    def __init__(self, ctx: ToolContext):
        self.ctx = ctx
        self._tools: dict[str, Tool] = {}
        # set by register_agents: the sub-agent runner the loop binds itself to
        self.agents: Any = None
        # set by register_codemode: the script runner behind run_script, which is added to the tools only in code mode
        self.scripts: Any = None

    def derive(self, ctx: ToolContext, allow: Iterable[str] | None = None, deny: Iterable[str] = ()) -> Registry:
        # a registry over the same tool objects with another context, for sub-agents: allow is a whitelist
        # (None keeps everything), deny always wins
        child = Registry(ctx)
        allowed = None if allow is None else set(allow)
        for name, tool in self._tools.items():
            if (allowed is None or name in allowed) and name not in set(deny):
                child._tools[name] = tool
        return child

    def add(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def names(self) -> list[str]:
        return sorted(self._tools)

    def has(self, name: str) -> bool:
        return name in self._tools

    def get(self, name: str) -> Tool:
        return self._tools[name]

    def remove(self, name: str) -> None:
        self._tools.pop(name, None)

    def prompt(self, only: Iterable[str] | None = None) -> str:
        # short on purpose: name, one line, params, this text rides in every request. `only` limits it to some tools
        lines = ["tools (answer with a ```tool block holding {\"tool\": name, \"args\": {...}}):"]
        keep = None if only is None else set(only)
        for tool in self._tools.values():
            if keep is not None and tool.name not in keep:
                continue
            params = ", ".join(f"{k}{'' if p.required else '?'}" for k, p in tool.params.items())
            # a doc of several lines (run_script lists the functions) keeps its lines under the tool's own
            lines.append(f"- {tool.name}({params}): " + tool.doc.replace("\n", "\n  "))
        return "\n".join(lines)

    def specs(self, only: Iterable[str] | None = None) -> list[ToolSpec]:
        # json schemas for native tool calling, built from the same Param table the checker uses
        out = []
        keep = None if only is None else set(only)
        for tool in self._tools.values():
            if keep is not None and tool.name not in keep:
                continue
            props: dict[str, dict[str, Any]] = {}
            for key, param in tool.params.items():
                kind = param.type[0] if isinstance(param.type, tuple) else param.type
                props[key] = {"type": _JSON_TYPES[kind], "description": param.doc}
                if kind is list:
                    # lists here hold small objects (questions, todo items), their shape is checked by the tool itself
                    props[key]["items"] = {"type": "object"}
            required = [k for k, p in tool.params.items() if p.required]
            out.append(ToolSpec(name=tool.name, description=tool.doc,
                                parameters={"type": "object", "properties": props, "required": required}))
        return out

    def call(self, call: ToolCall) -> ToolResult:
        tool = self._tools.get(call.name)
        if tool is None:
            return ToolResult(tool=call.name, ok=False, error=f"unknown tool: {call.name}")
        error = self._check(tool, call.args)
        if error:
            return ToolResult(tool=call.name, ok=False, error=error)
        try:
            return ToolResult(tool=call.name, ok=True, result=tool.fn(self.ctx, call.args))
        except ToolFailure as exc:
            return ToolResult(tool=call.name, ok=False, error=str(exc))
        except Exception as exc:
            # a failing tool is information for the model, not a reason to kill the chat
            return ToolResult(tool=call.name, ok=False, error=f"{type(exc).__name__}: {exc}")

    @staticmethod
    def _check(tool: Tool, args: dict[str, Any]) -> str:
        unknown = sorted(set(args) - set(tool.params))
        if unknown:
            return f"unknown args for {tool.name}: {', '.join(unknown)}"
        for key, param in tool.params.items():
            if key not in args:
                if param.required:
                    return f"missing arg for {tool.name}: {key}"
                continue
            value = args[key]
            # bool is an int in python, a flag passed where a number is expected is a mistake
            if isinstance(value, bool) and param.type is not bool:
                return f"bad type for {tool.name}.{key}"
            if not isinstance(value, param.type):
                return f"bad type for {tool.name}.{key}"
        return ""
