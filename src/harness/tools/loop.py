"""chat loop: the model asks for tools in text, the core runs them and feeds the results back."""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from harness.config import resolve_multiplier
from harness.mcp.types import ToolResult
from harness.providers.base import ChatMessage, ChatRequest, ChatResponse, ImagePart, ProviderError
from harness.skills import SkillManager
from harness.stream import clip_lines, redact
from harness.tools import compact as cmp
from harness.tools.chats import ChatStore
from harness.tools.codemode import SCRIPT_DENIED, code_mode_blocker
from harness.tools.context import (
    DEFAULT_WINDOW, ContextReport, build_report, coerce_weighted_tokens, keep_recent_for, reserve_for,
)
from harness.tools.memory import memory_block
from harness.tools.protocol import _BLOCK, ToolCall, ToolFormatError, format_result, parse_tool_calls
from harness.tools.registry import Registry
from harness.tools.secretmask import mask_values, secret_values

MAX_STEPS = 20
MAX_FORMAT_ERRORS = 3
# sub-agents running at once when nothing else is configured
DEFAULT_MAX_AGENTS = 3
# one result in the history, bigger ones are cut, the full text stays in the output store
MAX_RESULT_CHARS = 30_000

_RULES = """- read a file before you edit or overwrite it. edit_file takes one exact unique piece of text.
- run returns only a short stub. use read_output(ref, lines|tail|grep) when you need details.
- to show the person output or code, call show_user with a reference (out#N or a file path and lines). never retype it.
- a file you made for the person (report, image, archive) goes to them with send_file(path, note). in text you can link project files as markdown with a relative path: [name](path/to/file).
- ask_user for choices only you cannot make. remember only lasting facts, and pass quote only with their exact words.
"""

# added to the prompt only when agent_run is registered, sub-agents never see it
AGENT_HINT = """- agent_run starts a sub-agent with a clean context on a separate task. use it for independent subtasks and for code
  exploration that would fill your context, not for steps that depend on each other. every call needs the full task in
  prompt, the agent knows nothing else. kind explore only reads, general has all your tools.
- several agent_run calls in one answer run in parallel, so put independent subtasks into one answer. you get only the final report of each.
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


class ImagesRejected(ChatLoopError):
    # the provider refused a request that carried pictures: the person is told, nothing is dropped silently
    pass


class ChatStopped(ChatLoopError):
    # the person pressed stop: the turn ends at the next safe point, nothing is rolled back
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
    weighted_tokens: int = 0
    # cost coefficient for the active model and optional per-model map from provider config
    model_multiplier: float = 1.0
    model_multipliers: dict[str, float] = field(default_factory=dict)
    reasoning_effort: str = ""
    # tokens the model can read at once; compaction starts before the window minus a reserve is reached
    window: int = DEFAULT_WINDOW
    auto_compact: bool = True
    # (provider, model) that writes summaries, None until the person chose or the session fell back to the chat model
    compact_target: tuple[str, str] | None = None
    # asked once, before the first compaction: returns the choice or None for "same as the chat"
    choose_compact_target: Callable[[], tuple[str, str] | None] | None = None
    save_compact_target: Callable[[str, str], None] | None = None
    # lets the meter count the mcp schemas that are known but not in the context
    mcp: Any = None
    # every billed call, chat and compaction alike: a compaction is paid for even though no transcript shows it
    usage_log: list[dict[str, Any]] = field(default_factory=list)
    measured: int = 0
    compactions: int = 0
    # every message of this chat is also written to the project database, so later chats can search it
    chats: ChatStore | None = None
    session: str = ""
    history_failed: bool = False
    # set from another thread to end the running turn at the next step or tool call
    cancel: threading.Event | None = None
    # sub-agents of one answer that run at once, the rest wait in a queue
    max_agents: int = DEFAULT_MAX_AGENTS
    # code mode: the model gets run_script and writes python that calls the tools, set through set_code_mode
    code_mode: bool = False
    # sub-agent threads hand their tokens over while the loop records its own
    _usage_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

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
        ctx.chat = self.session
        if self.registry.agents is not None:
            self.registry.agents.parent = self
        if self.registry.scripts is not None:
            self.registry.scripts.loop = self

    def set_code_mode(self, on: bool) -> str:
        # switches code mode on the fly; returns "" or the reason it cannot be on. the tool set and the prompt of a chat
        # that never turns it on stay exactly as they were
        hub = self.registry.scripts
        if not on:
            if hub is not None:
                hub.uninstall(self.registry)
            self.code_mode = False
            return ""
        if hub is None:
            return "code mode is not wired into this chat"
        reason = code_mode_blocker(self.registry.ctx.runner)
        if reason:
            return reason
        hub.install(self.registry)
        self.code_mode = True
        return ""

    def _model_tool_names(self) -> list[str] | None:
        # in code mode the model sees run_script and the tools a script cannot call, everything else is behind the script
        if not self.code_mode:
            return None
        return [n for n in self.registry.names() if n in SCRIPT_DENIED]

    def _visible_specs(self) -> list[Any]:
        return self.registry.specs(only=self._model_tool_names())

    def _parts(self) -> dict[str, str]:
        prompt = self.system_prompt or (NATIVE_PROMPT if self.native else SYSTEM_PROMPT)
        if self.registry.agents is not None:
            prompt += AGENT_HINT
        if self.code_mode and self.registry.scripts is not None:
            prompt += self.registry.scripts.prompt_hint()
        # in native mode the schemas already describe the tools, listing them again would only cost tokens
        return {
            "prompt": prompt,
            "listing": "" if self.native else self.registry.prompt(only=self._model_tool_names()),
            "skills": self.skills.block() if self.skills else "",
            "memory": memory_block(self.registry.ctx.memory),
        }

    def _messages(self) -> list[ChatMessage]:
        parts = self._parts()
        system = "\n".join(p for p in (parts["prompt"], parts["listing"], parts["skills"], parts["memory"]) if p)
        return [ChatMessage(role="system", content=system), *self.history]

    def context_report(self) -> ContextReport:
        parts = self._parts()
        if self.native:
            tools = {s.name: json.dumps(s.model_dump(), ensure_ascii=False) for s in self._visible_specs()}
        else:
            tools: dict[str, str] = {}
            last = ""
            for line in parts["listing"].splitlines()[1:]:
                if m := re.match(r"^- (\w+)\(", line):
                    last = m.group(1)
                    tools[last] = line
                elif last:
                    # a tool whose doc runs over several lines (run_script) keeps them in its own segment
                    tools[last] += "\n" + line
        deferred = sum(len(json.dumps(tool, ensure_ascii=False)) // 4 for tool in self.mcp.cached_tools()) if self.mcp else 0
        totals: dict[str, dict[str, int]] = {}
        for row in self.usage_log:
            slot = totals.setdefault(row["kind"], {"input": 0, "output": 0, "weighted": 0, "calls": 0})
            slot["input"] += row["input"]
            slot["output"] += row["output"]
            slot["weighted"] += int(row.get("weighted") or (row["input"] + row["output"]))
            slot["calls"] += 1
        stores = self.registry.ctx.memory.values()
        return build_report(
            window=self.window, system_prompt=parts["prompt"], tools=tools,
            mcp_tool_names={"tool_search", "mcp_call", "mcp_servers"} & set(tools),
            skills_block=parts["skills"], skills_count=sum(1 for s in (self.skills.skills if self.skills else []) if s.status == "on" and s.auto),
            memory_block=parts["memory"], memory_count=sum(len(s.list()) for s in stores), messages=self.history,
            measured=self.measured, deferred_mcp=deferred, usage=totals,
            cost_multiplier=self.multiplier_for(self.model),
        )

    def multiplier_for(self, model: str = "") -> float:
        # per-model override wins over the loop's baseline multiplier
        return resolve_multiplier(self.model_multipliers, model or self.model, self.model_multiplier)

    def _log(self, role: str, content: str, tool_name: str | None = None) -> None:
        # the saved copy is a convenience: a full disk or a locked database must never stop the work
        if self.chats is None or not self.session:
            return
        try:
            self.chats.record(self.session, role, content, tool_name)
        except Exception as exc:
            if not self.history_failed:
                self.history_failed = True
                self._notify("history_failed", {"error": f"{type(exc).__name__}: {exc}"})

    def _record_usage(self, resp: ChatResponse, kind: str) -> None:
        weight = self.multiplier_for(resp.model or self.model)
        weighted = coerce_weighted_tokens(resp.prompt_tokens, resp.completion_tokens, weight)
        # sub-agents report from their own threads, so the totals move under one lock
        with self._usage_lock:
            self.prompt_tokens += resp.prompt_tokens
            self.completion_tokens += resp.completion_tokens
            self.weighted_tokens += weighted
            self.usage_log.append({
                "kind": kind, "model": resp.model, "input": resp.prompt_tokens,
                "output": resp.completion_tokens, "weighted": weighted, "multiplier": weight,
            })
            if kind == "chat":
                self.measured = resp.prompt_tokens
        self._notify("usage", {
            "input": resp.prompt_tokens, "output": resp.completion_tokens, "weighted": weighted,
            "multiplier": weight, "model": resp.model, "kind": kind, "window": self.window, "used": self.measured,
        })

    def record_agent_usage(self, rows: list[dict[str, Any]], agent_id: str) -> int:
        # every call of a sub-agent is billed to this chat as kind "agent"; returns the tokens of that agent
        total = 0
        for row in rows:
            # a helper's tokens cost what its model costs, the same price list as the chat itself
            weight = self.multiplier_for(row["model"] or self.model)
            weighted = coerce_weighted_tokens(row["input"], row["output"], weight)
            with self._usage_lock:
                self.prompt_tokens += row["input"]
                self.completion_tokens += row["output"]
                self.weighted_tokens += weighted
                self.usage_log.append({"kind": "agent", "model": row["model"], "input": row["input"], "output": row["output"],
                                       "weighted": weighted, "multiplier": weight, "agent_id": agent_id})
                used = self.measured
            total += row["input"] + row["output"]
            self._notify("usage", {"input": row["input"], "output": row["output"], "weighted": weighted, "multiplier": weight,
                                   "model": row["model"], "kind": "agent", "window": self.window, "used": used,
                                   "agent_id": agent_id})
        return total

    @staticmethod
    def _is_overflow(exc: ProviderError) -> bool:
        return exc.status in (400, 413) and bool(re.search(r"context|too many tokens|maximum.*length|token limit|too long", str(exc), re.I))

    def _take_images(self) -> list[ImagePart]:
        # pictures that tools (read_file) queued during this step
        ctx = self.registry.ctx
        taken, ctx.images[:] = list(ctx.images), []
        return taken

    def _attach_tool_images(self) -> None:
        # a tool result is text, so the pictures follow as their own message right after the results
        pictures = self._take_images()
        if pictures:
            names = ", ".join(i.name or i.mime for i in pictures)
            self.history.append(ChatMessage(role="user", content=f"[picture from read_file: {names}]", images=pictures))

    @staticmethod
    def _is_image_refusal(exc: ProviderError) -> bool:
        # decided by what the provider says about the request, never by the model name
        return exc.status in (400, 415, 422) and bool(re.search(r"image|vision|multimodal|modalit|media", str(exc), re.IGNORECASE))

    def _drop_images(self) -> int:
        # after a refusal the pictures stay out of the history, otherwise every next turn would fail the same way
        dropped = 0
        for i, m in enumerate(self.history):
            if m.images:
                dropped += len(m.images)
                # name, type and size stay in the text, so the model still knows what the picture was
                what = ", ".join(f"{i.name or 'image'} ({i.mime}, {len(i.data) * 3 // 4 // 1024} KB)" for i in m.images)
                note = f"[{len(m.images)} image(s) were not sent: the model does not accept images: {what}]"
                self.history[i] = m.model_copy(update={"images": [], "content": f"{m.content}\n\n{note}".strip()})
        return dropped

    def _ask_model(self, provider: str, request: ChatRequest) -> ChatResponse:
        # with a stop switch the request runs in a helper thread: a stop ends the wait at once instead of after the
        # model's answer (a slow upstream holds a request for a minute); the abandoned answer is dropped unread
        if self.cancel is None:
            return self.gateway.chat(provider, request)
        self._check_cancel()
        box: dict[str, Any] = {}

        def call() -> None:
            try:
                box["resp"] = self.gateway.chat(provider, request)
            except BaseException as exc:  # handed over to the waiting thread as is
                box["error"] = exc

        worker = threading.Thread(target=call, daemon=True, name="chat-request")
        worker.start()
        while worker.is_alive():
            worker.join(0.1)
            if worker.is_alive() and self.cancel.is_set():
                raise ChatStopped("stopped by the person")
        if "error" in box:
            raise box["error"]
        return box["resp"]

    def _chat(self) -> ChatResponse:
        request = ChatRequest(
            messages=self._messages(), model=self.model, max_tokens=self.max_tokens,
            tools=self._visible_specs() if self.native else [],
            reasoning_effort=self.reasoning_effort,
        )
        try:
            return self._ask_model(self.provider, request)
        except ProviderError as exc:
            if any(m.images for m in self.history) and self._is_image_refusal(exc):
                tool_only = all(not m.typed for m in self.history if m.images)
                count = self._drop_images()
                if tool_only:
                    # pictures that a tool queued (read_file) are not the person's message: the text placeholder
                    # replaces them and the step goes on, the model sees the size and the reason
                    return self._ask_model(
                        self.provider,
                        ChatRequest(messages=self._messages(), model=self.model, max_tokens=self.max_tokens,
                                    tools=self.registry.specs() if self.native else []),
                    )
                raise ImagesRejected(
                    f"the model or provider does not accept images ({count} attached), the message was not answered. "
                    f"send it again without pictures or pick a model that sees them. provider said: {str(exc)[:300]}"
                ) from exc
            if not (self.auto_compact and self._is_overflow(exc)):
                raise
            overflow = exc
        # the provider said the context is too long: one compaction, one retry, then the error stands
        try:
            # our estimate said it fits and the provider disagrees, so the estimate is off: keep only a quarter
            self.compact(auto=True, keep_tokens=max(200, self.context_report().used // 4))
        except ChatLoopError:
            # nothing could be compacted, the provider's own error is the honest one
            raise overflow from None
        return self._ask_model(
            self.provider,
            ChatRequest(messages=self._messages(), model=self.model, max_tokens=self.max_tokens,
                        tools=self._visible_specs() if self.native else [],
                        reasoning_effort=self.reasoning_effort),
        )

    def _target(self) -> tuple[str, str]:
        if self.compact_target is None:
            choice = self.choose_compact_target() if self.choose_compact_target else None
            self.compact_target = choice or (self.provider, self.model)
            if choice and self.save_compact_target:
                self.save_compact_target(*choice)
        return self.compact_target

    def compact(self, instructions: str = "", auto: bool = False, keep_tokens: int | None = None) -> str:
        # older messages become one summary, the recent tail stays as it was; the call is billed and logged
        cut = cmp.choose_cut(self.history, keep_recent_for(self.window) if keep_tokens is None else keep_tokens)
        if cut == 0:
            raise ChatLoopError("nothing to compact: the recent messages already fit")
        provider, model = self._target()
        before = self.context_report().used
        old, previous, rest = self.history[:cut], "", self.history[:cut]
        if old and cmp.is_summary(old[0]):
            previous, request = cmp.split_summary(old[0])
            rest = ([ChatMessage(role="user", content=request, typed=True)] if request else []) + old[1:]
        prev_read, prev_modified = cmp.previous_files(previous)
        previous = re.sub(r"^files (read|modified): .*$", "", previous, flags=re.MULTILINE).strip()
        read, modified = cmp.file_ops(rest)
        request = ChatRequest(
            messages=[ChatMessage(role="system", content=cmp.SUMMARY_SYSTEM),
                      ChatMessage(role="user", content=cmp.summarizer_input(rest, previous, instructions))],
            model=model, max_tokens=2048,
        )
        try:
            resp = self.gateway.chat(provider, request, timeout_s=180.0)
        except ProviderError as exc:
            raise ChatLoopError(f"compaction failed: {exc}") from exc
        self._record_usage(resp, "compaction")
        if not resp.text.strip():
            raise ChatLoopError("compaction failed: the summary model returned nothing")
        merged_read = prev_read + [p for p in read if p not in prev_read]
        merged_modified = prev_modified + [p for p in modified if p not in prev_modified]
        self.history = cmp.apply_summary(self.history, cut, cmp.render_summary(resp.text, merged_read, merged_modified))
        self.compactions += 1
        after = self.context_report().used
        self._notify("compaction", {"auto": auto, "before": before, "after": after, "model": f"{provider}/{model}",
                                    "summarized": cut, "count": self.compactions})
        return f"compacted: ~{before} -> ~{after} tokens, {cut} messages summarized by {provider}/{model}"

    def _maybe_compact(self) -> None:
        if not self.auto_compact or self.context_report().used < self.window - reserve_for(self.window):
            return
        try:
            self.compact(auto=True)
        except ChatLoopError as exc:
            # a failed or pointless compaction must not stop the work: the provider's own overflow error is the backstop.
            # "nothing to compact" is not a failure, reporting it on every turn of a small window was only noise
            if not str(exc).startswith("nothing to compact"):
                self._notify("compaction_failed", {"error": str(exc)})

    def _check_cancel(self) -> None:
        if self.cancel is not None and self.cancel.is_set():
            raise ChatStopped("stopped by the person")

    def _memory_entries(self) -> list[dict[str, str]]:
        # what rides in the system prompt this turn, for the "from memory" chip
        rows = []
        for store in self.registry.ctx.memory.values():
            for e in store.list():
                rows.append({"id": e.id, "scope": e.scope, "source": e.source, "text": e.text, "quote": e.quote})
        return rows

    def _say(self, text: str, final: bool) -> None:
        # assistant text for the ui; in text mode the tool blocks are not for the person's eyes
        shown = text if self.native else _BLOCK.sub("", text)
        if shown.strip():
            self._notify("text_delta", {"text": shown.strip(), "final": final})

    def send(self, text: str, expanded: str | None = None, images: list[ImagePart] | None = None) -> str:
        try:
            return self._turn(text, expanded, images)
        except ChatStopped:
            self._mark_stopped()
            raise

    def _mark_stopped(self) -> None:
        # without a mark the next request still ends with the stopped message, and the model finishes the work
        # the person has just cancelled; the note says the request is over, the history stays valid for the wire
        note = "[the person stopped this request; do not resume it unless they ask again]"
        last = self.history[-1] if self.history else None
        if last is not None and last.role == "user":
            self.history[-1] = last.model_copy(update={"content": f"{last.content}\n\n{note}"})
        else:
            self.history.append(ChatMessage(role="user", content=note))

    def _turn(self, text: str, expanded: str | None = None, images: list[ImagePart] | None = None) -> str:
        # one user turn: loops until the model answers without a tool call. `text` is what the person typed,
        # `expanded` is what the model gets (a skill, a command or attached files): quotes are checked against
        # the typed text only, otherwise the content of an attached file could pass as the person's words
        self.typed.append(text)
        images = images or []
        self.history.append(ChatMessage(
            role="user", content=expanded if expanded is not None else text, typed=True, images=list(images),
        ))
        names = ", ".join(i.name or i.mime for i in images)
        self._log("user", f"{text}\n[images: {names}]" if images else text)
        entries = self._memory_entries()
        if entries:
            self._notify("memory_used", {"entries": entries})
        format_errors = 0
        for _ in range(self.max_steps):
            self._check_cancel()
            self._maybe_compact()
            resp = self._chat()
            self._record_usage(resp, "chat")
            if self.native:
                self.history.append(ChatMessage(role="assistant", content=resp.text, tool_calls=resp.tool_calls))
                if resp.text:
                    self._log("assistant", resp.text)
                self._say(resp.text, final=not resp.tool_calls)
                if not resp.tool_calls:
                    return resp.text
                # every call gets exactly one answer by id, a provider rejects a history with a dangling call
                for call in resp.tool_calls:
                    self._log("tool", f"call {json.dumps(call.args, ensure_ascii=False, default=str)}", call.name)
                bodies = self._run_calls([ToolCall(c.name, c.args) for c in resp.tool_calls], [c.error for c in resp.tool_calls])
                for call, body in zip(resp.tool_calls, bodies):
                    self._log("tool", body, call.name)
                    self.history.append(ChatMessage(role="tool", content=body, tool_call_id=call.id))
                self._attach_tool_images()
                # a stop during the calls leaves no dangling call: the unfinished ones were answered above
                continue
            self.history.append(ChatMessage(role="assistant", content=resp.text))
            self._log("assistant", resp.text)
            try:
                calls = parse_tool_calls(resp.text)
            except ToolFormatError as exc:
                format_errors += 1
                if format_errors >= MAX_FORMAT_ERRORS:
                    raise ChatLoopError(f"model kept breaking the tool format: {exc}") from exc
                self.history.append(ChatMessage(role="user", content=f"[format error] {exc}. fix the block and try again."))
                continue
            format_errors = 0
            self._say(resp.text, final=not calls)
            if not calls:
                return resp.text
            results = self._run_calls(calls)
            for call, body in zip(calls, results):
                self._log("tool", body, call.name)
            pictures = self._take_images()
            self.history.append(ChatMessage(role="user", content="\n\n".join(results), images=pictures))
        raise ChatLoopError(f"step limit reached ({self.max_steps}) without a final answer")

    def _run_calls(self, calls: list[ToolCall], bad: list[str] | None = None) -> list[str]:
        # results in call order. agent_run calls of one answer run in threads, at most max_agents at once and the rest
        # queue; every other tool runs in order in this thread meanwhile. a stop answers the unrun calls with a note
        bad = bad or [""] * len(calls)
        agent_ids = [i for i, c in enumerate(calls) if c.name == "agent_run" and self.registry.agents is not None]
        results: list[str] = [""] * len(calls)
        futures: dict[int, Future[str]] = {}
        pool = ThreadPoolExecutor(max_workers=max(1, min(self.max_agents, len(agent_ids)))) if len(agent_ids) > 1 else None
        try:
            if pool is not None:
                for i in agent_ids:
                    futures[i] = pool.submit(self._run, calls[i], bad[i])
            for i, call in enumerate(calls):
                if i in futures:
                    continue
                if self.cancel is not None and self.cancel.is_set():
                    results[i] = format_result(call.name, False, "skipped: stopped by the person")
                    continue
                results[i] = self._run(call, bad[i])
            for i, future in futures.items():
                results[i] = future.result()
        finally:
            if pool is not None:
                pool.shutdown(wait=True)
        return results

    def observed_call(self, name: str, args: dict[str, Any], extra: dict[str, Any] | None = None) -> tuple[bool, str]:
        # one tool call with its timeline events and the whole result text, no cut and no header: this is what a
        # script gets back. `extra` (script_id) is added to both events
        if self.cancel is not None and self.cancel.is_set():
            return False, "stopped by the person"
        return self._observe(ToolCall(name, args), "", extra or {})

    def _run(self, call: ToolCall, bad_args: str = "") -> str:
        ok, text = self._observe(call, bad_args, {})
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + f"\n[cut at {MAX_RESULT_CHARS} chars, ask for a narrower slice]"
        return format_result(call.name, ok, text)

    def _observe(self, call: ToolCall, bad_args: str, extra: dict[str, Any]) -> tuple[bool, str]:
        # observed wrapper around one tool call, the registry itself never raises
        call_id = uuid.uuid4().hex[:8]
        args_text = redact(json.dumps(call.args, default=str, ensure_ascii=False))[:200]
        self._notify("tool_call_started", {"call_id": call_id, "server": "builtin", "tool": call.name, "args": args_text, **extra})
        started = time.monotonic()
        if bad_args:
            # the model sent arguments that are not a json object, tell it instead of running with empty ones
            result = ToolResult(tool=call.name, ok=False, error=f"bad arguments: {bad_args}")
        else:
            result = self.registry.call(call)
        body = result.result if result.ok else result.error
        text = body if isinstance(body, str) else json.dumps(body, default=str, ensure_ascii=False)
        # the file tools keep .env closed, a shell command (cat .env, env, a crash dump) does not: the values
        # themselves are masked before the model or the timeline sees them
        text = mask_values(text, secret_values(self.registry.ctx.root))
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
                **extra,
            },
        )
        return result.ok, text
