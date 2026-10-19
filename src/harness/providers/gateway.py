"""gateway facade, picks adapters, enforces pool limits, keeps core clean."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from harness.config import HarnessConfig
from harness.providers.anthropic import AnthropicAdapter
from harness.providers.base import ChatRequest, ChatResponse, ProviderAdapter, ProviderError
from harness.providers.ollama import OllamaAdapter
from harness.providers.openai import OpenAIAdapter
from harness.providers.pool import ConcurrencyPool
from harness.providers.slots import FileSlots
from harness.providers.scraper import discover_models


@dataclass
class ProviderHealth:
    # tiny circuit-breaker state, open me after too many fails
    name: str
    alive: bool = True
    last_error: str = ""
    consecutive_failures: int = 0
    last_checked_ms: int = 0


@dataclass
class Gateway:
    # single entry point for the core, no direct adapter imports elsewhere
    config: HarnessConfig
    pool: ConcurrencyPool = field(default_factory=lambda: ConcurrencyPool(default_limit=3))
    # lock-file slots shared by every harness process of this project; None keeps the cap per process only
    slots_dir: Path | None = None
    _adapters: dict[str, ProviderAdapter] = field(default_factory=dict, init=False, repr=False)
    _health: dict[str, ProviderHealth] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        # build adapters only for active providers, inactive stay ignored
        self.pool = ConcurrencyPool(default_limit=self.config.concurrency.default_limit)
        for provider in self.config.active_providers():
            self._adapters[provider.name] = self._build(provider.protocol_type, provider.name, provider.base_url, provider.api_key)
            self._health[provider.name] = ProviderHealth(name=provider.name)

    @staticmethod
    def _build(protocol: str, name: str, base_url: str, api_key: str) -> ProviderAdapter:
        # factory so adding a new protocol is one branch here, nothing else changes
        if protocol == "openai":
            return OpenAIAdapter(name=name, base_url=base_url, api_key=api_key)
        if protocol == "anthropic":
            return AnthropicAdapter(name=name, base_url=base_url, api_key=api_key)
        if protocol == "ollama":
            return OllamaAdapter(name=name, base_url=base_url, api_key=api_key)
        raise ValueError(f"unknown protocol: {protocol}")

    def adapter(self, name: str) -> ProviderAdapter:
        # loud failure is better than silently picking the wrong backend
        try:
            return self._adapters[name]
        except KeyError as exc:
            raise ProviderError(name, f"unknown provider, have: {sorted(self._adapters)}") from exc

    def health(self, name: str) -> ProviderHealth:
        # expose breaker state so cli doctor can print it nicely
        return self._health[name]

    def ping_all(self) -> dict[str, bool]:
        # one sweep for doctor, updates breaker state as a side effect
        result: dict[str, bool] = {}
        for name, adapter in self._adapters.items():
            alive = adapter.ping()
            result[name] = alive
            health = self._health[name]
            health.alive = alive
            health.last_checked_ms = int(time.time() * 1000)
            if not alive:
                health.last_error = "ping failed"
        return result

    def available_models(self, provider_name: str) -> list[str]:
        # delegate to scraper so gateway stays thin
        return discover_models(self.adapter(provider_name))

    def chat(self, provider_name: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        # pool by provider name so one slow backend cannot starve others
        provider = next((p for p in self.config.providers if p.name == provider_name), None)
        limit = provider.max_concurrency if provider else None
        health = self._health[provider_name]

        def _call() -> ChatResponse:
            try:
                resp = self.adapter(provider_name).chat(request, timeout_s=timeout_s)
            except ProviderError as exc:
                # count failures for the breaker, then re-raise untouched
                health.consecutive_failures += 1
                health.last_error = str(exc)
                if health.consecutive_failures >= 3:
                    health.alive = False
                raise
            # success resets the breaker, we are healthy again
            health.consecutive_failures = 0
            health.alive = True
            return resp

        slots = FileSlots(self.slots_dir) if self.slots_dir is not None else None

        def _guarded() -> ChatResponse:
            # the thread semaphore bounds this process, the slot bounds all processes together
            if slots is None:
                return _call()
            with slots.hold(provider_name, limit or self.config.concurrency.default_limit):
                return _call()

        return self.pool.run(provider_name, _guarded, limit=limit)


def build_gateway(config: HarnessConfig, root: str | Path | None = None) -> Gateway:
    # tiny constructor helper so callers do not touch the dataclass directly;
    # with a project root the request cap is shared between processes through .harness/slots
    slots = Path(root) / ".harness" / "slots" if root is not None else None
    return Gateway(config=config, slots_dir=slots)
