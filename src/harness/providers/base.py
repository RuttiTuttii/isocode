"""provider contracts, everything else must speak these types."""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, Field

# keep roles tiny so adapters stay compatible with both apis
Role = Literal["system", "user", "assistant", "tool"]


class ChatMessage(BaseModel):
    # one message in a chat, no fancy unions for now
    role: Role
    content: str


class ChatRequest(BaseModel):
    # what the core sends, adapters translate me to wire format
    messages: list[ChatMessage] = Field(min_length=1)
    model: str = "default"
    max_tokens: int = Field(default=1024, gt=0, le=200000)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)


class ChatResponse(BaseModel):
    # what adapters return, core only trusts this shape
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    duration_ms: int = 0
    # which provider really answered, differs from the requested one after a fallback
    served_by: str = ""


class ProviderError(RuntimeError):
    # typed failure so gateway can decide retry vs circuit-break
    def __init__(self, provider: str, message: str, status: int = 0):
        super().__init__(f"[{provider}] {message}")
        self.provider = provider
        self.status = status


class ProviderAdapter(Protocol):
    # plug-and-play rule from the manifesto, implement me, do not touch core
    name: str
    protocol: str

    def ping(self, timeout_s: float = 5.0) -> bool:
        # cheap liveness check, used by doctor and circuit breaker
        ...

    def chat(self, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        # blocking call for now, async comes later with the pool
        ...

    def list_models(self, timeout_s: float = 10.0) -> list[str]:
        # best effort, empty list means "i dunno, use fallback"
        ...
