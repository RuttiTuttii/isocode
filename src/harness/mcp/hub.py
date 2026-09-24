"""tool hub, registry plus breaker-guarded dispatch with fallbacks."""

from __future__ import annotations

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
