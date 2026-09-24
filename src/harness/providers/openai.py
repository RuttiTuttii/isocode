"""openai wire adapter, speaks /v1/chat/completions and /v1/models."""

from __future__ import annotations

import time

import httpx

from harness.providers.base import ChatRequest, ChatResponse, ProviderError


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
            resp = httpx.get(f"{self.base_url}/v1/models", headers=self._headers(), timeout=timeout_s)
            return resp.status_code < 500
        except httpx.HTTPError:
            # network hiccup means "not alive", not an exception for the caller
            return False

    def list_models(self, timeout_s: float = 10.0) -> list[str]:
        # best effort list, empty means scraper will try fallbacks
        try:
            resp = httpx.get(f"{self.base_url}/v1/models", headers=self._headers(), timeout=timeout_s)
            if resp.status_code != 200:
                return []
            data = resp.json()
            items = data.get("data", [])
            return [item["id"] for item in items if "id" in item]
        except (httpx.HTTPError, ValueError, KeyError):
            # broken json or offline host, just admit we got nothing
            return []

    def chat(self, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        # translate our contract into openai wire format, then back
        payload = {
            "model": request.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        started = time.monotonic()
        try:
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
