"""responses adapter against a local fake /responses server: sse parsing, tools, auth modes, retry on 401."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from harness import chatgpt_auth, models
from harness.config import HarnessConfig, ProviderConfig
from harness.providers.base import (
    ChatMessage,
    ChatRequest,
    ProviderError,
    ToolCallRequest,
    ToolSpec,
)
from harness.providers.gateway import Gateway
from harness.providers.responses import ResponsesAdapter, iter_sse, read_stream, wire_input
from harness.tools.cli import resolve_native


def sse(*events: tuple[str, dict]) -> bytes:
    return "".join(f"event: {kind}\ndata: {json.dumps(data)}\n\n" for kind, data in events).encode()


def text_stream(text: str, usage: dict | None = None) -> bytes:
    item = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]}
    return sse(
        ("response.created", {"type": "response.created", "response": {"status": "in_progress"}}),
        ("response.output_text.delta", {"type": "response.output_text.delta", "delta": text}),
        ("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": item}),
        ("response.completed", {"type": "response.completed", "response": {
            "status": "completed", "model": "fake-model-1", "output": [],
            "usage": usage or {"input_tokens": 11, "output_tokens": 5},
        }}),
    )


def call_stream(name: str, arguments: str, call_id: str = "call_1") -> bytes:
    item = {"type": "function_call", "id": "fc_1", "call_id": call_id, "name": name, "arguments": arguments}
    return sse(
        ("response.output_item.done", {"type": "response.output_item.done", "output_index": 0, "item": item}),
        ("response.completed", {"type": "response.completed", "response": {
            "status": "completed", "usage": {"input_tokens": 20, "output_tokens": 7}}}),
    )


class FakeResponses:
    # scripted /responses endpoint: each request pops the next (status, body) reply and is recorded
    def __init__(self) -> None:
        self.replies: list[tuple[int, bytes]] = []
        self.requests: list[dict] = []
        self.models_body: dict = {"data": [{"id": "m-1"}]}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a) -> None:
                pass

            def _reply(self, status: int, body: bytes, kind: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                outer.requests.append({"path": self.path, "headers": dict(self.headers)})
                self._reply(200, json.dumps(outer.models_body).encode(), "application/json")

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length))
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                status, raw = outer.replies.pop(0)
                self._reply(status, raw, "text/event-stream" if status == 200 else "application/json")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def api():
    server = FakeResponses()
    yield server
    server.close()


def ask(text: str = "hi", **kw) -> ChatRequest:
    return ChatRequest(messages=[ChatMessage(role="user", content=text)], model="m-1", **kw)


def test_text_chat_with_api_key(api):
    api.replies.append((200, text_stream("hello there")))
    adapter = ResponsesAdapter("r", api.base, api_key="sk-test")
    request = ChatRequest(
        messages=[ChatMessage(role="system", content="be brief"), ChatMessage(role="user", content="hi")],
        model="m-1", max_tokens=77,
    )
    resp = adapter.chat(request)
    assert resp.text == "hello there"
    assert resp.model == "fake-model-1"
    assert (resp.prompt_tokens, resp.completion_tokens) == (11, 5)
    sent = api.requests[0]
    assert sent["path"] == "/v1/responses"
    assert sent["headers"]["Authorization"] == "Bearer sk-test"
    body = sent["body"]
    assert body["instructions"] == "be brief"
    assert body["store"] is False and body["stream"] is True
    assert body["max_output_tokens"] == 77
    assert body["input"] == [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hi"}]}]
    assert "temperature" not in body and "tools" not in body


def test_bare_host_gets_v1():
    assert ResponsesAdapter("r", "https://example.com/").base_url == "https://example.com/v1"
    assert ResponsesAdapter("r", "https://example.com/v1/").base_url == "https://example.com/v1"


def test_function_call_output_becomes_tool_call(api):
    api.replies.append((200, call_stream("read_file", '{"path": "a.txt"}')))
    adapter = ResponsesAdapter("r", api.base, api_key="k")
    spec = ToolSpec(name="read_file", description="read", parameters={"type": "object", "properties": {"path": {"type": "string"}}})
    resp = adapter.chat(ask(tools=[spec]))
    assert resp.text == ""
    assert resp.tool_calls == [ToolCallRequest(id="call_1", name="read_file", args={"path": "a.txt"})]
    assert api.requests[0]["body"]["tools"] == [
        {"type": "function", "name": "read_file", "description": "read", "parameters": spec.parameters}
    ]
    assert (resp.prompt_tokens, resp.completion_tokens) == (20, 7)


@pytest.mark.parametrize(("arguments", "message"), [("{broken", "not valid json"), ("[1]", "json object")])
def test_bad_arguments_set_error_field(api, arguments, message):
    api.replies.append((200, call_stream("t", arguments)))
    resp = ResponsesAdapter("r", api.base, api_key="k").chat(ask())
    assert resp.tool_calls[0].args == {} and message in resp.tool_calls[0].error


def test_history_translation():
    history = [
        ChatMessage(role="system", content="rules"),
        ChatMessage(role="user", content="fix it"),
        ChatMessage(role="assistant", content="looking", tool_calls=[ToolCallRequest(id="c1", name="grep", args={"q": "x"})]),
        ChatMessage(role="tool", content="3 hits", tool_call_id="c1"),
        ChatMessage(role="system", content="summary of earlier work"),
        ChatMessage(role="assistant", content="done"),
    ]
    instructions, items = wire_input(history)
    assert instructions == "rules"
    assert [i["type"] for i in items] == ["message", "message", "function_call", "function_call_output", "message", "message"]
    assert items[2] == {"type": "function_call", "call_id": "c1", "name": "grep", "arguments": '{"q": "x"}'}
    assert items[3] == {"type": "function_call_output", "call_id": "c1", "output": "3 hits"}
    assert items[4]["role"] == "developer"
    assert items[5]["content"] == [{"type": "output_text", "text": "done"}]


def test_signed_in_mode_shape_and_bearer(api):
    api.replies.append((200, text_stream("ok")))
    adapter = ResponsesAdapter("c", api.base, token_getter=lambda force: "tok-1", protocol="chatgpt")
    assert adapter.protocol == "chatgpt"
    adapter.chat(ask(max_tokens=50))
    sent = api.requests[0]
    assert sent["headers"]["Authorization"] == "Bearer tok-1"
    assert sent["headers"]["session_id"]
    assert "max_output_tokens" not in sent["body"]
    assert sent["body"]["instructions"]
    assert sent["body"]["store"] is False and sent["body"]["stream"] is True


def test_401_refreshes_and_retries_once(api):
    api.replies += [(401, b'{"error": "expired"}'), (200, text_stream("after refresh"))]
    forced: list[bool] = []

    def getter(force: bool) -> str:
        forced.append(force)
        return "new" if force else "old"

    resp = ResponsesAdapter("c", api.base, token_getter=getter).chat(ask())
    assert resp.text == "after refresh"
    assert forced == [False, True]
    assert [r["headers"]["Authorization"] for r in api.requests] == ["Bearer old", "Bearer new"]


def test_second_401_is_raised_without_a_third_try(api):
    api.replies += [(401, b"{}"), (401, b"{}")]
    with pytest.raises(ProviderError) as info:
        ResponsesAdapter("c", api.base, token_getter=lambda force: "t").chat(ask())
    assert info.value.status == 401
    assert len(api.requests) == 2


def test_static_key_401_is_not_retried(api):
    api.replies.append((401, b"{}"))
    with pytest.raises(ProviderError) as info:
        ResponsesAdapter("r", api.base, api_key="bad").chat(ask())
    assert info.value.status == 401 and len(api.requests) == 1


def test_need_login_becomes_401_provider_error(api):
    def getter(force: bool) -> str:
        raise chatgpt_auth.NeedLogin("run login")

    with pytest.raises(ProviderError) as info:
        ResponsesAdapter("c", api.base, token_getter=getter).chat(ask())
    assert info.value.status == 401 and "run login" in str(info.value)
    assert api.requests == []


def test_http_error_and_stream_failure(api):
    api.replies.append((429, b'{"error": "slow down"}'))
    with pytest.raises(ProviderError) as info:
        ResponsesAdapter("r", api.base, api_key="k").chat(ask())
    assert info.value.status == 429
    api.replies.append((200, sse(("response.failed", {"type": "response.failed", "response": {"error": {"code": "server_error"}}}))))
    with pytest.raises(ProviderError, match="server_error"):
        ResponsesAdapter("r", api.base, api_key="k").chat(ask())
    api.replies.append((200, sse(("response.created", {"type": "response.created"}))))
    with pytest.raises(ProviderError, match="stream_interrupted"):
        ResponsesAdapter("r", api.base, api_key="k").chat(ask())


def test_unreachable_is_provider_error():
    with pytest.raises(ProviderError) as info:
        ResponsesAdapter("r", "http://127.0.0.1:1/v1", api_key="k").chat(ask(), timeout_s=2)
    assert info.value.status == 0


def test_delta_only_stream_keeps_text():
    lines = iter(
        sse(
            ("response.output_text.delta", {"type": "response.output_text.delta", "delta": "par"}),
            ("response.output_text.delta", {"type": "response.output_text.delta", "delta": "tial"}),
            ("response.completed", {"type": "response.completed", "response": {"status": "completed"}}),
        ).decode().splitlines(keepends=True)
    )
    final = read_stream(lines)
    assert final["output"][0]["content"][0]["text"] == "partial"


def test_iter_sse_joins_data_lines_and_skips_comments():
    raw = ": ping\nevent: a\ndata: one\ndata: two\n\ndata: [DONE]\n"
    assert list(iter_sse(iter(raw.splitlines(keepends=True)))) == [("a", "one\ntwo"), (None, "[DONE]")]


def test_ping_and_list_models(api):
    adapter = ResponsesAdapter("r", api.base, api_key="k")
    assert adapter.ping() is True
    assert adapter.list_models() == ["m-1"]
    api.models_body = {"models": [{"slug": "plan-a", "visibility": "list"}, {"slug": "x", "visibility": "hide"}]}
    assert adapter.list_models() == ["plan-a"]
    assert ResponsesAdapter("r", "http://127.0.0.1:1/v1", api_key="k").ping(timeout_s=1) is False


def write_login(home, access: str = "stored-token") -> None:
    # a ready sign-in on disk, as login would have left it
    store = chatgpt_auth.Store(home)
    store.save({"active": "u", "accounts": {"u": {
        "subject": "u", "client_id": "cid", "access_token": access, "refresh_token": "r",
        "expires_at": time.time() + 3600, "plan_usage": True, "email": "me@example.com",
    }}})


def test_gateway_chatgpt_protocol_uses_stored_token(api, tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path))
    write_login(tmp_path)
    api.replies.append((200, text_stream("via gateway")))
    config = HarnessConfig(providers=[
        ProviderConfig(name="chatgpt", base_url=api.base, protocol_type="chatgpt", default_model="m-1"),
    ])
    gateway = Gateway(config=config)
    resp = gateway.chat("chatgpt", ask())
    assert resp.text == "via gateway" and resp.served_by == "chatgpt"
    assert api.requests[0]["headers"]["Authorization"] == "Bearer stored-token"
    assert resolve_native("auto", config, "chatgpt") is True


def test_gateway_openai_responses_protocol(api):
    api.replies.append((200, text_stream("plain key")))
    config = HarnessConfig(providers=[
        ProviderConfig(name="o", base_url=api.base, protocol_type="openai-responses", api_key="sk-1"),
    ])
    assert Gateway(config=config).chat("o", ask()).text == "plain key"
    assert api.requests[0]["headers"]["Authorization"] == "Bearer sk-1"
    assert resolve_native("auto", config, "o") is True


def test_models_discover_for_responses_protocols(api, tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path))
    found = models.discover("openai-responses", api.base, "sk-1", 5)
    assert found.source == "live" and [m.id for m in found.models] == ["m-1"]
    assert api.requests[-1]["path"] == "/v1/models"
    # not signed in: refused without a request
    count = len(api.requests)
    refused = models.discover("chatgpt", api.base, "", 5)
    assert refused.source == "none" and refused.reason == "unauthorized"
    assert len(api.requests) == count
    # signed in: plan list shape, hidden models dropped, bearer is the stored token
    write_login(tmp_path)
    api.models_body = {"models": [{"slug": "gpt-a", "visibility": "list"}, {"slug": "gpt-b", "visibility": "hide"}]}
    found = models.discover("chatgpt", api.base, "", 5)
    assert [m.id for m in found.models] == ["gpt-a"]
    assert api.requests[-1]["headers"]["Authorization"] == "Bearer stored-token"


def test_probe_through_provider_test(api, tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path))
    write_login(tmp_path)
    api.models_body = {"models": [{"slug": "gpt-a", "visibility": "list"}]}
    api.replies.append((200, text_stream("pong")))
    result = models.provider_test("chatgpt", api.base, "", "chatgpt", "", probe=True)
    assert result["ok"] and result["models"] == ["gpt-a"] and result["probe"]["ok"]
    assert api.requests[-1]["body"]["model"] == "gpt-a"
