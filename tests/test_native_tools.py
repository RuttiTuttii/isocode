"""native tool calling on the wire: neutral history to openai and anthropic formats and back."""

from __future__ import annotations

import json

import httpx
import pytest

from harness.providers.anthropic import AnthropicAdapter
from harness.providers.base import ChatMessage, ChatRequest, ProviderError, ToolCallRequest, ToolSpec
from harness.providers.ollama import OllamaAdapter
from harness.providers.openai import OpenAIAdapter

SPEC = ToolSpec(name="read_file", description="read", parameters={"type": "object", "properties": {"path": {"type": "string"}}})
CALL = ToolCallRequest(id="c1", name="read_file", args={"path": "a.py"})


class _Resp:
    def __init__(self, payload: dict):
        self._payload, self.status_code, self.text = payload, 200, str(payload)

    def json(self) -> dict:
        return self._payload


def _history() -> list[ChatMessage]:
    return [
        ChatMessage(role="system", content="sys"),
        ChatMessage(role="user", content="go"),
        ChatMessage(role="assistant", content="reading", tool_calls=[CALL, ToolCallRequest(id="c2", name="list_dir")]),
        ChatMessage(role="tool", content="[tool read_file: ok]", tool_call_id="c1"),
        ChatMessage(role="tool", content="[tool list_dir: ok]", tool_call_id="c2"),
    ]


def _capture(monkeypatch, response: dict) -> dict:
    seen: dict = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, body=json)
        return _Resp(response)

    monkeypatch.setattr(httpx, "post", fake_post)
    return seen


def test_openai_sends_tools_and_replays_calls_with_json_string_arguments(monkeypatch) -> None:
    seen = _capture(monkeypatch, {"model": "m", "choices": [{"message": {"content": "ok"}}]})
    OpenAIAdapter("o", "http://x").chat(ChatRequest(messages=_history(), tools=[SPEC]))
    body = seen["body"]
    assert body["tools"] == [{"type": "function", "function": {"name": "read_file", "description": "read", "parameters": SPEC.parameters}}]
    assistant = body["messages"][2]
    assert assistant["role"] == "assistant" and assistant["content"] == "reading"
    assert assistant["tool_calls"][0] == {"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "a.py"}'}}
    assert body["messages"][3] == {"role": "tool", "tool_call_id": "c1", "content": "[tool read_file: ok]"}


def test_openai_without_tools_keeps_the_old_payload(monkeypatch) -> None:
    seen = _capture(monkeypatch, {"model": "m", "choices": [{"message": {"content": "hi"}}]})
    OpenAIAdapter("o", "http://x").chat(ChatRequest(messages=[ChatMessage(role="user", content="hi")]))
    assert "tools" not in seen["body"] and seen["body"]["messages"] == [{"role": "user", "content": "hi"}]


def test_openai_parses_tool_calls_with_null_content_and_bad_arguments(monkeypatch) -> None:
    message = {"content": None, "tool_calls": [
        {"id": "a", "type": "function", "function": {"name": "grep", "arguments": '{"pattern": "x"}'}},
        {"id": "b", "type": "function", "function": {"name": "run", "arguments": "{oops"}},
        {"id": "c", "type": "function", "function": {"name": "glob", "arguments": "[1]"}},
        {"type": "function", "function": {"name": "list_dir", "arguments": ""}},
    ]}
    _capture(monkeypatch, {"model": "m", "choices": [{"message": message}], "usage": {"prompt_tokens": 4, "completion_tokens": 2}})
    resp = OpenAIAdapter("o", "http://x").chat(ChatRequest(messages=[ChatMessage(role="user", content="go")], tools=[SPEC]))
    assert resp.text == "" and resp.prompt_tokens == 4
    ok, bad_json, not_object, no_id = resp.tool_calls
    assert (ok.name, ok.args, ok.error) == ("grep", {"pattern": "x"}, "")
    assert "not valid json" in bad_json.error and "json object" in not_object.error
    assert no_id.id == "call_3" and no_id.args == {} and no_id.error == ""


def test_anthropic_wire_uses_tool_blocks_and_merges_results(monkeypatch) -> None:
    seen = _capture(monkeypatch, {"model": "m", "content": [{"type": "text", "text": "ok"}], "usage": {}})
    AnthropicAdapter("a", "http://x", "k").chat(ChatRequest(messages=_history(), tools=[SPEC]))
    body = seen["body"]
    assert body["system"] == "sys"
    assert body["tools"] == [{"name": "read_file", "description": "read", "input_schema": SPEC.parameters}]
    assert body["messages"][1] == {"role": "assistant", "content": [
        {"type": "text", "text": "reading"},
        {"type": "tool_use", "id": "c1", "name": "read_file", "input": {"path": "a.py"}},
        {"type": "tool_use", "id": "c2", "name": "list_dir", "input": {}},
    ]}
    # both results of one assistant turn sit in one user message, anthropic rejects them split
    assert body["messages"][2] == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "c1", "content": "[tool read_file: ok]"},
        {"type": "tool_result", "tool_use_id": "c2", "content": "[tool list_dir: ok]"},
    ]} and len(body["messages"]) == 3


def test_anthropic_parses_tool_use_blocks(monkeypatch) -> None:
    content = [{"type": "text", "text": "let me look"}, {"type": "tool_use", "id": "t1", "name": "grep", "input": {"pattern": "x"}},
               {"type": "tool_use", "id": "t2", "name": "run", "input": "nope"}]
    _capture(monkeypatch, {"model": "m", "content": content, "usage": {"input_tokens": 3, "output_tokens": 1}})
    resp = AnthropicAdapter("a", "http://x", "k").chat(ChatRequest(messages=[ChatMessage(role="user", content="go")], tools=[SPEC]))
    assert resp.text == "let me look" and [c.id for c in resp.tool_calls] == ["t1", "t2"]
    assert resp.tool_calls[0].args == {"pattern": "x"} and "json object" in resp.tool_calls[1].error


def test_ollama_refuses_native_tools_instead_of_dropping_them(monkeypatch) -> None:
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("must not reach the network"))
    adapter = OllamaAdapter("l", "http://x")
    with pytest.raises(ProviderError) as info:
        adapter.chat(ChatRequest(messages=[ChatMessage(role="user", content="hi")], tools=[SPEC]))
    assert info.value.status == 400
    with pytest.raises(ProviderError):
        adapter.chat(ChatRequest(messages=_history()))
    assert json.dumps(CALL.model_dump())  # neutral type stays serialisable for the event log
