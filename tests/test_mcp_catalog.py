"""mcp catalog: entries stay valid, availability follows PATH, add --from-catalog, cli."""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from harness.cli import main
from harness.mcp import catalog
from harness.mcp.servers import list_raw, load_specs


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "home"
    monkeypatch.setenv("HARNESS_HOME", str(home))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    return home


def _run(capsys, *argv: str) -> tuple[int, dict]:
    code = main([*argv, "--json"])
    out = capsys.readouterr().out.strip()
    return code, json.loads(out.splitlines()[-1]) if out else {}


def test_every_entry_loads_as_a_server_and_holds_no_secret_literal(tmp_path: Path) -> None:
    path = tmp_path / "all.json"
    path.write_text(json.dumps({"mcpServers": {i.id: i.entry for i in catalog.CATALOG}}))
    specs, _ = load_specs(path)
    assert set(specs) == {i.id for i in catalog.CATALOG}
    for item in catalog.CATALOG:
        assert item.description and item.homepage.startswith("https://")
        assert specs[item.id].transport == item.transport
        # a header may only carry a placeholder, and every placeholder is declared as a secret
        for value in item.entry.get("headers", {}).values():
            assert "${" in value and any("${" + s.var + "}" in value for s in item.secrets)


def test_rows_report_missing_tools_and_secrets(monkeypatch) -> None:
    monkeypatch.setattr(catalog.shutil, "which", lambda name: None)
    rows = {r["id"]: r for r in catalog.catalog_rows()}
    assert rows["playwright"]["available"] is False and rows["playwright"]["missing"] == ["npx"]
    assert rows["deepwiki"]["available"] is True and rows["deepwiki"]["missing"] == []
    assert rows["github"]["secrets"][0]["var"] == "GITHUB_TOKEN" and rows["github"]["secrets"][0]["set"] is False
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    assert {r["id"]: r for r in catalog.catalog_rows()}["github"]["secrets"][0]["set"] is True


def test_add_writes_entry_warns_and_marks_added(capsys, _home: Path, monkeypatch) -> None:
    monkeypatch.setattr(catalog.shutil, "which", lambda name: None)
    code, out = _run(capsys, "mcp", "add", "--from-catalog", "github", "--name", "gh")
    assert code == 0 and out["added"] == {"id": "github", "name": "gh"}
    assert any("GITHUB_TOKEN" in w for w in out["warnings"])
    assert list_raw()[0]["headers"] == [{"key": "Authorization", "value": "Bearer ${GITHUB_TOKEN}"}]
    code, out = _run(capsys, "mcp", "add", "--from-catalog", "playwright")
    assert code == 0 and any("npx" in w for w in out["warnings"])
    code, out = _run(capsys, "mcp", "catalog")
    rows = {r["id"]: r for r in out["catalog"]}
    assert rows["github"]["added"] and rows["github"]["added_as"] == "gh" and rows["playwright"]["added"]
    assert not rows["deepwiki"]["added"]
    if _home.joinpath("mcp.json").exists():
        assert stat.S_IMODE((_home / "mcp.json").stat().st_mode) in (0o600, 0o666)


def test_add_errors_are_plain(capsys) -> None:
    code, out = _run(capsys, "mcp", "add", "--from-catalog", "nope")
    assert code == 2 and "unknown catalog id: nope" in out["error"]
    code, out = _run(capsys, "mcp", "add", "--from-catalog", "deepwiki", "--url", "https://x.example/mcp")
    assert code == 2 and "--from-catalog takes no" in out["error"]
    assert _run(capsys, "mcp", "add", "--from-catalog", "deepwiki")[0] == 0
    code, out = _run(capsys, "mcp", "add", "--from-catalog", "deepwiki")
    assert code == 2 and "already exists" in out["error"]
    code, out = _run(capsys, "mcp", "add")
    assert code == 2 and "NAME" in out["error"]


def test_added_entry_is_detected_by_package_not_by_flags(tmp_path: Path, _home: Path) -> None:
    _home.mkdir(parents=True)
    (_home / "mcp.json").write_text(json.dumps({"mcpServers": {"pw": {"command": "npx", "args": ["-y", "@playwright/mcp@latest", "--browser", "firefox"]}}}))
    rows = {r["id"]: r for r in catalog.catalog_rows()}
    assert rows["playwright"]["added_as"] == "pw" and not rows["chrome-devtools"]["added"]
