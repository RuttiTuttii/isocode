"""curated catalog of ready-made mcp servers: one id, one mcp.json entry, what it needs on this machine."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from harness.mcp.servers import _NAME, _read_raw, add_server, expand_vars, mcp_config_path


@dataclass(frozen=True)
class Secret:
    # an environment variable the person has to set, the file only holds ${NAME}
    var: str
    hint: str


@dataclass(frozen=True)
class CatalogEntry:
    id: str
    title: str
    description: str
    transport: str
    # the mcp.json entry exactly as it is written, secrets only as ${VAR}
    entry: dict[str, Any]
    requires: tuple[str, ...] = ()
    secrets: tuple[Secret, ...] = ()
    homepage: str = ""
    note: str = ""


# every package name and url below was checked on 2026-12-06 (npm view, and a live initialize or 401 for http)
CATALOG: tuple[CatalogEntry, ...] = (
    CatalogEntry(
        id="playwright",
        title="Playwright (браузер)",
        description="Управление браузером: открыть страницу, прочитать, нажать, заполнить форму.",
        transport="stdio",
        # headless and isolated: no window, no profile lock, nothing saved to disk between runs
        entry={"command": "npx", "args": ["-y", "@playwright/mcp@latest", "--headless", "--isolated"], "timeout": 120},
        requires=("npx",),
        homepage="https://github.com/microsoft/playwright-mcp",
        note="Нужен установленный Chrome. Если его нет, дополни args: --browser chromium --executable-path /путь/к/chromium (проверено с /usr/bin/chromium) или один раз выполни npx playwright install chrome.",
    ),
    CatalogEntry(
        id="chrome-devtools",
        title="Chrome DevTools",
        description="Отладка страниц в Chrome: консоль, сеть, производительность, снимки.",
        transport="stdio",
        entry={"command": "npx", "args": ["-y", "chrome-devtools-mcp@latest", "--headless", "--isolated"], "timeout": 120},
        requires=("npx",),
        homepage="https://github.com/ChromeDevTools/chrome-devtools-mcp",
        note="Нужен установленный Chrome или Chromium.",
    ),
    CatalogEntry(
        id="deepwiki",
        title="DeepWiki",
        description="Вопросы по документации и коду открытых репозиториев GitHub.",
        transport="http",
        entry={"type": "http", "url": "https://mcp.deepwiki.com/mcp"},
        homepage="https://deepwiki.com",
    ),
    CatalogEntry(
        id="context7",
        title="Context7",
        description="Свежая документация библиотек и фреймворков по запросу.",
        transport="http",
        entry={"type": "http", "url": "https://mcp.context7.com/mcp"},
        homepage="https://context7.com",
    ),
    CatalogEntry(
        id="github",
        title="GitHub",
        description="Репозитории, issues и pull requests через официальный сервер GitHub.",
        transport="http",
        entry={"type": "http", "url": "https://api.githubcopilot.com/mcp/", "headers": {"Authorization": "Bearer ${GITHUB_TOKEN}"}},
        secrets=(Secret("GITHUB_TOKEN", "персональный токен: github.com/settings/tokens"),),
        homepage="https://github.com/github/github-mcp-server",
    ),
)


def get_entry(entry_id: str) -> CatalogEntry:
    for item in CATALOG:
        if item.id == entry_id:
            return item
    raise KeyError(f"unknown catalog id: {entry_id}, known: {', '.join(i.id for i in CATALOG)}")


def _missing_requires(item: CatalogEntry) -> list[str]:
    return [name for name in item.requires if shutil.which(name) is None]


def _added_names(path: Path) -> dict[str, str]:
    # which catalog id already sits in mcp.json: matched by the same command line or url, whatever the name is
    try:
        servers = _read_raw(path)["mcpServers"]
    except ValueError:
        return {}
    found: dict[str, str] = {}
    for name, raw in servers.items():
        if not isinstance(raw, dict):
            continue
        for item in CATALOG:
            if _same_target(item.entry, raw):
                found.setdefault(item.id, str(name))
    return found


def _same_target(want: dict[str, Any], have: dict[str, Any]) -> bool:
    if "url" in want:
        return str(have.get("url", "")).rstrip("/") == want["url"].rstrip("/")
    # for stdio the package spec is what identifies the server, flags may differ
    spec = next((a for a in want.get("args", []) if not str(a).startswith("-")), "")
    args = have.get("args") if isinstance(have.get("args"), list) else []
    got = next((a for a in args if not str(a).startswith("-")), "")
    return have.get("command") == want.get("command") and bool(spec) and spec == got


def catalog_rows(path: Path | None = None) -> list[dict[str, Any]]:
    # one row per entry with what this machine can do with it; nothing is started
    path = path or mcp_config_path()
    added = _added_names(path)
    rows = []
    for item in CATALOG:
        missing = _missing_requires(item)
        rows.append({
            "id": item.id, "title": item.title, "description": item.description, "transport": item.transport,
            "entry": item.entry, "requires": list(item.requires), "available": not missing, "missing": missing,
            "secrets": [{"var": s.var, "hint": s.hint, "set": bool(_env(s.var))} for s in item.secrets],
            "homepage": item.homepage, "note": item.note,
            "added": item.id in added, "added_as": added.get(item.id, ""),
        })
    return rows


def _env(var: str) -> str:
    return expand_vars("${" + var + "}")[0]


def add_from_catalog(entry_id: str, name: str = "", path: Path | None = None) -> dict[str, Any]:
    # writes the entry through add_server, so the same checks as for a hand-made server apply
    item = get_entry(entry_id)
    name = name or item.id
    if not _NAME.match(name):
        raise ValueError("name must be 1 to 40 characters: letters, digits, _ and -")
    warnings = [f"{item.id} needs {tool}, it was not found on PATH" for tool in _missing_requires(item)]
    warnings += [f"set {s.var} in your shell before using {name}: {s.hint}" for s in item.secrets if not _env(s.var)]
    raw = item.entry
    add_server(
        name, str(raw.get("command", "")), [str(a) for a in raw.get("args", [])], dict(raw.get("env", {})),
        float(raw.get("timeout", 30)), path, url=str(raw.get("url", "")), headers=dict(raw.get("headers", {})),
        kind=str(raw.get("type", "")),
    )
    return {"id": item.id, "name": name, "warnings": warnings}
