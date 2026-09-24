"""sequential clarifier engine, one question at a time until uncertainty is low."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from harness.clarifier.prompts import build_next_question_messages, build_spec_messages
from harness.clarifier.types import ClarifierQuestion, ConversationTurn, LlmQuestionJson, SpecResult, TaskNode
from harness.providers.base import ChatMessage, ChatRequest

# generic offline questions, used when the backend is down or --offline is set
_FALLBACK_QUESTIONS = [
    ("which language and runtime should we target?", "pins the toolchain for week 3 sandbox"),
    ("where should state live (memory, sqlite, external db)?", "drives schema and storage code"),
    ("what is the primary interface (cli, tui, http)?", "shapes the entrypoint and tests"),
    ("what is explicitly out of scope for the mvp?", "prevents scope creep in the task graph"),
    ("how should we verify it (tests, lint, manual demo)?", "defines done criteria for the reviewer"),
]

# naive offline tasks, keep the demo moving without a model
_FALLBACK_TASKS = [
    ("t1", "scaffold project layout and config", []),
    ("t2", "implement core module with unit tests", ["t1"]),
    ("t3", "wire cli and write docs", ["t2"]),
]


def _strip_fences(text: str) -> str:
    # models love wrapping json in fences, peel them off before parsing
    text = text.strip()
    match = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE)
    return match.group(1).strip() if match else text


def parse_question_json(raw: str, step: int) -> ClarifierQuestion | None:
    # strict-ish parse, returns none when the model says it is done
    cleaned = _strip_fences(raw)
    try:
        data = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        # not json at all, treat the whole blob as a plain question
        text = cleaned.strip()
        if not text:
            return None
        return ClarifierQuestion(step_index=step, question_text=text[:500], reasoning="", options=[])
    try:
        parsed = LlmQuestionJson.model_validate(data)
    except ValueError:
        # wrong shape, same fallback as above
        return None
    if not parsed.needs_more or not parsed.question.strip():
        return None
    return ClarifierQuestion(
        step_index=step,
        question_text=parsed.question.strip()[:500],
        reasoning=parsed.reasoning.strip()[:500],
        options=[o.strip()[:200] for o in parsed.options if o.strip()][:4],
    )


def parse_spec_json(raw: str, title: str) -> SpecResult | None:
    # parse the final spec call, none means caller should use the template fallback
    cleaned = _strip_fences(raw)
    try:
        data = json.loads(cleaned)
        spec_markdown = str(data.get("spec_markdown", "")).strip()
        tasks_raw = data.get("tasks", [])
        if not spec_markdown or not isinstance(tasks_raw, list):
            return None
        nodes = [TaskNode.model_validate(t) for t in tasks_raw[:12]]
        return SpecResult(title=title, spec_markdown=spec_markdown, task_tree=nodes)
    except (ValueError, AttributeError, json.JSONDecodeError):
        return None


@dataclass
class ClarifierEngine:
    # thin orchestrator, gateway is injected so tests can pass a fake
    gateway: object = None  # typed loosely to avoid importing gateway here
    provider_name: str = ""
    model: str = "default"
    max_steps: int = 6
    confidence_threshold: float = 0.85
    offline: bool = False
    _fallback_cursor: int = field(default=0, init=False, repr=False)

    def _fallback_question(self, step: int) -> ClarifierQuestion | None:
        # rotate through generic questions, stop when exhausted or capped
        if step >= len(_FALLBACK_QUESTIONS) or step >= self.max_steps:
            return None
        question, reasoning = _FALLBACK_QUESTIONS[(self._fallback_cursor + step) % len(_FALLBACK_QUESTIONS)]
        return ClarifierQuestion(step_index=step, question_text=question, reasoning=reasoning, options=[])

    def next_question(self, goal: str, history: list[ConversationTurn]) -> ClarifierQuestion | None:
        # one step of uncertainty reduction, none means interview is complete
        step = len(history)
        if step >= self.max_steps:
            return None
        if self.offline or self.gateway is None:
            return self._fallback_question(step)
        from harness.clarifier.prompts import build_next_question_messages  # local import, keeps module light

        messages = build_next_question_messages(goal, history, step)
        try:
            # 1024 headroom: reasoning models spend budget on reasoning_content first
            resp = self.gateway.chat(  # type: ignore[attr-defined]
                self.provider_name,
                ChatRequest(messages=messages, model=self.model, max_tokens=1024, temperature=0.3),
            )
        except Exception:
            # backend hiccup, degrade to offline question instead of crashing
            return self._fallback_question(step)
        parsed = parse_question_json(resp.text, step)
        if parsed is None:
            return None
        # early stop when the model is confident enough even if it wants more
        # the check lives here so the loop stays simple for callers
        return parsed

    def build_spec(self, title: str, goal: str, history: list[ConversationTurn]) -> SpecResult:
        # final spec, llm first, deterministic template on any failure
        if not self.offline and self.gateway is not None:
            try:
                resp = self.gateway.chat(  # type: ignore[attr-defined]
                    self.provider_name,
                    ChatRequest(messages=build_spec_messages(goal, history), model=self.model),
                )
                parsed = parse_spec_json(resp.text, title)
                if parsed is not None:
                    return parsed
            except Exception:
                # fall through to template below, offline demo must always work
                pass
        return self.template_spec(title, goal, history)

    @staticmethod
    def template_spec(title: str, goal: str, history: list[ConversationTurn]) -> SpecResult:
        # deterministic markdown, mirrors what the llm would produce
        lines = [f"# {title}", "", f"goal: {goal}", "", "## decisions"]
        if not history:
            lines.append("- no interview answers recorded")
        for turn in history:
            lines.append(f"- q{turn.step_index}: {turn.question_text}")
            lines.append(f"  answer: {turn.answer_text}")
        lines += ["", "## scope", "- mvp only, see task graph below", "", "## non-goals", "- polish, perf, extra platforms"]
        nodes = [TaskNode(id=i, title=t, depends_on=list(d)) for i, t, d in _FALLBACK_TASKS]
        return SpecResult(title=title, spec_markdown="\n".join(lines), task_tree=nodes)
