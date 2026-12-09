"""anthropic wire adapter, speaks /v1/messages and /v1/models."""

from __future__ import annotations

import time

import httpx

from harness.providers.base import (
    CHAT_TIMEOUT_S,
    ChatMessage,
    ChatRequest,
    ChatResponse,
    ProviderError,
    ToolCallRequest,
)

# anthropic wants this version header, otherwise it 400s
_ANTHROPIC_VERSION = "2023-06-01"


def wire_messages(messages: list[ChatMessage]) -> list[dict]:
    # neutral history to anthropic blocks: tool calls are tool_use blocks, results are tool_result blocks
    # in a user message, and results of one assistant turn have to share that single message
    out: list[dict] = []
    for m in messages:
        if m.role == "tool":
            block = {"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.content}
            last = out[-1] if out else None
            if last and last["role"] == "user" and isinstance(last["content"], list) and all(
                b["type"] == "tool_result" for b in last["content"]
            ):
                last["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
        elif m.tool_calls:
            blocks: list[dict] = [{"type": "text", "text": m.content}] if m.content else []
            blocks += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.args} for c in m.tool_calls]
            out.append({"role": "assistant", "content": blocks})
        elif m.images:
            # anthropic advises pictures before the text of the same message
            blocks = [{"type": "image", "source": {"type": "base64", "media_type": i.mime, "data": i.data}} for i in m.images]
            if m.content:
                blocks.append({"type": "text", "text": m.content})
            out.append({"role": m.role, "content": blocks})
        else:
            out.append({"role": m.role, "content": m.content})
    return out


class AnthropicAdapter:
    # same shape as openai adapter so gateway can swap us freely
    protocol = "anthropic"

    def __init__(self, name: str, base_url: str, api_key: str = ""):
        # keep base url clean, endpoints get appended below
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def _headers(self) -> dict[str, str]:
        # anthropic uses x-api-key, not bearer, do not mix them up
        return {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": _ANTHROPIC_VERSION,
        }

    def ping(self, timeout_s: float = 5.0) -> bool:
        # some proxies fake /v1/models, any non-5xx counts as alive
        try:
            resp = httpx.get(f"{self.base_url}/v1/models", headers=self._headers(), timeout=timeout_s)
            return resp.status_code < 500
        except httpx.HTTPError:
            # same deal as openai, offline is false, not an exception
            return False

    def list_models(self, timeout_s: float = 10.0) -> list[str]:
        # anthropic added /v1/models late, older proxies 404 here
        try:
            resp = httpx.get(f"{self.base_url}/v1/models", headers=self._headers(), timeout=timeout_s)
            if resp.status_code != 200:
                return []
            data = resp.json()
            items = data.get("data", [])
            return [item["id"] for item in items if "id" in item]
        except (httpx.HTTPError, ValueError, KeyError):
            # no list is fine, scraper has hardcoded fallbacks
            return []

    def chat(self, request: ChatRequest, timeout_s: float = CHAT_TIMEOUT_S) -> ChatResponse:
        # anthropic splits system out, so peel it off first
        system_parts = [m.content for m in request.messages if m.role == "system"]
        rest: list[ChatMessage] = [m for m in request.messages if m.role != "system"]
        # empty body after peeling system would 400, guard it
        if not rest:
            rest = [ChatMessage(role="user", content="hello")]
        payload = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "messages": wire_messages(rest),
        }
        if system_parts:
            payload["system"] = "\n".join(system_parts)
        if request.tools:
            payload["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.parameters} for t in request.tools
            ]
        started = time.monotonic()
        try:
            resp = httpx.post(
                f"{self.base_url}/v1/messages",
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
            blocks = data.get("content", [])
            text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            calls = [
                ToolCallRequest(id=str(b.get("id", "")), name=str(b.get("name", "")), args=b["input"] if isinstance(b.get("input"), dict) else {},
                                error="" if isinstance(b.get("input"), dict) else "input must be a json object")
                for b in blocks if b.get("type") == "tool_use"
            ]
            usage = data.get("usage", {})
        except (ValueError, KeyError) as exc:
            raise ProviderError(self.name, f"bad response shape: {exc}") from exc
        return ChatResponse(
            text=text,
            tool_calls=calls,
            model=data.get("model", request.model),
            prompt_tokens=int(usage.get("input_tokens", 0)),
            completion_tokens=int(usage.get("output_tokens", 0)),
            duration_ms=elapsed_ms,
        )
