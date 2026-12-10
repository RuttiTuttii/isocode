"""context accounting: what fills the window, segment by segment, and which numbers are only estimates."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any

from harness.providers.base import ChatMessage
from harness.skills import estimate_tokens

# the first message of a compacted history starts with this line, the next compaction finds the old summary by it
SUMMARY_MARK = "[summary of the earlier conversation, written by the assistant]"
DEFAULT_WINDOW = 128_000
MAX_RESERVE = 16_384
MAX_KEEP_RECENT = 20_000
# a picture costs a fixed guess: providers bill by size and the real number is only known after the answer
IMAGE_TOKENS = 1000


def reserve_for(window: int) -> int:
    # the room left for the answer and for a compaction that starts late: 16k, less in a small window
    return min(MAX_RESERVE, window // 8)


def keep_recent_for(window: int) -> int:
    return min(MAX_KEEP_RECENT, window // 4)


def message_tokens(message: ChatMessage) -> int:
    # a small per-message overhead plus the text and the serialized tool calls
    calls = sum(estimate_tokens(c.name) + estimate_tokens(json.dumps(c.args, ensure_ascii=False)) for c in message.tool_calls)
    return estimate_tokens(message.content) + calls + IMAGE_TOKENS * len(message.images) + 4


def coerce_weighted_tokens(prompt: int, completion: int, multiplier: float = 1.0) -> int:
    # same formula as the gateway: rounded up, at least 1 when any token was spent
    raw = max(0, prompt) + max(0, completion)
    if raw <= 0:
        return 0
    weight = multiplier if math.isfinite(multiplier) and multiplier > 0 else 1.0
    return max(math.ceil(raw * weight), 1)


@dataclass
class Segment:
    name: str
    tokens: int
    detail: str = ""


@dataclass
class ContextReport:
    window: int
    segments: list[Segment]
    reserve: int
    # tokens of the last request as the provider counted them, 0 before the first answer
    measured: int = 0
    # mcp tool schemas that exist but are not in the context until the model asks for them
    deferred_mcp: int = 0
    usage: dict[str, dict[str, int]] = field(default_factory=dict)
    cost_multiplier: float = 1.0

    @property
    def used(self) -> int:
        return sum(s.tokens for s in self.segments)

    @property
    def free(self) -> int:
        return max(0, self.window - self.used - self.reserve)

    @property
    def compact_at(self) -> int:
        return self.window - self.reserve

    def as_dict(self) -> dict[str, Any]:
        return {
            "window": self.window, "used_estimate": self.used, "measured_last_request": self.measured,
            "free": self.free, "reserve": self.reserve, "compact_at": self.compact_at,
            "deferred_mcp_tokens": self.deferred_mcp, "estimate": True,
            "segments": [{"name": s.name, "tokens": s.tokens, "detail": s.detail} for s in self.segments],
            "usage": self.usage,
            "cost_multiplier": self.cost_multiplier,
        }

    def render(self) -> str:
        def k(n: int) -> str:
            return f"{n / 1000:.1f}k" if n >= 1000 else str(n)

        pct = 100 * self.used / self.window if self.window else 0
        head = f"context: ~{k(self.used)} / {k(self.window)} ({pct:.0f}%), estimate: characters / 4"
        if self.measured:
            head += f", last request measured by the provider: {k(self.measured)}"
        rows = [f"  {s.name:<22}{k(s.tokens):>8}  {s.detail}".rstrip() for s in self.segments]
        rows.append(f"  {'free':<22}{k(self.free):>8}")
        rows.append(f"  {'compaction reserve':<22}{k(self.reserve):>8}  auto compact at ~{k(self.compact_at)}")
        if self.deferred_mcp:
            rows.append(f"  {'mcp deferred':<22}{k(self.deferred_mcp):>8}  schemas not in context until needed")
        for kind, row in sorted(self.usage.items()):
            weighted = row.get("weighted", row["input"] + row["output"])
            extra = f", weighted {k(weighted)} (x{self.cost_multiplier:g})" if self.cost_multiplier != 1.0 or weighted != row["input"] + row["output"] else ""
            rows.append(f"  billed {kind:<15}{k(row['input']):>8} in {k(row['output'])} out, {row['calls']} calls{extra}")
        return "\n".join([head, *rows])


def build_report(
    *, window: int, system_prompt: str, tools: dict[str, str], mcp_tool_names: set[str], skills_block: str,
    skills_count: int, memory_block: str, memory_count: int, messages: list[ChatMessage], measured: int,
    deferred_mcp: int, usage: dict[str, dict[str, int]], cost_multiplier: float = 1.0,
) -> ContextReport:
    builtin = {n: t for n, t in tools.items() if n not in mcp_tool_names}
    mcp = {n: t for n, t in tools.items() if n in mcp_tool_names}
    summary_tokens = sum(message_tokens(m) for m in messages[:1] if m.content.startswith(SUMMARY_MARK))
    chat_tokens = sum(message_tokens(m) for m in messages)
    segments = [
        Segment("system prompt", estimate_tokens(system_prompt)),
        Segment("tools", sum(estimate_tokens(t) for t in builtin.values()), f"{len(builtin)} tools"),
    ]
    if mcp:
        segments.append(Segment("mcp tools", sum(estimate_tokens(t) for t in mcp.values()), f"{len(mcp)} tools"))
    if skills_count:
        segments.append(Segment("skills", estimate_tokens(skills_block), f"{skills_count} listed"))
    if memory_count:
        segments.append(Segment("memory", estimate_tokens(memory_block), f"{memory_count} entries"))
    detail = f"{len(messages)} messages" + (f", summary ~{summary_tokens}" if summary_tokens else "")
    segments.append(Segment("messages", chat_tokens, detail))
    return ContextReport(window, segments, reserve_for(window), measured, deferred_mcp, usage, cost_multiplier)

