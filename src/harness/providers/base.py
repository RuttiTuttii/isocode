"""provider contracts, everything else must speak these types."""

from __future__ import annotations

from typing import Literal, Protocol

from pydantic import BaseModel, Field

# keep roles tiny so adapters stay compatible with both apis
Role = Literal["system", "user", "assistant", "tool"]


# one model answer may take minutes: slow upstreams hold the first request of a session for up to a minute
CHAT_TIMEOUT_S = 180.0


class ToolCallRequest(BaseModel):
    # one native tool call, protocol-neutral so a fallback to another provider can replay the history
    id: str
    name: str
    args: dict = Field(default_factory=dict)
    # set when the model sent arguments that are not a json object, the loop reports it back
    error: str = ""
    # opaque per-call data the provider wants back with the history (gemini: extra_content.google.thought_signature)
    extra: dict = Field(default_factory=dict)


class ToolSpec(BaseModel):
    # neutral tool description, adapters wrap it as openai function or anthropic input_schema
    name: str
    description: str
    parameters: dict


class ImagePart(BaseModel):
    # one picture riding with a user message, base64 so the history stays plain json
    mime: str
    data: str
    # the file name the person gave it, only for notes and error texts
    name: str = ""

    @property
    def data_url(self) -> str:
        return f"data:{self.mime};base64,{self.data}"


class ChatMessage(BaseModel):
    # one message in a chat; assistant messages may carry tool calls, role "tool" answers one by id
    role: Role
    content: str
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)
    tool_call_id: str = ""
    # pictures the person attached, only user messages carry them
    images: list[ImagePart] = Field(default_factory=list)
    # the person typed this one: compaction cuts only at such messages or at assistant messages, never inside a tool exchange
    typed: bool = False


class ChatRequest(BaseModel):
    # what the core sends, adapters translate me to wire format
    messages: list[ChatMessage] = Field(min_length=1)
    model: str = "default"
    max_tokens: int = Field(default=1024, gt=0, le=200000)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    # empty means plain chat, adapters that cannot do native tools must refuse instead of ignoring them
    tools: list[ToolSpec] = Field(default_factory=list)
    # optional reasoning effort hint ("none", "low", "medium", "high", "max", "xhigh"); empty leaves provider default
    reasoning_effort: str = ""


class ChatResponse(BaseModel):
    # what adapters return, core only trusts this shape
    text: str
    tool_calls: list[ToolCallRequest] = Field(default_factory=list)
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

    def chat(self, request: ChatRequest, timeout_s: float = CHAT_TIMEOUT_S) -> ChatResponse:
        # blocking call for now, async comes later with the pool
        ...

    def list_models(self, timeout_s: float = 10.0) -> list[str]:
        # best effort, empty list means "i dunno, use fallback"
        ...
