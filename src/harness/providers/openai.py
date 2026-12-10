"""openai wire adapter, speaks /v1/chat/completions and /v1/models."""

from __future__ import annotations

import json
import re
import time
from urllib.parse import urlsplit

import httpx

from harness.providers.base import (
    CHAT_TIMEOUT_S,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    ProviderError,
    ToolCallRequest,
    ToolSpec,
)

# a base url that already names its api version (/v1, /v1beta/openai, /api/openai) keeps it,
# a bare host gets /v1 like before
_VERSIONED = re.compile(r"/(v\d+[a-z0-9]*|openai)(/openai)?$", re.IGNORECASE)


def api_url(base_url: str, path: str) -> str:
    # path is the route after the version, e.g. "/chat/completions" or "/models"
    base = base_url.rstrip("/")
    if _VERSIONED.search(urlsplit(base).path):
        return base + path
    return base + "/v1" + path


def model_id(raw: str) -> str:
    # gemini's openai route lists ids as "models/gemini-...", the chat route takes the bare name
    return raw[len("models/"):] if raw.startswith("models/") else raw


def wire_messages(messages: list[ChatMessage]) -> list[dict]:
    # neutral history to openai wire: assistant tool calls carry json-string arguments, results go by id
    out: list[dict] = []
    for m in messages:
        if m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
        elif m.tool_calls:
            calls = []
            for c in m.tool_calls:
                call = {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.args, ensure_ascii=False)}}
                # gemini 3 rejects a replayed call without the thought signature it sent with it
                if c.extra.get("extra_content"):
                    call["extra_content"] = c.extra["extra_content"]
                calls.append(call)
            out.append({"role": "assistant", "content": m.content or None, "tool_calls": calls})
        elif m.images:
            # a picture turns the content into parts: text first, then one image_url part per picture
            parts: list[dict] = [{"type": "text", "text": m.content}] if m.content else []
            parts += [{"type": "image_url", "image_url": {"url": img.data_url}} for img in m.images]
            out.append({"role": m.role, "content": parts})
        else:
            out.append({"role": m.role, "content": m.content})
    return out


def wire_tools(tools: list[ToolSpec]) -> list[dict]:
    return [{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}} for t in tools]


def parse_tool_calls(message: dict) -> list[ToolCallRequest]:
    # arguments arrive as a json string, a broken one becomes an error the loop can report back
    calls: list[ToolCallRequest] = []
    for i, raw in enumerate(message.get("tool_calls") or []):
        fn = raw.get("function", {})
        args: dict = {}
        error = ""
        try:
            parsed = json.loads(fn.get("arguments") or "{}")
            if isinstance(parsed, dict):
                args = parsed
            else:
                error = "arguments must be a json object"
        except ValueError as exc:
            error = f"arguments are not valid json: {exc}"
        extra = {"extra_content": raw["extra_content"]} if isinstance(raw.get("extra_content"), dict) else {}
        calls.append(ToolCallRequest(id=str(raw.get("id") or f"call_{i}"), name=str(fn.get("name", "")), args=args, error=error, extra=extra))
    return calls


class OpenAIAdapter:
    # plain httpx, no sdk magic, easier to mock and debug
    protocol = "openai"

    def __init__(self, name: str, base_url: str, api_key: str = ""):
        # strip slashes once here so urls below stay clean
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def _headers(self) -> dict[str, str]:
        # no key means probably a local proxy, skip auth header then
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def ping(self, timeout_s: float = 5.0) -> bool:
        # /v1/models is the cheapest "are you alive" probe we have
        try:
            resp = httpx.get(api_url(self.base_url, "/models"), headers=self._headers(), timeout=timeout_s)
            return resp.status_code < 500
        except httpx.HTTPError:
            # network hiccup means "not alive", not an exception for the caller
            return False

    def list_models(self, timeout_s: float = 10.0) -> list[str]:
        # best effort list, empty means scraper will try fallbacks
        try:
            resp = httpx.get(api_url(self.base_url, "/models"), headers=self._headers(), timeout=timeout_s)
            if resp.status_code != 200:
                return []
            data = resp.json()
            items = data.get("data", [])
            return [model_id(item["id"]) for item in items if "id" in item]
        except (httpx.HTTPError, ValueError, KeyError):
            # broken json or offline host, just admit we got nothing
            return []

    def chat(self, request: ChatRequest, timeout_s: float = CHAT_TIMEOUT_S) -> ChatResponse:
        # translate our contract into openai wire format, then back
        payload = {
            "model": request.model,
            "messages": wire_messages(request.messages),
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        if request.tools:
            payload["tools"] = wire_tools(request.tools)
        if request.reasoning_effort:
            payload["reasoning_effort"] = request.reasoning_effort
        started = time.monotonic()
        try:
            resp = httpx.post(
                api_url(self.base_url, "/chat/completions"),
                json=payload,
                headers=self._headers(),
                timeout=timeout_s,
            )
            if resp.status_code == 400 and "reasoning_effort" in payload:
                # models without reasoning levels reject the field; retry once without it
                payload.pop("reasoning_effort")
                resp = httpx.post(
                    f"{self.base_url}/v1/chat/completions",
                    json=payload,
                    headers=self._headers(),
                    timeout=timeout_s,
                )
        except httpx.HTTPError as exc:
            raise ProviderError(self.name, f"network failure: {exc}") from exc
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if resp.status_code >= 400:
            raise ProviderError(self.name, f"http {resp.status_code}: {resp.text[:500]}", resp.status_code)
        try:
            data = resp.json()
            message = data["choices"][0]["message"]
            # a tool-call answer has content null on most servers
            text = message.get("content") or ""
            calls = parse_tool_calls(message)
            usage = data.get("usage", {})
        except (ValueError, KeyError, IndexError, AttributeError) as exc:
            raise ProviderError(self.name, f"bad response shape: {exc}") from exc
        return ChatResponse(
            text=text,
            tool_calls=calls,
            model=data.get("model", request.model),
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            duration_ms=elapsed_ms,
        )
