"""ida stub, honest no-op until a real IDA sidecar is configured."""

from __future__ import annotations

import shutil
from typing import Any

from harness.mcp.types import ToolResult


class IdaProvider:
    # manifesto allows no-op degradation, but it must say so out loud
    name = "ida-pro-mcp"

    def __init__(self, binary: str = "ida64"):
        self.binary = binary

    def ping(self) -> bool:
        # true only when the real binary exists on PATH
        return shutil.which(self.binary) is not None

    def call(self, tool: str, args: dict[str, Any]) -> ToolResult:
        # without IDA installed there is nothing truthful to return
        if not self.ping():
            return ToolResult(tool=tool, ok=False, error="IDA Pro not installed, analysis skipped")
        return ToolResult(tool=tool, ok=False, error="IDA sidecar protocol lands after v0.1")
