"""provider tests, httpx mocked by monkeypatching, no real network."""

from __future__ import annotations

import httpx

from harness.config import HarnessConfig
from harness.providers.base import ChatMessage, ChatRequest
from harness.providers.gateway import build_gateway
from harness.providers.openai import OpenAIAdapter


class _FakeResponse:
    # minimal stub with just what adapters touch
    def __init__(self, payload: dict, status: int = 200):
        self._payload = payload
        self.status_code = status
        self.text = str(payload)

    def json(self) -> dict:
        return self._payload


def test_openai_chat_parses_usage(monkeypatch):
    # fake the wire so we test parsing, not the internet
    def _fake_post(url, json=None, headers=None, timeout=None):
        assert url.endswith("/v1/chat/completions")
        return _FakeResponse(
            {
                "model": "test-model",
                "choices": [{"message": {"content": "hello there"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3},
            }
        )

    monkeypatch.setattr(httpx, "post", _fake_post)
    adapter = OpenAIAdapter(name="t", base_url="http://localhost:1")
    resp = adapter.chat(ChatRequest(messages=[ChatMessage(role="user", content="hi")], model="test-model"))
    assert resp.text == "hello there"
    assert resp.prompt_tokens == 5


def test_gateway_counts_failures(monkeypatch):
    # breaker should flip after 3 fails, check the counter moves
    config = HarnessConfig.model_validate(
        {
            "providers": [
                {"name": "p1", "base_url": "http://localhost:1", "protocol_type": "openai"},
            ]
        }
    )
    gateway = build_gateway(config)

    def _boom(self, request, timeout_s=60.0):
        from harness.providers.base import ProviderError

        raise ProviderError("p1", "nope")

    monkeypatch.setattr(OpenAIAdapter, "chat", _boom)
    req = ChatRequest(messages=[ChatMessage(role="user", content="hi")])
    for _ in range(3):
        try:
            gateway.chat("p1", req)
        except Exception:
            pass
    assert gateway.health("p1").consecutive_failures == 3
    assert gateway.health("p1").alive is False
