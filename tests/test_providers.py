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


def test_file_slots_cap_holds_across_holders(tmp_path):
    # limit 2: two holders run, the third waits (times out here), a freed slot is reusable
    import contextlib

    import pytest

    from harness.providers.slots import FileSlots, SlotTimeout

    slots = FileSlots(tmp_path, poll_s=0.01)
    with contextlib.ExitStack() as stack:
        first = stack.enter_context(slots.hold("p", 2))
        second = stack.enter_context(slots.hold("p", 2))
        assert {first, second} == {0, 1}
        with pytest.raises(SlotTimeout):
            with slots.hold("p", 2, timeout_s=0.05):
                pass
        # other providers have their own slots
        with slots.hold("other", 2):
            pass
    with slots.hold("p", 2, timeout_s=1):
        pass


def test_gateway_chat_respects_shared_slots(tmp_path, monkeypatch):
    # a second "process" (here: a held slot) occupying the only slot makes the call wait, not run
    import contextlib

    import pytest

    from harness.providers.base import ChatMessage, ChatRequest
    from harness.providers.slots import FileSlots, SlotTimeout

    config = HarnessConfig.model_validate(
        {"providers": [{"name": "p1", "base_url": "http://localhost:1", "protocol_type": "openai", "max_concurrency": 1}]}
    )
    gateway = build_gateway(config, tmp_path)
    monkeypatch.setattr(
        gateway._adapters["p1"], "chat",
        lambda request, timeout_s=60.0: __import__("harness.providers.base", fromlist=["ChatResponse"]).ChatResponse(text="ok", model="m"),
    )
    request = ChatRequest(messages=[ChatMessage(role="user", content="hi")])
    assert gateway.chat("p1", request).text == "ok"
    monkeypatch.setattr("harness.providers.gateway.FileSlots", lambda root: FileSlots(root, poll_s=0.01))
    original_hold = FileSlots.hold
    monkeypatch.setattr(FileSlots, "hold", lambda self, name, limit, timeout_s=900.0: original_hold(self, name, limit, timeout_s=0.05))
    with contextlib.ExitStack() as stack:
        stack.enter_context(FileSlots(tmp_path / ".harness" / "slots", poll_s=0.01).hold("p1", 1))
        with pytest.raises(SlotTimeout):
            gateway.chat("p1", request)
