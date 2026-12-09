"""gateway facade, picks adapters, enforces pool limits, keeps core clean."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from harness.config import HarnessConfig, resolve_model
from harness.providers.anthropic import AnthropicAdapter
from harness.providers.base import (
    CHAT_TIMEOUT_S,
    ChatRequest,
    ChatResponse,
    ProviderAdapter,
    ProviderError,
)
from harness.providers.ollama import OllamaAdapter
from harness.providers.openai import OpenAIAdapter
from harness.providers.pool import ConcurrencyPool
from harness.providers.responses import ResponsesAdapter
from harness.providers.scraper import discover_models
from harness.providers.slots import FileSlots

log = logging.getLogger("harness.gateway")

# how long an open breaker keeps a provider out of rotation before one real request probes it again
BREAKER_COOLDOWN_S = 30.0


def retryable(exc: ProviderError) -> bool:
    # network failure, server errors, quota (429), rejected key (401/403) and a missing route move on to the
    # fallback; 400-class mistakes in the request itself would fail the same way anywhere
    return exc.status in (0, 401, 403, 404, 429) or exc.status >= 500


@dataclass
class ProviderHealth:
    # tiny circuit-breaker state, open me after too many fails
    name: str
    alive: bool = True
    last_error: str = ""
    consecutive_failures: int = 0
    last_checked_ms: int = 0
    opened_at: float = 0.0  # monotonic time the breaker opened, 0 while healthy


@dataclass
class Gateway:
    # single entry point for the core, no direct adapter imports elsewhere
    config: HarnessConfig
    pool: ConcurrencyPool = field(default_factory=lambda: ConcurrencyPool(default_limit=3))
    # lock-file slots shared by every harness process of this project; None keeps the cap per process only
    slots_dir: Path | None = None
    _adapters: dict[str, ProviderAdapter] = field(default_factory=dict, init=False, repr=False)
    _health: dict[str, ProviderHealth] = field(default_factory=dict, init=False, repr=False)
    _health_lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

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
        if protocol == "openai-responses":
            return ResponsesAdapter(name=name, base_url=base_url, api_key=api_key)
        if protocol == "chatgpt":
            # the token comes from the sign-in store at call time, refreshed near expiry
            from harness.chatgpt_auth import Store

            return ResponsesAdapter(
                name=name, base_url=base_url, token_getter=Store().access_token, protocol="chatgpt"
            )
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

    def _chain(self, provider_name: str) -> list[str]:
        # the requested provider, then its fallbacks in order; unknown, inactive and repeated names are dropped
        chain: list[str] = []
        name = provider_name
        while name and name not in chain and name in self._adapters:
            chain.append(name)
            name = next((p.fallback for p in self.config.providers if p.name == name), "")
        return chain

    def chat(self, provider_name: str, request: ChatRequest, timeout_s: float = CHAT_TIMEOUT_S) -> ChatResponse:
        # one entry point for the core: try the provider, and on a retryable failure walk its fallback chain,
        # so a dead guest service or an exhausted quota never stops a run that still has another way to answer
        chain = self._chain(provider_name) or [provider_name]
        last: ProviderError | None = None
        for position, name in enumerate(chain):
            health = self._health.get(name)
            has_next = position < len(chain) - 1
            if has_next and health and not health.alive and time.monotonic() - health.opened_at < BREAKER_COOLDOWN_S:
                log.warning("provider %s skipped, breaker open: %s", name, health.last_error)
                continue
            current = request if position == 0 else request.model_copy(
                update={"model": resolve_model(self.config, name, "default")}
            )
            try:
                resp = self._chat_one(name, current, timeout_s)
            except ProviderError as exc:
                last = exc
                if not retryable(exc) or not has_next:
                    raise
                log.warning("provider %s failed (%s), falling back to %s", name, exc, chain[position + 1])
                continue
            resp.served_by = name
            return resp
        # every earlier provider was skipped by an open breaker and the last one did not run either
        raise last or ProviderError(provider_name, "no provider available")

    def _chat_one(self, provider_name: str, request: ChatRequest, timeout_s: float) -> ChatResponse:
        # pool by provider name so one slow backend cannot starve others
        provider = next((p for p in self.config.providers if p.name == provider_name), None)
        limit = provider.max_concurrency if provider else None
        health = self._health[provider_name]

        def _call() -> ChatResponse:
            try:
                resp = self.adapter(provider_name).chat(request, timeout_s=timeout_s)
            except ProviderError as exc:
                # count failures for the breaker, then re-raise untouched; the lock keeps parallel agents' counts whole
                with self._health_lock:
                    health.consecutive_failures += 1
                    health.last_error = str(exc)
                    if health.consecutive_failures >= 3:
                        if health.alive:
                            health.opened_at = time.monotonic()
                        health.alive = False
                raise
            # success resets the breaker, we are healthy again
            with self._health_lock:
                health.consecutive_failures = 0
                health.alive = True
                health.opened_at = 0.0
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
