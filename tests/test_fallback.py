"""gateway fallback chain: guest down or out of quota must not stop a run that has another provider."""

from __future__ import annotations

import pytest

from harness.config import HarnessConfig
from harness.providers import gateway as gw_mod
from harness.providers.base import ChatMessage, ChatRequest, ChatResponse, ProviderError
from harness.providers.gateway import build_gateway
from harness.providers.openai import OpenAIAdapter

REQ = ChatRequest(messages=[ChatMessage(role="user", content="hi")], model="guest-model")


def make(monkeypatch, behaviour: dict[str, object], **second):
    config = HarnessConfig.model_validate({"providers": [
        {"name": "guest", "base_url": "http://guest.test", "protocol_type": "openai", "fallback": "own"},
        {"name": "own", "base_url": "http://own.test", "protocol_type": "openai", "fallback": "local",
         "default_model": "own-model", **second},
        {"name": "local", "base_url": "http://local.test", "protocol_type": "openai", "default_model": "local-model"},
    ]})
    calls: list[tuple[str, str]] = []

    def fake_chat(self, request, timeout_s=60.0):
        calls.append((self.name, request.model))
        result = behaviour[self.name]
        if isinstance(result, ProviderError):
            raise result
        return ChatResponse(text=f"from {self.name}", model=request.model)

    monkeypatch.setattr(OpenAIAdapter, "chat", fake_chat)
    return build_gateway(config), calls


def test_healthy_primary_never_touches_fallback(monkeypatch):
    gateway, calls = make(monkeypatch, {"guest": None, "own": None, "local": None})
    resp = gateway.chat("guest", REQ)
    assert resp.served_by == "guest" and calls == [("guest", "guest-model")]


@pytest.mark.parametrize("status", [0, 429, 401, 502])
def test_retryable_failure_moves_to_next_provider_with_its_own_model(monkeypatch, status):
    gateway, calls = make(monkeypatch, {"guest": ProviderError("guest", "down", status), "own": None, "local": None})
    resp = gateway.chat("guest", REQ)
    assert resp.served_by == "own" and calls == [("guest", "guest-model"), ("own", "own-model")]


def test_chain_continues_to_the_last_provider(monkeypatch):
    err = ProviderError("x", "down", 0)
    gateway, calls = make(monkeypatch, {"guest": err, "own": err, "local": None})
    assert gateway.chat("guest", REQ).served_by == "local"
    assert [c[0] for c in calls] == ["guest", "own", "local"]


def test_bad_request_does_not_fall_back(monkeypatch):
    gateway, calls = make(monkeypatch, {"guest": ProviderError("guest", "bad", 400), "own": None, "local": None})
    with pytest.raises(ProviderError):
        gateway.chat("guest", REQ)
    assert calls == [("guest", "guest-model")]


def test_last_provider_failure_is_raised(monkeypatch):
    err = ProviderError("x", "down", 0)
    gateway, _ = make(monkeypatch, {"guest": err, "own": err, "local": err})
    with pytest.raises(ProviderError):
        gateway.chat("guest", REQ)


def test_open_breaker_skips_dead_provider_then_probes_after_cooldown(monkeypatch):
    err = ProviderError("guest", "down", 0)
    gateway, calls = make(monkeypatch, {"guest": err, "own": None, "local": None})
    for _ in range(3):
        gateway.chat("guest", REQ)
    assert gateway.health("guest").alive is False
    calls.clear()
    gateway.chat("guest", REQ)
    assert [c[0] for c in calls] == ["own"]  # no wasted timeout on a provider known to be down
    gateway.health("guest").opened_at -= gw_mod.BREAKER_COOLDOWN_S + 1
    calls.clear()
    gateway.chat("guest", REQ)
    assert [c[0] for c in calls] == ["guest", "own"]  # probed again, still down, served by the fallback


def test_fallback_cycle_and_unknown_names_are_safe(monkeypatch):
    config = HarnessConfig.model_validate({"providers": [
        {"name": "a", "base_url": "http://a.test", "protocol_type": "openai", "fallback": "b"},
        {"name": "b", "base_url": "http://b.test", "protocol_type": "openai", "fallback": "a"},
        {"name": "c", "base_url": "http://c.test", "protocol_type": "openai", "fallback": "ghost"},
    ]})
    gateway = build_gateway(config)
    assert gateway._chain("a") == ["a", "b"] and gateway._chain("c") == ["c"]
