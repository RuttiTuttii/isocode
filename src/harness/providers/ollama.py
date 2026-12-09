"""ollama adapter, local openai-ish api with its own tags endpoint."""

from __future__ import annotations

import time

import httpx

from harness.providers.base import ChatRequest, ChatResponse, ProviderError
from harness.providers.openai import wire_messages


class OllamaAdapter:
    # ollama is local-first, so timeouts can be generous, models load slowly
    protocol = "ollama"

    def __init__(self, name: str, base_url: str, api_key: str = ""):
        # api key is usually empty for ollama, keep the arg for symmetry
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def ping(self, timeout_s: float = 5.0) -> bool:
        # /api/tags is the native ollama probe, always try it first
        try:
            resp = httpx.get(f"{self.base_url}/api/tags", timeout=timeout_s)
            return resp.status_code < 500
        except httpx.HTTPError:
            # daemon down means false, caller decides what to do
            return False

    def list_models(self, timeout_s: float = 10.0) -> list[str]:
        # try native tags first, then openai-compatible models as backup
        try:
            resp = httpx.get(f"{self.base_url}/api/tags", timeout=timeout_s)
            if resp.status_code == 200:
                data = resp.json()
                names = [m["name"] for m in data.get("models", []) if "name" in m]
                if names:
                    return names
        except (httpx.HTTPError, ValueError, KeyError):
            # fall through to the second probe, no drama
            pass
        try:
            resp = httpx.get(f"{self.base_url}/v1/models", timeout=timeout_s)
            if resp.status_code != 200:
                return []
            return [i["id"] for i in resp.json().get("data", []) if "id" in i]
        except (httpx.HTTPError, ValueError, KeyError):
            # both probes failed, scraper will use hardcoded names
            return []

    def chat(self, request: ChatRequest, timeout_s: float = 120.0) -> ChatResponse:
        # older builds drop `tools` without a word, the model would then work blind: refuse, the caller uses text mode
        if request.tools or any(m.role == "tool" or m.tool_calls for m in request.messages):
            raise ProviderError(self.name, "native tool calling is not supported by this adapter, use text tools", 400)
        # reuse openai chat shape, most ollama builds understand it
        payload = {
            "model": request.model,
            # pictures ride as image_url parts, the openai-compatible route of ollama takes them
            "messages": wire_messages(request.messages),
            "temperature": request.temperature,
        }
        started = time.monotonic()
        try:
            resp = httpx.post(
                f"{self.base_url}/v1/chat/completions",
                json=payload,
                timeout=timeout_s,
            )
        except httpx.HTTPError as exc:
            raise ProviderError(self.name, f"network failure: {exc}") from exc
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if resp.status_code >= 400:
            raise ProviderError(self.name, f"http {resp.status_code}: {resp.text[:500]}", resp.status_code)
        try:
            data = resp.json()
            text = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {})
        except (ValueError, KeyError, IndexError) as exc:
            raise ProviderError(self.name, f"bad response shape: {exc}") from exc
        return ChatResponse(
            text=text,
            model=data.get("model", request.model),
            prompt_tokens=int(usage.get("prompt_tokens", 0)),
            completion_tokens=int(usage.get("completion_tokens", 0)),
            duration_ms=elapsed_ms,
        )
