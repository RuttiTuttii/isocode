"""tool hub, registry plus breaker-guarded dispatch with fallbacks."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from typing import Any

from harness.mcp.breaker import CircuitBreaker
from harness.mcp.types import ToolProvider, ToolResult


class Hub:
    # one registry for all sidecars, reviewers and cli share me
    def __init__(self):
        self._providers: dict[str, ToolProvider] = {}
        self._breakers: dict[str, CircuitBreaker] = {}
        self._fallbacks: dict[str, Callable[[str, dict[str, Any]], ToolResult]] = {}
        self.warnings: list[str] = []
        # optional (event_type, payload) hook; the ui timeline listens here, errors never reach callers
        self.observer: Callable[[str, dict[str, Any]], None] | None = None

    def _notify(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.observer is None:
            return
        try:
            self.observer(event_type, payload)
        except Exception:
            pass

    def register(
        self,
        provider: ToolProvider,
        fallback: Callable[[str, dict[str, Any]], ToolResult] | None = None,
        max_failures: int = 3,
        cooldown_s: float = 60.0,
    ) -> None:
        # register sidecar plus its graceful-degradation path in one call
        self._providers[provider.name] = provider
        self._breakers[provider.name] = CircuitBreaker(provider.name, max_failures, cooldown_s)
        if fallback is not None:
            self._fallbacks[provider.name] = fallback

    def call(self, provider_name: str, tool: str, args: dict[str, Any]) -> ToolResult:
        # observed wrapper, the dispatch below is unchanged
        if self.observer is None:
            return self._dispatch(provider_name, tool, args)
        from harness.stream import clip_lines, redact

        call_id = uuid.uuid4().hex[:8]
        breaker = self._breakers.get(provider_name)
        was_open = bool(breaker and breaker.is_open)
        self._notify(
            "tool_call_started",
            {"call_id": call_id, "server": provider_name, "tool": tool, "args": redact(json.dumps(args, default=str, ensure_ascii=False))[:200]},
        )
        started = time.monotonic()
        result = self._dispatch(provider_name, tool, args)
        text = json.dumps(result.result, default=str, ensure_ascii=False, indent=1) if result.result is not None else ""
        self._notify(
            "tool_call_finished",
            {
                "call_id": call_id,
                "server": provider_name,
                "tool": tool,
                "ok": result.ok,
                "fallback": result.fallback_used,
                "error": redact(result.error)[:200],
                "result": clip_lines(text, max_lines=8, max_chars=160),
                "duration_ms": int((time.monotonic() - started) * 1000),
            },
        )
        if breaker is not None and breaker.is_open and not was_open:
            self._notify(
                "breaker_opened",
                {"server": provider_name, "fallback": provider_name in self._fallbacks, "reason": redact(breaker.last_error)[:200]},
            )
        return result

    def _dispatch(self, provider_name: str, tool: str, args: dict[str, Any]) -> ToolResult:
        # breaker first, sidecar second, fallback last, never raise to callers
        breaker = self._breakers.get(provider_name)
        provider = self._providers.get(provider_name)
        if provider is None or breaker is None:
            return ToolResult(tool=tool, ok=False, error=f"unknown provider: {provider_name}")
        if breaker.is_open:
            return self._degraded(provider_name, tool, args, f"circuit open ({breaker.last_error})")
        try:
            result = provider.call(tool, args)
        except Exception as exc:
            breaker.record_failure(str(exc))
            return self._degraded(provider_name, tool, args, str(exc))
        if not result.ok and result.tool_error:
            # a bad call (wrong args, a script that throws) is the model's problem, not an outage of the server
            breaker.record_success()
            return result
        if not result.ok:
            breaker.record_failure(result.error)
            return self._degraded(provider_name, tool, args, result.error)
        breaker.record_success()
        return result

    def _degraded(self, provider_name: str, tool: str, args: dict[str, Any], reason: str) -> ToolResult:
        # fallback path always warns so users know the analysis is thinner
        fallback = self._fallbacks.get(provider_name)
        self.warnings.append(f"[WARN] {provider_name} unavailable ({reason}), fallback engaged.")
        if fallback is None:
            return ToolResult(tool=tool, ok=False, error=reason)
        try:
            result = fallback(tool, args)
            result.fallback_used = True
            return result
        except Exception as exc:
            return ToolResult(tool=tool, ok=False, error=f"fallback failed: {exc}")
