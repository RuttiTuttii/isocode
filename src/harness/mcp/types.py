"""mcp contracts, every sidecar and fallback speaks these."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, Field


class ToolResult(BaseModel):
    # uniform envelope, ok=false always carries a human-readable error
    tool: str
    ok: bool = True
    result: Any = None
    error: str = ""
    fallback_used: bool = False
    # the server answered and the tool itself said no (mcp isError): the server is healthy, the breaker must not count it
    tool_error: bool = False


class ToolProvider(Protocol):
    # plug-and-play rule, implement me to add a new sidecar
    name: str

    def ping(self) -> bool:
        # cheap liveness probe for the breaker and doctor
        ...

    def call(self, tool: str, args: dict[str, Any]) -> ToolResult:
        # one tool invocation, raise on transport failure so breaker counts it
        ...


class SidecarConfig(BaseModel):
    # how to spawn an external analyzer, empty command means builtin only
    command: list[str] = Field(default_factory=list)
    timeout_s: float = 30.0
    max_failures: int = 3
    cooldown_s: float = 60.0
