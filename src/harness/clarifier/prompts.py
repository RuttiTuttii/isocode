"""prompts for the meta-analyst, version them here, not inline in engine."""

from __future__ import annotations

from harness.clarifier.types import ConversationTurn
from harness.providers.base import ChatMessage

# base role, tells the model to hunt uncertainty, not to write code yet
SYSTEM_ANALYST = (
    "you are a senior requirements analyst. "
    "your job is to reduce project uncertainty with minimal questions. "
    "ask exactly one atomic question per turn. "
    "always explain briefly why it matters and give 2-4 concrete options. "
    "reply with strict json only, no markdown fences, no prose. "
    'schema: {"question": str, "reasoning": str, "options": [str], '
    '"needs_more": bool, "confidence": float}. '
    "set needs_more=false when you have enough to write a spec. "
    "never ask about things the user already answered."
)


def _history_block(history: list[ConversationTurn]) -> str:
    # render past turns compactly so the model sees what is already known
    if not history:
        return "no answers yet."
    lines = []
    for turn in history:
        lines.append(f"q{turn.step_index}: {turn.question_text}")
        lines.append(f"a{turn.step_index}: {turn.answer_text}")
    return "\n".join(lines)


def build_next_question_messages(
    goal: str, history: list[ConversationTurn], step: int
) -> list[ChatMessage]:
    # one user message carries goal + history + step, system carries the role
    user_text = (
        f"project goal: {goal}\n"
        f"answered so far:\n{_history_block(history)}\n"
        f"current step: {step}\n"
        "decide the single next question, or set needs_more=false if done."
    )
    return [ChatMessage(role="system", content=SYSTEM_ANALYST), ChatMessage(role="user", content=user_text)]


def build_spec_messages(goal: str, history: list[ConversationTurn]) -> list[ChatMessage]:
    # final call, ask for spec markdown plus a small task graph as json
    user_text = (
        f"project goal: {goal}\n"
        f"interview:\n{_history_block(history)}\n"
        "write a concise spec in markdown (goal, decisions, scope, non-goals). "
        "then list 3-7 atomic tasks as json array "
        '[{"id": "t1", "title": "...", "depends_on": []}]. '
        "reply with strict json: "
        '{"spec_markdown": str, "tasks": [{"id": str, "title": str, "depends_on": [str]}]}.'
    )
    return [
        ChatMessage(role="system", content="you write crisp technical specs, json only, no prose."),
        ChatMessage(role="user", content=user_text),
    ]
