"""sub-agents: agent_run starts a child chat loop with a clean context, the parent gets its final report."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING, Any

from harness.providers.base import ProviderError
from harness.stream import redact
from harness.tools.registry import Param, Registry, Tool, ToolContext

if TYPE_CHECKING:
    from harness.tools.loop import ChatLoop

KINDS = ("explore", "general")
# explore reads only: files (pictures and pdf included), git history, diagnostics (a linter run, no file changes)
# and the web when it is switched on
EXPLORE_TOOLS = ("read_file", "grep", "glob", "list_dir", "git_status", "git_diff", "git_log", "web_fetch", "web_search", "diagnostics",
                 "read_output")
# a child never talks to the person, keeps no memory or todo list and cannot start children: depth is one
# (run_script belongs to the parent's code mode: a child works with plain tool calls)
CHILD_DENIED = ("ask_user", "show_user", "remember", "recall", "todo_write", "todo_read", "agent_run", "run_script")
# events of a child that reach the ui, tagged with its agent_id
FORWARDED = ("tool_call_started", "tool_call_finished", "text_delta")
# a report longer than this goes to the output store, the parent gets a preview and a ref
INLINE_MAX_CHARS = 6000
PREVIEW_CHARS = 1500
MAX_DESCRIPTION = 80

CHILD_RULES = """you are a sub-agent: a parent agent gave you one task and sees only your last message.
- you have a clean context, work only on this task and do not ask questions, decide and go.
- finish with a final report in plain text: what you found or did, with file paths and line numbers. keep it short and concrete.
"""
EXPLORE_RULE = "- you can only read: you cannot change files or run commands, only diagnostics runs a linter.\n"


class AgentError(RuntimeError):
    # a child that did not finish, the text goes back to the parent as the tool error
    pass


class AgentHub:
    # owns the child runs of one chat: ids, the tool sets and the usage hand-over to the parent loop
    def __init__(self) -> None:
        self.parent: ChatLoop | None = None
        self._seq = 0
        self._lock = threading.Lock()

    def _next_id(self) -> str:
        with self._lock:
            self._seq += 1
            return f"a{self._seq}"

    def _child_registry(self, parent: ChatLoop, kind: str, child_ctx: ToolContext) -> Registry:
        if kind == "explore":
            return parent.registry.derive(child_ctx, allow=EXPLORE_TOOLS, deny=CHILD_DENIED)
        return parent.registry.derive(child_ctx, deny=CHILD_DENIED)

    def run(self, args: dict[str, Any]) -> str:
        from harness.tools.loop import NATIVE_PROMPT, SYSTEM_PROMPT, ChatLoop, ChatLoopError, ChatStopped

        parent = self.parent
        if parent is None:
            raise AgentError("agent_run is not bound to a chat loop")
        description = " ".join(str(args["description"]).split())[:MAX_DESCRIPTION]
        prompt = str(args["prompt"]).strip()
        kind = args.get("kind", "general")
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        if not description or not prompt:
            raise ValueError("description and prompt must not be empty")
        model = str(args.get("model") or parent.model)
        agent_id = self._next_id()
        calls = 0

        def observer(event: str, payload: dict[str, Any]) -> None:
            nonlocal calls
            if event not in FORWARDED:
                return
            if event == "tool_call_started":
                calls += 1
            parent._notify(event, {**payload, "agent_id": agent_id})

        pctx = parent.registry.ctx
        # own reads and todos, shared root, output store and runner; no memory, no way to ask the person
        ctx = ToolContext(root=pctx.root, store=pctx.store, runner=pctx.runner, ask=None, memory={})
        registry = self._child_registry(parent, kind, ctx)
        system = (NATIVE_PROMPT if parent.native else SYSTEM_PROMPT) + CHILD_RULES + (EXPLORE_RULE if kind == "explore" else "")
        child = ChatLoop(
            gateway=parent.gateway, provider=parent.provider, model=model, registry=registry, system_prompt=system,
            native=parent.native, max_steps=parent.max_steps, max_tokens=parent.max_tokens, observer=observer,
            skills=parent.skills if kind == "general" else None, window=parent.window, auto_compact=parent.auto_compact,
            mcp=parent.mcp, cancel=parent.cancel,
            # the person's reasoning effort and model prices hold for the helpers too
            model_multiplier=parent.model_multiplier, model_multipliers=dict(parent.model_multipliers),
            reasoning_effort=parent.reasoning_effort,
        )
        parent._notify("agent_started", {"agent_id": agent_id, "description": description, "kind": kind, "model": model})
        started = time.monotonic()
        error, text = "", ""
        try:
            text = child.send(prompt)
        except ChatStopped:
            error = "stopped by the person"
        except (ChatLoopError, ProviderError) as exc:
            error = str(exc)
        except Exception as exc:  # a bug in a child must reach the parent as text, not kill the parent
            error = f"{type(exc).__name__}: {exc}"
        seconds = round(time.monotonic() - started, 1)
        # the tokens are billed even when the child failed halfway
        tokens = parent.record_agent_usage(child.usage_log, agent_id)
        summary = " ".join(redact(error or text).split())[:200]
        parent._notify("agent_finished", {
            "agent_id": agent_id, "ok": not error, "summary": summary, "tool_calls": calls, "tokens": tokens,
            "tokens_in": child.prompt_tokens, "tokens_out": child.completion_tokens, "seconds": seconds, "error": redact(error)[:300],
        })
        stats = f"[agent {agent_id} {kind}: {calls} tool calls, {tokens} tokens, {seconds} s]"
        if error:
            raise AgentError(f"agent failed: {error}\n{stats}")
        if len(text) > INLINE_MAX_CHARS:
            entry = pctx.store.put(f"agent {agent_id}: {description}", text, exit_code=0, duration_ms=int(seconds * 1000))
            text = (f"{text[:PREVIEW_CHARS]}\n[report is {len(text)} chars, full text in {entry.id}: "
                    f"read_output(ref, lines|tail|grep)]")
        return f"{text}\n{stats}"


def register_agents(registry: Registry) -> AgentHub:
    hub = AgentHub()
    registry.agents = hub
    registry.add(Tool(
        "agent_run",
        "run a sub-agent on a separate task with a clean context, returns its final report. several calls in one "
        "answer run in parallel. kind explore only reads (files, git, web), general has all your tools",
        {"description": Param(str, "3-6 words"), "prompt": Param(str, "the full task, the agent knows nothing else"),
         "kind": Param(str, "explore or general, default general", False), "model": Param(str, "model name, default yours", False)},
        lambda ctx, args: hub.run(args),
    ))
    return hub
