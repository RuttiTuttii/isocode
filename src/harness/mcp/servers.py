"""mcp servers: mcp.json (user, trusted project, plugins), lazy startup, tool search and validated calls through the hub."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from harness.mcp.client import McpClient, McpError, McpProvider, StdioMcpClient
from harness.mcp.http_client import HttpMcpClient, display_url
from harness.mcp.hub import Hub
from harness.mcp.trust import atomic_write_private, trust_state
from harness.mcp.types import ToolResult

_NAME = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
# ${VAR} and ${VAR:-default}, the Claude Code syntax
_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")
_SECRET_NAME = re.compile(r"(TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|AUTH|CREDENTIAL|PRIVATE_?KEY|COOKIE|(^|_)KEY$)")
_HTTP_KINDS = ("http", "streamable-http", "streamablehttp")
MAX_TIMEOUT_S = 600.0


@dataclass
class ServerSpec:
    name: str
    command: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)
    cwd: str | None = None
    enabled: bool = True
    timeout_s: float = 30.0
    transport: str = "stdio"
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    source: str = "user"


def mcp_config_path() -> Path:
    # the user file is always read; a project file only after the person trusted it (mcp/trust.py)
    from harness.gitprovision import harness_home

    return harness_home() / "mcp.json"


def expand_vars(text: str) -> tuple[str, list[str]]:
    # ${VAR} reads the shell, ${VAR:-default} falls back when it is unset or empty, returns the text and unset names
    missing: list[str] = []

    def sub(match: re.Match[str]) -> str:
        value = os.environ.get(match.group(1))
        if value:
            return value
        if match.group(2) is not None:
            return match.group(2)
        missing.append(match.group(1))
        return value or ""

    return _VAR.sub(sub, text), missing


def looks_secret(key: str, value: str) -> bool:
    # a literal that looks like a key or token: by its name or by its shape; a reference to a shell variable is fine
    from harness.stream import redact

    if not value or _VAR.fullmatch(value):
        return False
    if _VAR.search(value):
        rest = _VAR.sub("", value)
        return redact(f"{key}={rest}") != f"{key}={rest}"
    name = key.upper().replace("-", "_")
    return bool(_SECRET_NAME.search(name)) or redact(f"{key}={value}") != f"{key}={value}"


def _kind(raw: dict[str, Any]) -> str:
    kind = raw.get("type")
    if isinstance(kind, str) and kind.strip():
        return kind.strip().lower().replace("_", "-")
    return "http" if "url" in raw and "command" not in raw else "stdio"


def parse_entries(servers: Any, source: str, warnings: list[str]) -> dict[str, ServerSpec]:
    # one parser for every origin: the user file, a trusted project file, plugin entries
    specs: dict[str, ServerSpec] = {}
    if not isinstance(servers, dict):
        warnings.append(f"{source}: mcpServers must be an object")
        return specs
    for name, raw in servers.items():
        if not _NAME.match(str(name)) or not isinstance(raw, dict):
            warnings.append(f"{name}: skipped, bad name or entry")
            continue
        spec = _parse_one(name, raw, source, warnings)
        if spec is not None:
            specs[name] = spec
    return specs


def _parse_one(name: str, raw: dict[str, Any], source: str, warnings: list[str]) -> ServerSpec | None:
    kind = _kind(raw)
    try:
        timeout = min(float(raw.get("timeout", 30)), MAX_TIMEOUT_S)
    except (TypeError, ValueError):
        warnings.append(f"{name}: skipped, timeout is not a number")
        return None
    enabled = bool(raw.get("enabled", True))
    if kind == "sse":
        warnings.append(f"{name}: skipped, the legacy sse transport is not supported, use type http if the server has a streamable http endpoint")
        return None
    if kind in _HTTP_KINDS:
        return _parse_http(name, raw, source, warnings, enabled, timeout)
    if kind != "stdio":
        warnings.append(f"{name}: skipped, unknown type {kind}")
        return None
    command = raw.get("command")
    args = raw.get("args", [])
    cmd = ([command] if isinstance(command, str) else list(command or [])) + [str(a) for a in args if isinstance(args, list)]
    if not cmd or not all(isinstance(c, str) and c for c in cmd):
        warnings.append(f"{name}: skipped, no command")
        return None
    cmd_out: list[str] = []
    for part in cmd:
        text, missing = expand_vars(part)
        if missing:
            warnings.append(f"{name}: command refers to unset {', '.join(missing)}")
        cmd_out.append(text)
    env: dict[str, str] = {}
    for key, value in (raw.get("env") or {}).items():
        # ${VAR} comes from the host environment, so a secret lives in the shell and not in this file
        env[key], missing = expand_vars(str(value))
        if missing:
            warnings.append(f"{name}: env {key} refers to unset {', '.join(missing)}")
    cwd = raw.get("cwd")
    if isinstance(cwd, str):
        cwd, missing = expand_vars(cwd)
        if missing:
            warnings.append(f"{name}: cwd refers to unset {', '.join(missing)}")
    return ServerSpec(name, cmd_out, env, cwd if isinstance(cwd, str) else None, enabled, timeout, source=source)


def _parse_http(name: str, raw: dict[str, Any], source: str, warnings: list[str], enabled: bool, timeout: float) -> ServerSpec | None:
    url, missing = expand_vars(str(raw.get("url", "")).strip())
    if missing:
        warnings.append(f"{name}: url refers to unset {', '.join(missing)}")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        warnings.append(f"{name}: skipped, url must be http:// or https://")
        return None
    headers: dict[str, str] = {}
    for key, value in (raw.get("headers") or {}).items():
        text, missing = expand_vars(str(value))
        if missing:
            # a header with an empty secret would only make the server answer 401, so it is left out
            warnings.append(f"{name}: header {key} left out, it refers to unset {', '.join(missing)}")
            continue
        headers[str(key)] = text
    if headers and parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        warnings.append(f"{name}: headers go over plain http to {parts.hostname}")
    return ServerSpec(name, [], {}, None, enabled, timeout, "http", url, headers, source)


def _read_servers(path: Path, warnings: list[str]) -> Any:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        servers = data["mcpServers"]
        if not isinstance(servers, dict):
            raise TypeError("mcpServers must be an object")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        warnings.append(f"{path}: not a valid mcp config ({exc})")
        return None
    return servers


def load_specs(
    path: Path | None = None,
    project_root: Path | str | None = None,
    extra: dict[str, dict[str, Any]] | None = None,
    extra_source: str = "plugin",
) -> tuple[dict[str, ServerSpec], list[str]]:
    # same shape other clients use: {"mcpServers": {"name": {"command": "npx", "args": [...], "env": {...}}}}
    # order of weight: user file, trusted project .mcp.json, extra entries (plugins); a clash keeps the heavier one
    path = path or mcp_config_path()
    warnings: list[str] = []
    specs: dict[str, ServerSpec] = {}
    if path.is_file():
        servers = _read_servers(path, warnings)
        if servers is not None:
            specs = parse_entries(servers, "user", warnings)
    layers: list[tuple[str, dict[str, ServerSpec]]] = []
    if project_root is not None:
        layers.append(("project", _load_project(project_root, warnings)))
    if extra:
        layers.append((extra_source, parse_entries(extra, extra_source, warnings)))
    for label, found in layers:
        for name, spec in found.items():
            if name in specs:
                warnings.append(f"{name}: {label} server ignored, {specs[name].source} already has one with this name")
            else:
                specs[name] = spec
    return specs, warnings


def _load_project(root: Path | str, warnings: list[str]) -> dict[str, ServerSpec]:
    state = trust_state(root)
    if state["state"] == "no_file":
        return {}
    if state["state"] != "trusted":
        why = "changed since you trusted it" if state["state"] == "changed" else "not trusted"
        warnings.append(f"project servers from {state['path']} skipped: file {why}, run: harness mcp trust {state['root']}")
        return {}
    servers = _read_servers(Path(state["path"]), warnings)
    return parse_entries(servers, "project", warnings) if servers is not None else {}


class McpManager:
    # servers start on first use, so a configured server costs nothing until the model reaches for it
    def __init__(self, specs: dict[str, ServerSpec], hub: Hub | None = None):
        self.specs = specs
        self.hub = hub or Hub()
        self._clients: dict[str, McpClient] = {}
        self._tools: dict[str, list[dict[str, Any]]] = {}
        self._errors: dict[str, str] = {}

    def _client(self, name: str) -> McpClient:
        spec = self.specs.get(name)
        if spec is None:
            raise KeyError(f"unknown mcp server: {name}, known: {', '.join(sorted(self.specs)) or 'none'}")
        if not spec.enabled:
            raise KeyError(f"mcp server {name} is switched off")
        if name not in self._clients:
            client: McpClient
            if spec.transport == "http":
                client = HttpMcpClient(name, spec.url, spec.headers, spec.timeout_s)
            else:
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
            tools = self._tools.get(name)
            # what the schemas of this server would cost in the context if all of them were loaded, an estimate (chars / 4)
            tokens = sum(len(json.dumps(tool, ensure_ascii=False)) // 4 for tool in tools) if tools is not None else None
            rows.append({"name": name, "enabled": spec.enabled, "state": state, "tools": len(tools) if tools is not None else None,
                         "schema_tokens": tokens, "error": self._errors.get(name, ""),
                         "command": display_url(spec.url) if spec.transport == "http" else " ".join(spec.command),
                         "transport": spec.transport, "url": display_url(spec.url) if spec.url else "", "source": spec.source})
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
        # tool_search prints server.tool, weaker models pass that whole name back
        if tool not in known and tool.startswith(f"{server}.") and tool[len(server) + 1:] in known:
            tool = tool[len(server) + 1:]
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


def plugin_entries(warnings: list[str]) -> dict[str, dict[str, Any]]:
    # servers of enabled plugins; a broken plugin state only warns, the user's own servers still load
    from harness.plugins import plugin_mcp_servers

    try:
        return plugin_mcp_servers()
    except (OSError, ValueError, KeyError) as exc:
        warnings.append(f"plugin mcp servers skipped: {exc}")
        return {}


def load_all_specs(
    path: Path | None = None, project_root: Path | str | None = None
) -> tuple[dict[str, ServerSpec], list[str]]:
    # user file, trusted project file and enabled plugins, the set chat and doctor work with
    early: list[str] = []
    extra = plugin_entries(early)
    specs, warnings = load_specs(path, project_root, extra=extra or None, extra_source="plugin")
    return specs, early + warnings


def probe_servers(path: Path | None = None, project_root: Path | str | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    # what doctor shows: every enabled server is started once, its tools listed, then it is closed again
    specs, warnings = load_all_specs(path, project_root)
    manager = McpManager(specs)
    try:
        return manager.status(probe=True), warnings
    finally:
        manager.close()


# editing mcp.json from the cli and the ui: the file is the user's, so unknown keys and other servers stay as they are

def _read_raw(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"mcpServers": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(f"{path} is not valid json ({exc}), fix or remove it first") from exc
    if not isinstance(data, dict) or not isinstance(data.get("mcpServers", {}), dict):
        raise ValueError(f"{path} has no mcpServers object")
    data.setdefault("mcpServers", {})
    return data


def _write_raw(path: Path, data: dict[str, Any]) -> None:
    # write next to the file and swap, a crash must not leave half a config behind
    atomic_write_private(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _mask_header(key: str, value: str) -> str:
    return "***" if looks_secret(key, value) else value


def list_raw(path: Path | None = None) -> list[dict[str, Any]]:
    # configured servers exactly as written, nothing is started; a literal secret in a header is masked
    data = _read_raw(path or mcp_config_path())
    rows = []
    for name, raw in data["mcpServers"].items():
        if not isinstance(raw, dict):
            continue
        command = raw.get("command")
        kind = _kind(raw)
        rows.append({
            "name": name, "enabled": bool(raw.get("enabled", True)),
            "command": command if isinstance(command, str) else " ".join(command or []),
            "args": [str(a) for a in raw.get("args", []) if isinstance(raw.get("args"), list)],
            "env": [{"key": k, "value": str(v)} for k, v in (raw.get("env") or {}).items()],
            "timeout": float(raw.get("timeout", 30)),
            "transport": "http" if kind in _HTTP_KINDS else kind if kind == "sse" else "stdio",
            "url": str(raw.get("url", "")),
            "headers": [{"key": k, "value": _mask_header(str(k), str(v))} for k, v in (raw.get("headers") or {}).items()],
        })
    return rows


def add_server(
    name: str, command: str, args: list[str], env: dict[str, str], timeout: float, path: Path | None = None,
    url: str = "", headers: dict[str, str] | None = None, kind: str = "",
) -> None:
    path = path or mcp_config_path()
    headers = headers or {}
    kind = (kind or ("http" if url else "stdio")).lower()
    if not _NAME.match(name):
        raise ValueError("name must be 1 to 40 characters: letters, digits, _ and -")
    if kind not in ("stdio", "http", "sse"):
        raise ValueError("type must be stdio, http or sse")
    if kind == "stdio":
        if url or headers:
            raise ValueError("--url and --header need --type http")
        if not command.strip():
            raise ValueError("command must not be empty")
    else:
        if command.strip() or args or env:
            raise ValueError("--command, --arg and --env belong to stdio servers, not to --url")
        if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname:
            raise ValueError("url must start with http:// or https://")
    if not 1 <= timeout <= MAX_TIMEOUT_S:
        raise ValueError(f"timeout must be 1..{int(MAX_TIMEOUT_S)} seconds")
    for key, value in env.items():
        # a key written here would sit in a plain file: the shell variable is the place for a secret
        if looks_secret(key, value):
            raise ValueError(f"env {key} looks like a secret, write ${{VAR}} and keep the value in your shell")
    for key, value in headers.items():
        if looks_secret(key, value):
            raise ValueError(f"header {key} looks like a secret, write ${{VAR}} (for example Bearer ${{TOKEN}}) and keep the value in your shell")
    if looks_secret("url", url.split("?", 1)[1] if "?" in url else ""):
        raise ValueError("the url query looks like a secret, write ${VAR} and keep the value in your shell")
    data = _read_raw(path)
    if name in data["mcpServers"]:
        raise ValueError(f"server {name} already exists, remove it first")
    if kind == "stdio":
        entry: dict[str, Any] = {"command": command.strip(), "args": args}
        if env:
            entry["env"] = env
    else:
        entry = {"type": kind, "url": url.strip()}
        if headers:
            entry["headers"] = headers
    if timeout != 30:
        entry["timeout"] = timeout
    data["mcpServers"][name] = entry
    _write_raw(path, data)


def remove_server(name: str, path: Path | None = None) -> None:
    path = path or mcp_config_path()
    data = _read_raw(path)
    if name not in data["mcpServers"]:
        raise KeyError(f"unknown mcp server: {name}")
    del data["mcpServers"][name]
    _write_raw(path, data)


def set_server_enabled(name: str, enabled: bool, path: Path | None = None) -> None:
    path = path or mcp_config_path()
    data = _read_raw(path)
    entry = data["mcpServers"].get(name)
    if not isinstance(entry, dict):
        raise KeyError(f"unknown mcp server: {name}")
    entry["enabled"] = enabled
    _write_raw(path, data)
