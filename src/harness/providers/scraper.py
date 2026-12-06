"""model scraper, discovers models when /v1/models is missing or lies."""

from __future__ import annotations

from harness.providers.base import ProviderAdapter

# last-resort names to probe when the server tells us nothing
_FALLBACK_FAMILIES: dict[str, list[str]] = {
    "openai": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini"],
    "anthropic": ["claude-3-5-haiku-latest", "claude-3-5-sonnet-latest"],
    "ollama": ["llama3.1:8b", "qwen2.5:7b", "mistral:7b"],
    "openai-responses": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini"],
    "chatgpt": ["gpt-5", "gpt-5-mini"],
}

# tiny probe message so ping-by-chat does not burn many tokens
_PROBE_TEXT = "ping"


def family_hints(protocol: str) -> list[str]:
    # встроенные подсказки протокола, отдаются только когда сервер не назвал моделей
    return list(_FALLBACK_FAMILIES.get(protocol, []))


def discover_models(adapter: ProviderAdapter, timeout_s: float = 10.0) -> list[str]:
    # first trust the adapter, only scrape if it comes back empty
    direct = adapter.list_models(timeout_s=timeout_s)
    if direct:
        return sorted(set(direct))
    # nothing listed, return family hints so ui still has something to show
    return list(_FALLBACK_FAMILIES.get(adapter.protocol, []))


def probe_model(adapter: ProviderAdapter, model: str, timeout_s: float = 20.0) -> bool:
    # one tiny chat to see if the model id is real, false means skip it
    from harness.providers.base import ChatMessage, ChatRequest

    try:
        resp = adapter.chat(
            ChatRequest(messages=[ChatMessage(role="user", content=_PROBE_TEXT)], model=model),
            timeout_s=timeout_s,
        )
        return bool(resp.text)
    except Exception:
        # any failure here just means "not usable", swallow it on purpose
        return False
