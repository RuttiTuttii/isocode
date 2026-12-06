"""harness mcp import: copy server definitions from Claude Code or Codex into mcp.json, never a literal secret."""

from __future__ import annotations

import json
import os
import re
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from harness.mcp.servers import _NAME, _read_raw, _write_raw, looks_secret, mcp_config_path

_AUTH_PREFIX = re.compile(r"^(Bearer|Basic|Token)\s+(.+)$", re.IGNORECASE)


def claude_json_path() -> Path:
    override = os.environ.get("HARNESS_CLAUDE_JSON", "").strip()
    return Path(override) if override else Path.home() / ".claude.json"


def codex_config_path() -> Path:
    override = os.environ.get("HARNESS_CODEX_CONFIG", "").strip()
    if override:
        return Path(override)
    home = os.environ.get("CODEX_HOME", "").strip()
    return (Path(home) if home else Path.home() / ".codex") / "config.toml"


def _var_name(server: str, key: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", f"MCP_{server}_{key}".upper()).strip("_")


class _Scrub:
    # replaces literal secrets with ${NAME} references and remembers what it did, values are never stored
    def __init__(self, server: str):
        self.server = server
        self.vars: list[dict[str, str]] = []

    def env(self, env: dict[str, Any]) -> dict[str, str]:
        out: dict[str, str] = {}
        for key, value in env.items():
            text = str(value)
            if looks_secret(str(key), text):
                var = re.sub(r"[^A-Za-z0-9_]", "_", str(key)) or _var_name(self.server, "ENV")
                self.vars.append({"server": self.server, "field": f"env {key}", "var": var})
                text = "${" + var + "}"
            out[str(key)] = text
        return out

    def url(self, url: str) -> str:
        # a token in the query string is a secret too
        parts = urlsplit(url)
        if not parts.query:
            return url
        pairs = []
        for item in parts.query.split("&"):
            key, sep, value = item.partition("=")
            if sep and looks_secret(key, value):
                var = _var_name(self.server, key)
                self.vars.append({"server": self.server, "field": f"url parameter {key}", "var": var})
                item = f"{key}=" + "${" + var + "}"
            pairs.append(item)
        return urlunsplit(parts._replace(query="&".join(pairs)))

    def headers(self, headers: dict[str, Any]) -> dict[str, str]:
        out: dict[str, str] = {}
        for key, value in headers.items():
            text = str(value)
            if looks_secret(str(key), text):
                var = _var_name(self.server, str(key))
                self.vars.append({"server": self.server, "field": f"header {key}", "var": var})
                prefix = _AUTH_PREFIX.match(text)
                text = (prefix.group(1) + " " if prefix else "") + "${" + var + "}"
            out[str(key)] = text
        return out


def _from_claude(name: str, raw: dict[str, Any], scrub: _Scrub) -> dict[str, Any]:
    kind = str(raw.get("type") or ("http" if "url" in raw and "command" not in raw else "stdio")).lower()
    entry: dict[str, Any]
    if kind == "stdio":
        entry = {"command": raw.get("command", ""), "args": [str(a) for a in raw.get("args", [])]}
        if raw.get("env"):
            entry["env"] = scrub.env(raw["env"])
        if raw.get("cwd"):
            entry["cwd"] = raw["cwd"]
    else:
        entry = {"type": kind, "url": scrub.url(str(raw.get("url", "")))}
        if raw.get("headers"):
            entry["headers"] = scrub.headers(raw["headers"])
    return entry


def _from_codex(name: str, raw: dict[str, Any], scrub: _Scrub) -> dict[str, Any]:
    entry: dict[str, Any]
    if "url" in raw:
        entry = {"type": "http", "url": scrub.url(str(raw["url"]))}
        headers: dict[str, str] = scrub.headers(raw.get("http_headers") or {})
        # env_http_headers maps a header to the variable that holds its value
        for header, var in (raw.get("env_http_headers") or {}).items():
            headers[str(header)] = "${" + str(var) + "}"
        if raw.get("bearer_token_env_var"):
            headers["Authorization"] = "Bearer ${" + str(raw["bearer_token_env_var"]) + "}"
        if headers:
            entry["headers"] = headers
    else:
        entry = {"command": raw.get("command", ""), "args": [str(a) for a in raw.get("args", [])]}
        env = scrub.env(raw.get("env") or {})
        # env_vars lists variables passed through from the shell
        for var in raw.get("env_vars") or []:
            env.setdefault(str(var), "${" + str(var) + "}")
        if env:
            entry["env"] = env
        if raw.get("cwd"):
            entry["cwd"] = raw["cwd"]
    if raw.get("enabled") is False:
        entry["enabled"] = False
    timeout = raw.get("tool_timeout_sec")
    if isinstance(timeout, (int, float)) and 1 <= timeout <= 600 and timeout != 30:
        entry["timeout"] = timeout
    return entry


def _same_dir(a: str, b: Path) -> bool:
    try:
        return Path(a).expanduser().resolve() == b.resolve()
    except OSError:
        return False


def read_claude(project: Path | None, warnings: list[str]) -> dict[str, dict[str, Any]]:
    # later sources win like in Claude Code: user scope, then PROJECT/.mcp.json, then the local scope of the project
    found: dict[str, dict[str, Any]] = {}
    path = claude_json_path()
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise ValueError(f"{path} is not valid json ({exc})") from exc
    elif project is None:
        raise ValueError(f"{path} not found")
    layers: list[Any] = [data.get("mcpServers")]
    if project is not None:
        mcp_file = project / ".mcp.json"
        if mcp_file.is_file():
            try:
                layers.append(json.loads(mcp_file.read_text(encoding="utf-8")).get("mcpServers"))
            except ValueError as exc:
                warnings.append(f"{mcp_file}: not valid json ({exc})")
        for key, value in (data.get("projects") or {}).items():
            if isinstance(value, dict) and _same_dir(key, project):
                layers.append(value.get("mcpServers"))
    for layer in layers:
        if isinstance(layer, dict):
            found.update({k: v for k, v in layer.items() if isinstance(v, dict)})
    return found


def read_codex(warnings: list[str]) -> dict[str, dict[str, Any]]:
    path = codex_config_path()
    if not path.is_file():
        raise ValueError(f"{path} not found")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, OSError) as exc:
        raise ValueError(f"{path} is not valid toml ({exc})") from exc
    tables = data.get("mcp_servers") or {}
    return {k: v for k, v in tables.items() if isinstance(v, dict)} if isinstance(tables, dict) else {}


def import_servers(source: str, project: Path | None = None, dry_run: bool = False, replace: bool = False, path: Path | None = None) -> dict[str, Any]:
    # copies definitions into mcp.json; existing names stay unless replace, secrets become ${NAME} references
    path = path or mcp_config_path()
    warnings: list[str] = []
    if source == "claude":
        raw_servers = read_claude(project, warnings)
        convert = _from_claude
    elif source == "codex":
        raw_servers = read_codex(warnings)
        convert = _from_codex
    else:
        raise ValueError("source must be claude or codex")
    data = _read_raw(path)
    imported: list[str] = []
    replaced: list[str] = []
    skipped: list[dict[str, str]] = []
    secrets: list[dict[str, str]] = []
    for name, raw in raw_servers.items():
        if not _NAME.match(str(name)):
            skipped.append({"name": str(name), "reason": "bad name"})
            continue
        exists = name in data["mcpServers"]
        if exists and not replace:
            skipped.append({"name": name, "reason": "already in mcp.json, use --replace"})
            continue
        scrub = _Scrub(name)
        entry = convert(name, raw, scrub)
        if not entry.get("command") and not entry.get("url"):
            skipped.append({"name": name, "reason": "no command or url"})
            continue
        if entry.get("type") == "sse":
            warnings.append(f"{name}: imported, but the legacy sse transport is not supported yet and the server will be skipped")
        data["mcpServers"][name] = entry
        (replaced if exists else imported).append(name)
        secrets.extend(scrub.vars)
    for item in secrets:
        warnings.append(f"{item['server']}: {item['field']} looked like a secret and was replaced by ${{{item['var']}}}, set {item['var']} in your shell")
    if (imported or replaced) and not dry_run:
        _write_raw(path, data)
    return {"source": source, "dry_run": dry_run, "imported": imported, "replaced": replaced, "skipped": skipped, "secrets": secrets, "warnings": warnings}
