"""mcp servers: the user-level mcp.json, lazy startup, tool search and validated calls through the hub."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness.mcp.client import McpError, McpProvider, StdioMcpClient
from harness.mcp.hub import Hub
from harness.mcp.types import ToolResult

_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
MAX_TIMEOUT_S = 600.0


@dataclass
class ServerSpec:
    name: str
    command: list[str]
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    enabled: bool = True
    timeout_s: float = 30.0


def mcp_config_path() -> Path:
    # user level only on purpose: a file inside a cloned project could start any program on this machine
    from harness.gitprovision import harness_home

    return harness_home() / "mcp.json"


def load_specs(path: Path | None = None) -> tuple[dict[str, ServerSpec], list[str]]:
    # same shape other clients use: {"mcpServers": {"name": {"command": "npx", "args": [...], "env": {...}}}}
    path = path or mcp_config_path()
    if not path.is_file():
        return {}, []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        servers = data["mcpServers"]
        if not isinstance(servers, dict):
            raise TypeError("mcpServers must be an object")
    except (ValueError, KeyError, TypeError) as exc:
        return {}, [f"{path}: not a valid mcp config ({exc})"]
    specs: dict[str, ServerSpec] = {}
    warnings: list[str] = []
    for name, raw in servers.items():
        if not _NAME.match(name) or not isinstance(raw, dict):
            warnings.append(f"{name}: skipped, bad name or entry")
            continue
        if "url" in raw or raw.get("type") in ("http", "sse", "streamable-http"):
            warnings.append(f"{name}: skipped, only stdio servers are supported")
            continue
        command = raw.get("command")
        args = raw.get("args", [])
        cmd = ([command] if isinstance(command, str) else list(command or [])) + [str(a) for a in args if isinstance(args, list)]
        if not cmd or not all(isinstance(c, str) and c for c in cmd):
            warnings.append(f"{name}: skipped, no command")
            continue
        env: dict[str, str] = {}
        for key, value in (raw.get("env") or {}).items():
            # ${VAR} comes from the host environment, so a secret lives in the shell and not in this file
            missing = [v for v in _VAR.findall(str(value)) if v not in os.environ]
            if missing:
                warnings.append(f"{name}: env {key} refers to unset {', '.join(missing)}")
            env[key] = _VAR.sub(lambda m: os.environ.get(m.group(1), ""), str(value))
        timeout = min(float(raw.get("timeout", 30)), MAX_TIMEOUT_S)
        specs[name] = ServerSpec(name, cmd, env, raw.get("cwd"), bool(raw.get("enabled", True)), timeout)
    return specs, warnings


class McpManager:
    # servers start on first use, so a configured server costs nothing until the model reaches for it
    def __init__(self, specs: dict[str, ServerSpec], hub: Hub | None = None):
        self.specs = specs
        self.hub = hub or Hub()
        self._clients: dict[str, StdioMcpClient] = {}
        self._tools: dict[str, list[dict[str, Any]]] = {}
        self._errors: dict[str, str] = {}

    def _client(self, name: str) -> StdioMcpClient:
        spec = self.specs.get(name)
        if spec is None:
            raise KeyError(f"unknown mcp server: {name}, known: {', '.join(sorted(self.specs)) or 'none'}")
        if not spec.enabled:
            raise KeyError(f"mcp server {name} is switched off")
        if name not in self._clients:
            client = StdioMcpClient(name, spec.command, spec.env, spec.cwd, spec.timeout_s)
            self._clients[name] = client
            self.hub.register(McpProvider(client))
        return self._clients[name]

    def tools(self, name: str) -> list[dict[str, Any]]:
        if name not in self._tools:
            try:
                self._tools[name] = self._client(name).list_tools()
                self._errors.pop(name, None)
            except McpError as exc:
                self._errors[name] = str(exc)
                raise
        return self._tools[name]

    def status(self, probe: bool = False) -> list[dict[str, Any]]:
        # probe=True starts every enabled server and lists its tools, that is what doctor needs
        rows = []
        for name, spec in self.specs.items():
            if probe and spec.enabled:
                try:
                    self.tools(name)
                except (McpError, KeyError):
                    pass
            if not spec.enabled:
                state = "off"
            elif name in self._errors:
                state = "down"
            elif name in self._tools:
                state = "ok"
            else:
                state = "idle"
            rows.append({"name": name, "enabled": spec.enabled, "state": state,
                         "tools": len(self._tools[name]) if name in self._tools else None, "error": self._errors.get(name, "")})
        return rows

    def search(self, query: str, server: str = "", limit: int = 8) -> tuple[list[dict[str, Any]], list[str]]:
        # name hits weigh three times a description hit, an empty query lists the first tools of each server
        words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 1]
        scored: list[tuple[int, str, dict[str, Any]]] = []
        notes: list[str] = []
        for name, spec in self.specs.items():
            if not spec.enabled or (server and name != server):
                continue
            try:
                tools = self.tools(name)
            except (McpError, KeyError) as exc:
                notes.append(f"{name}: {exc}")
                continue
            for tool in tools:
                name_words = set(re.findall(r"[a-z0-9]+", tool["name"].lower()))
                desc = str(tool.get("description", "")).lower()
                score = sum(3 * (w in name_words or w in tool["name"].lower()) + (w in desc) for w in words)
                if score or not words:
                    scored.append((score, f"{name}.{tool['name']}", {**tool, "server": name}))
        scored.sort(key=lambda r: (-r[0], r[1]))
        rows = [r[2] for r in scored[:limit]]
        if len(scored) > limit:
            notes.append(f"{len(scored) - limit} more matches, narrow the query")
        return rows, notes

    def call(self, server: str, tool: str, args: dict[str, Any]) -> ToolResult:
        known = {t["name"]: t for t in self.tools(server)}
        spec = known.get(tool)
        if spec is None:
            raise KeyError(f"{server} has no tool {tool}, use tool_search to find the right name")
        required = (spec.get("inputSchema") or {}).get("required", [])
        missing = [k for k in required if k not in args]
        if missing:
            raise ValueError(f"{server}.{tool} needs args: {', '.join(missing)}")
        return self.hub.call(server, tool, args)

    def cached_tools(self) -> list[dict[str, Any]]:
        # every tool schema that was already listed, the context meter counts what is NOT in the context
        return [tool for tools in self._tools.values() for tool in tools]

    def close(self) -> None:
        for client in self._clients.values():
            client.close()


def probe_servers(path: Path | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    # what doctor shows: every enabled server is started once, its tools listed, then it is closed again
    specs, warnings = load_specs(path)
    manager = McpManager(specs)
    try:
        return manager.status(probe=True), warnings
    finally:
        manager.close()
