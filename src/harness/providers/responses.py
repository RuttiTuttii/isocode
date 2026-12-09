"""openai responses wire adapter: POST {base}/responses over server-sent events, also the chatgpt sign-in route.

the stream and the item shapes follow microsoft/FreeHand (src/freehand/runtime/providers.py, MIT), rewritten for the
harness contracts. with a token getter (chatgpt sign-in) the request is store=false, streamed, without max_output_tokens.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any
from urllib.parse import urlsplit

import httpx

from harness.chatgpt_auth import AuthError, NeedLogin, parse_model_list
from harness.providers.base import (
    CHAT_TIMEOUT_S,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    ProviderError,
    ToolCallRequest,
    ToolSpec,
)

# a signed-in request needs instructions, this is the smallest neutral text
DEFAULT_INSTRUCTIONS = "You are a helpful assistant."

# returns an access token; True asks for a forced refresh after a 401
TokenGetter = Callable[[bool], str]


def iter_sse(lines: Iterator[str]) -> Iterator[tuple[str | None, str]]:
    # (event, data) pairs from decoded server-sent-events lines
    event: str | None = None
    data: list[str] = []
    for raw in lines:
        line = raw.rstrip("\r\n")
        if not line:
            if data:
                yield event, "\n".join(data)
            event, data = None, []
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        value = value.removeprefix(" ")
        if field == "event":
            event = value
        elif field == "data":
            data.append(value)
    if data:
        yield event, "\n".join(data)


class StreamFailure(Exception):
    # the service reported a failure inside the stream
    def __init__(self, code: str | None, body: str):
        super().__init__(code or "stream failure")
        self.code = code
        self.body = body


def read_stream(lines: Iterator[str]) -> dict[str, Any]:
    # assembles a streamed call into the response object a non-streamed call returns: output items come from
    # response.output_item.done, the final response.completed or response.incomplete supplies status and usage
    items: list[tuple[int, dict[str, Any]]] = []
    deltas: list[str] = []
    for event, data in iter_sse(lines):
        if data.strip() == "[DONE]":
            break
        try:
            d = json.loads(data)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        kind = d.get("type") or event or ""
        if kind == "response.output_text.delta" and isinstance(d.get("delta"), str):
            deltas.append(d["delta"])
        elif kind == "response.output_item.done" and isinstance(d.get("item"), dict):
            items.append((int(d.get("output_index", len(items))), d["item"]))
        elif kind in ("response.completed", "response.incomplete"):
            final = dict(d.get("response") or {})
            if items:
                final["output"] = [it for _, it in sorted(items, key=lambda p: p[0])]
            elif not final.get("output") and deltas:
                # no finished items came through, keep the streamed text instead of losing the answer
                final["output"] = [{"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "".join(deltas)}]}]
            return final
        elif kind == "response.failed":
            err = (d.get("response") or {}).get("error") or {}
            raise StreamFailure(err.get("code"), json.dumps({"error": err}))
        elif kind == "error":
            raise StreamFailure(d.get("code") or (d.get("error") or {}).get("code"), data)
    raise StreamFailure("stream_interrupted", "the stream ended before response.completed")


def wire_input(messages: list[ChatMessage]) -> tuple[str, list[dict]]:
    # neutral history to (instructions, input items): leading system messages become instructions, later ones
    # developer messages, assistant tool calls become function_call items, role tool becomes function_call_output
    instructions: list[str] = []
    items: list[dict] = []
    for m in messages:
        if m.role == "system":
            if items:
                items.append({"type": "message", "role": "developer", "content": [{"type": "input_text", "text": m.content}]})
            else:
                instructions.append(m.content)
        elif m.role == "user":
            content = [{"type": "input_text", "text": m.content}]
            content += [{"type": "input_image", "image_url": img.data_url} for img in m.images]
            items.append({"type": "message", "role": "user", "content": content})
        elif m.role == "assistant":
            if m.content:
                items.append({"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": m.content}]})
            for c in m.tool_calls:
                items.append({"type": "function_call", "call_id": c.id, "name": c.name, "arguments": json.dumps(c.args, ensure_ascii=False)})
        else:
            items.append({"type": "function_call_output", "call_id": m.tool_call_id, "output": m.content})
    return "\n\n".join(instructions), items


def wire_tools(tools: list[ToolSpec]) -> list[dict]:
    return [{"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters} for t in tools]


def parse_output(output: list[dict]) -> tuple[str, list[ToolCallRequest]]:
    # text of the assistant messages and the function calls, a broken arguments string becomes an error field
    text = ""
    calls: list[ToolCallRequest] = []
    for it in output:
        if not isinstance(it, dict):
            continue
        if it.get("type") == "message" and it.get("role", "assistant") == "assistant":
            for part in it.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "output_text":
                    text += part.get("text") or ""
        elif it.get("type") == "function_call":
            args: dict = {}
            error = ""
            try:
                parsed = json.loads(it.get("arguments") or "{}")
                if isinstance(parsed, dict):
                    args = parsed
                else:
                    error = "arguments must be a json object"
            except ValueError as exc:
                error = f"arguments are not valid json: {exc}"
            calls.append(ToolCallRequest(id=str(it.get("call_id") or it.get("id") or f"call_{len(calls)}"), name=str(it.get("name", "")), args=args, error=error))
    return text, calls


class ResponsesAdapter:
    # plain httpx, two auth modes: a static api key, or a token getter for the chatgpt sign-in
    protocol = "openai-responses"

    def __init__(self, name: str, base_url: str, api_key: str = "", token_getter: TokenGetter | None = None,
                 protocol: str = ""):
        self.name = name
        base = base_url.rstrip("/")
        # base_url is the api root with its version; a bare host gets /v1 like the openai adapter's routes
        if urlsplit(base).path in ("", "/"):
            base += "/v1"
        self.base_url = base
        self.api_key = api_key
        self.token_getter = token_getter
        if protocol:
            self.protocol = protocol
        # one id per adapter keeps the signed-in route on one cache (FreeHand measured 98% prefix hits with it)
        self._session_id = str(uuid.uuid4())

    def _token(self, force: bool = False) -> str:
        # the credential for this request, auth failures become typed provider errors
        if self.token_getter is None:
            return self.api_key
        try:
            return self.token_getter(force)
        except NeedLogin as exc:
            raise ProviderError(self.name, str(exc), 401) from None
        except AuthError as exc:
            raise ProviderError(self.name, str(exc)) from None

    def _headers(self, token: str) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if self.token_getter is not None:
            headers["session_id"] = self._session_id
        return headers

    def ping(self, timeout_s: float = 5.0) -> bool:
        # the models route is the cheapest liveness probe; a missing sign-in counts as not alive
        try:
            resp = httpx.get(f"{self.base_url}/models", headers=self._headers(self._token()), timeout=timeout_s)
            return resp.status_code < 500
        except (httpx.HTTPError, ProviderError):
            return False

    def list_models(self, timeout_s: float = 10.0) -> list[str]:
        # best effort, empty means the scraper falls back to hints
        try:
            resp = httpx.get(f"{self.base_url}/models", headers=self._headers(self._token()), timeout=timeout_s)
            if resp.status_code != 200:
                return []
            return [m["slug"] for m in parse_model_list(resp.json())]
        except (httpx.HTTPError, ProviderError, ValueError, KeyError):
            return []

    def _payload(self, request: ChatRequest) -> dict:
        instructions, items = wire_input(request.messages)
        payload: dict[str, Any] = {"model": request.model, "input": items, "store": False, "stream": True}
        if self.token_getter is not None:
            # the signed-in route requires instructions and rejects max_output_tokens
            payload["instructions"] = instructions or DEFAULT_INSTRUCTIONS
        else:
            if instructions:
                payload["instructions"] = instructions
            payload["max_output_tokens"] = request.max_tokens
        # temperature is left out on purpose: reasoning models reject it on this api
        if request.tools:
            payload["tools"] = wire_tools(request.tools)
        return payload

    def _stream_once(self, payload: dict, token: str, timeout_s: float) -> dict[str, Any]:
        # one streamed call; an http error status is raised as ProviderError with the status
        try:
            with httpx.stream("POST", f"{self.base_url}/responses", json=payload, headers=self._headers(token), timeout=timeout_s) as resp:
                if resp.status_code >= 400:
                    resp.read()
                    raise ProviderError(self.name, f"http {resp.status_code}: {resp.text[:500]}", resp.status_code)
                return read_stream(resp.iter_lines())
        except httpx.HTTPError as exc:
            raise ProviderError(self.name, f"network failure: {exc.__class__.__name__}") from exc
        except StreamFailure as exc:
            raise ProviderError(self.name, f"stream failed ({exc.code or 'no code'}): {exc.body[:300]}") from exc

    def chat(self, request: ChatRequest, timeout_s: float = CHAT_TIMEOUT_S) -> ChatResponse:
        payload = self._payload(request)
        started = time.monotonic()
        token = self._token()
        try:
            final = self._stream_once(payload, token, timeout_s)
        except ProviderError as exc:
            # a signed-in token may have been revoked or lapsed early: refresh once and retry once
            if exc.status != 401 or self.token_getter is None:
                raise
            final = self._stream_once(payload, self._token(True), timeout_s)
        elapsed_ms = int((time.monotonic() - started) * 1000)
        try:
            text, calls = parse_output(final.get("output") or [])
            usage = final.get("usage") or {}
            return ChatResponse(
                text=text,
                tool_calls=calls,
                model=str(final.get("model") or request.model),
                prompt_tokens=int(usage.get("input_tokens", 0) or 0),
                completion_tokens=int(usage.get("output_tokens", 0) or 0),
                duration_ms=elapsed_ms,
            )
        except (ValueError, TypeError, AttributeError) as exc:
            raise ProviderError(self.name, f"bad response shape: {exc}") from exc
