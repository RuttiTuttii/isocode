"""base urls that already carry an api version (gemini's openai route) get no second /v1."""

from __future__ import annotations

import httpx
import pytest

from harness.providers.base import ChatMessage, ChatRequest
from harness.providers.openai import OpenAIAdapter, api_url, model_id


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        ("https://api.openai.com", "https://api.openai.com/v1/chat/completions"),
        ("https://api.openai.com/", "https://api.openai.com/v1/chat/completions"),
        ("https://api.openai.com/v1", "https://api.openai.com/v1/chat/completions"),
        ("http://127.0.0.1:11434", "http://127.0.0.1:11434/v1/chat/completions"),
        (
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        ),
        (
            "https://generativelanguage.googleapis.com/v1beta/openai/",
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        ),
        ("https://proxy.example/api/openai", "https://proxy.example/api/openai/chat/completions"),
        ("https://proxy.example/openai/v1", "https://proxy.example/openai/v1/chat/completions"),
    ],
)
def test_api_url_keeps_a_version_already_in_the_base(base: str, expected: str) -> None:
    assert api_url(base, "/chat/completions") == expected


def test_model_id_drops_the_gemini_prefix_only() -> None:
    assert model_id("models/gemini-3.5-flash-lite") == "gemini-3.5-flash-lite"
    assert model_id("gpt-5") == "gpt-5"
    assert model_id("org/models/x") == "org/models/x"


def test_adapter_posts_to_the_versioned_route(monkeypatch: pytest.MonkeyPatch) -> None:
    # the adapter must hit /v1beta/openai/chat/completions, not /v1beta/openai/v1/chat/completions
    seen: list[str] = []

    def fake_post(url: str, **kwargs: object) -> httpx.Response:
        seen.append(url)
        body = {"model": "m", "choices": [{"message": {"content": "ok"}}], "usage": {}}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    def fake_get(url: str, **kwargs: object) -> httpx.Response:
        seen.append(url)
        body = {"data": [{"id": "models/gemini-3.5-flash-lite"}]}
        return httpx.Response(200, json=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    monkeypatch.setattr(httpx, "get", fake_get)
    adapter = OpenAIAdapter("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "k")
    adapter.chat(ChatRequest(messages=[ChatMessage(role="user", content="hi")], model="m"))
    assert adapter.list_models() == ["gemini-3.5-flash-lite"]
    assert seen == [
        "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
        "https://generativelanguage.googleapis.com/v1beta/openai/models",
    ]


def test_gemini_thought_signature_survives_the_round_trip() -> None:
    # gemini 3 sends extra_content with each call and refuses a replay without it (http 400)
    from harness.providers.openai import parse_tool_calls, wire_messages

    extra = {"google": {"thought_signature": "sig"}}
    raw = {"tool_calls": [{"id": "c1", "type": "function", "extra_content": extra,
                           "function": {"name": "read_file", "arguments": "{\"path\": \"a\"}"}}]}
    calls = parse_tool_calls(raw)
    assert calls[0].extra == {"extra_content": extra}
    wire = wire_messages([ChatMessage(role="assistant", content="", tool_calls=calls)])
    assert wire[0]["tool_calls"][0]["extra_content"] == extra
    # a call without extras goes out exactly as before
    plain = parse_tool_calls({"tool_calls": [{"id": "c2", "function": {"name": "x", "arguments": "{}"}}]})
    assert "extra_content" not in wire_messages([ChatMessage(role="assistant", content="", tool_calls=plain)])[0]["tool_calls"][0]
