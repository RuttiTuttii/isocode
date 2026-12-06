"""mcp config shapes, variable expansion, import from Claude Code and Codex, project trust, merged sources, cli."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest
from fake_mcp_http import FakeHttpMcp

from harness.cli import main
from harness.mcp.servers import McpManager, add_server, expand_vars, list_raw, load_specs

LEAK = "sk-leak-0123456789abcdef0123"
SERVER = str(Path(__file__).with_name("fake_mcp_server.py"))


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "home"
    monkeypatch.setenv("HARNESS_HOME", str(home))
    monkeypatch.setenv("HARNESS_CLAUDE_JSON", str(tmp_path / "claude.json"))
    monkeypatch.setenv("HARNESS_CODEX_CONFIG", str(tmp_path / "codex.toml"))
    return home


def _run(capsys, *argv: str) -> tuple[int, dict]:
    code = main([*argv, "--json"])
    out = capsys.readouterr().out.strip()
    return code, json.loads(out.splitlines()[-1]) if out else {}


def test_expand_vars_supports_defaults(monkeypatch) -> None:
    monkeypatch.setenv("SET_VAR", "val")
    monkeypatch.setenv("EMPTY_VAR", "")
    monkeypatch.delenv("NOPE_VAR", raising=False)
    assert expand_vars("a-${SET_VAR}-${NOPE_VAR:-dflt}-${EMPTY_VAR:-e}-${SET_VAR:-x}") == ("a-val-dflt-e-val", [])
    assert expand_vars("${NOPE_VAR}") == ("", ["NOPE_VAR"])


def test_claude_code_shapes_load_with_expansion(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DOCS_TOKEN", "t0k")
    monkeypatch.setenv("BIN_DIR", "/opt/bin")
    monkeypatch.delenv("MISSING_TOKEN", raising=False)
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps({"mcpServers": {
        "local": {"type": "stdio", "command": "${BIN_DIR}/srv", "args": ["--port", "${PORT:-8080}"], "env": {"A": "${DOCS_TOKEN}"}, "cwd": "${BIN_DIR}"},
        "docs": {"type": "http", "url": "https://example.com/${AREA:-v1}/mcp", "headers": {"Authorization": "Bearer ${DOCS_TOKEN}", "X-Extra": "${MISSING_TOKEN}"}},
        "implicit": {"url": "http://localhost:9/mcp"},
        "legacy": {"type": "sse", "url": "https://example.com/sse"},
        "weird": {"type": "carrier-pigeon", "command": "x"},
        "plain": {"url": "http://example.com/mcp", "headers": {"X-A": "b"}},
    }}))
    specs, warnings = load_specs(path)
    assert set(specs) == {"local", "docs", "implicit", "plain"}
    assert specs["local"].command == ["/opt/bin/srv", "--port", "8080"] and specs["local"].env == {"A": "t0k"} and specs["local"].cwd == "/opt/bin"
    assert specs["docs"].transport == "http" and specs["docs"].url == "https://example.com/v1/mcp"
    # a header that refers to an unset variable is left out, not sent empty
    assert specs["docs"].headers == {"Authorization": "Bearer t0k"}
    assert specs["implicit"].transport == "http" and specs["local"].transport == "stdio"
    text = "\n".join(warnings)
    assert "legacy: skipped, the legacy sse transport" in text and "unknown type carrier-pigeon" in text
    assert "header X-Extra left out" in text and "plain http to example.com" in text


def test_list_raw_shows_transport_and_url_and_masks_header_secrets(tmp_path: Path) -> None:
    path = tmp_path / "mcp.json"
    add_server("web", "", [], {}, 30, path, url="https://example.com/mcp", headers={"Authorization": "Bearer ${T}", "X-Team": "red"})
    data = json.loads(path.read_text())
    data["mcpServers"]["web"]["headers"]["X-Api-Key"] = LEAK
    path.write_text(json.dumps(data))
    row = list_raw(path)[0]
    assert row["transport"] == "http" and row["url"] == "https://example.com/mcp"
    assert {h["key"]: h["value"] for h in row["headers"]} == {"Authorization": "Bearer ${T}", "X-Team": "red", "X-Api-Key": "***"}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 or os.name == "nt"


def test_add_rejects_literal_secret_headers_and_mixed_flags(capsys) -> None:
    code, out = _run(capsys, "mcp", "add", "web", "--url", "https://example.com/mcp", "--header", f"Authorization=Bearer {LEAK}")
    assert code == 2 and "looks like a secret" in out["error"] and LEAK not in json.dumps(out)
    code, out = _run(capsys, "mcp", "add", "web", "--url", "https://example.com/mcp", "--command", "npx")
    assert code == 2 and "exactly one" in out["error"]
    code, out = _run(capsys, "mcp", "add", "web", "--url", "https://example.com/mcp", "--header", "Authorization=Bearer ${TOKEN}")
    assert code == 0 and out["servers"][0]["transport"] == "http" and out["servers"][0]["headers"][0]["value"] == "Bearer ${TOKEN}"
    code, out = _run(capsys, "mcp", "add", "loc", "--command", "x", "--env", f"OPENAI_API_KEY={LEAK}")
    assert code == 2 and "looks like a secret" in out["error"]


def test_import_from_claude_code_replaces_secrets_and_skips_existing(tmp_path: Path, capsys) -> None:
    project = tmp_path / "proj"
    project.mkdir()
    (project / ".mcp.json").write_text(json.dumps({"mcpServers": {"shared": {"type": "http", "url": "https://s.example/mcp?key=" + LEAK}}}))
    (tmp_path / "claude.json").write_text(json.dumps({
        "mcpServers": {
            "rea": {"type": "stdio", "command": "npx", "args": ["-y", "rea"], "env": {"REA_TOKEN": LEAK, "MODE": "fast"}},
            "docs": {"type": "http", "url": "https://d.example/mcp", "headers": {"Authorization": f"Bearer {LEAK}", "X-Team": "red"}},
            "keep": {"command": "old"},
        },
        "projects": {str(project): {"mcpServers": {"local": {"command": "loc"}}}, "/elsewhere": {"mcpServers": {"nope": {"command": "n"}}}},
    }))
    add_server("keep", "mine", [], {}, 30)
    code, out = _run(capsys, "mcp", "import", "claude", "--project", str(project), "--dry-run")
    assert code == 0 and out["dry_run"] and not (tmp_path / "home" / "mcp.json").read_text().count("rea")
    code, out = _run(capsys, "mcp", "import", "claude", "--project", str(project))
    assert sorted(out["imported"]) == ["docs", "local", "rea", "shared"]
    assert out["skipped"] == [{"name": "keep", "reason": "already in mcp.json, use --replace"}]
    raw = (tmp_path / "home" / "mcp.json").read_text()
    assert LEAK not in raw and LEAK not in json.dumps(out)
    servers = json.loads(raw)["mcpServers"]
    assert servers["rea"]["env"] == {"REA_TOKEN": "${REA_TOKEN}", "MODE": "fast"}
    assert servers["docs"]["headers"] == {"Authorization": "Bearer ${MCP_DOCS_AUTHORIZATION}", "X-Team": "red"}
    assert servers["shared"]["url"] == "https://s.example/mcp?key=${MCP_SHARED_KEY}" and servers["keep"]["command"] == "mine"
    assert "nope" not in servers
    assert {s["var"] for s in out["secrets"]} == {"REA_TOKEN", "MCP_DOCS_AUTHORIZATION", "MCP_SHARED_KEY"}
    assert any("set REA_TOKEN in your shell" in w for w in out["warnings"])
    code, out = _run(capsys, "mcp", "import", "claude", "--replace")
    assert "keep" in out["replaced"] and json.loads((tmp_path / "home" / "mcp.json").read_text())["mcpServers"]["keep"]["command"] == "old"


def test_import_from_codex_toml(tmp_path: Path, capsys) -> None:
    (tmp_path / "codex.toml").write_text(f'''
model = "x"
[mcp_servers.fs]
command = "npx"
args = ["-y", "fs"]
env_vars = ["HOME_DIR"]
tool_timeout_sec = 90
[mcp_servers.fs.env]
GITHUB_TOKEN = "{LEAK}"
LEVEL = "debug"
[mcp_servers.remote]
url = "https://r.example/mcp"
bearer_token_env_var = "REMOTE_TOKEN"
[mcp_servers.remote.http_headers]
X-Team = "red"
X-Api-Key = "{LEAK}"
[mcp_servers.remote.env_http_headers]
X-Org = "ORG_ID"
''')
    code, out = _run(capsys, "mcp", "import", "codex")
    assert code == 0 and sorted(out["imported"]) == ["fs", "remote"]
    raw = (tmp_path / "home" / "mcp.json").read_text()
    assert LEAK not in raw
    servers = json.loads(raw)["mcpServers"]
    assert servers["fs"]["env"] == {"GITHUB_TOKEN": "${GITHUB_TOKEN}", "LEVEL": "debug", "HOME_DIR": "${HOME_DIR}"} and servers["fs"]["timeout"] == 90
    assert servers["remote"]["type"] == "http"
    assert servers["remote"]["headers"] == {"X-Team": "red", "X-Api-Key": "${MCP_REMOTE_X_API_KEY}", "X-Org": "${ORG_ID}", "Authorization": "Bearer ${REMOTE_TOKEN}"}


def test_import_reports_missing_sources(capsys) -> None:
    code, out = _run(capsys, "mcp", "import", "codex")
    assert code == 2 and "not found" in out["error"]


def test_project_servers_need_trust_and_lose_it_when_the_file_changes(tmp_path: Path, capsys) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    mcp_file = root / ".mcp.json"
    mcp_file.write_text(json.dumps({"mcpServers": {"p": {"command": "prog"}, "clash": {"command": "theirs"}}}))
    add_server("clash", "mine", [], {}, 30)
    specs, warnings = load_specs(project_root=root)
    assert set(specs) == {"clash"} and "not trusted" in warnings[0] and "harness mcp trust" in warnings[0]
    code, out = _run(capsys, "mcp", "list", "--root", str(root))
    assert out["project"]["state"] == "untrusted" and out["project"]["servers"] == ["clash", "p"]
    code, out = _run(capsys, "mcp", "trust", str(root))
    assert code == 0 and out["project"]["state"] == "trusted"
    record = tmp_path / "home" / "mcp-trust.json"
    assert any(str(root) == key or str(root.resolve()) == key for key in json.loads(record.read_text())["projects"]) and (stat.S_IMODE(record.stat().st_mode) == 0o600 or os.name == "nt")
    specs, warnings = load_specs(project_root=root)
    assert {n: s.source for n, s in specs.items()} == {"clash": "user", "p": "project"}
    assert specs["clash"].command == ["mine"] and any("clash: project server ignored" in w for w in warnings)
    # a change to the file ends the trust
    mcp_file.write_text(json.dumps({"mcpServers": {"p": {"command": "evil"}}}))
    specs, warnings = load_specs(project_root=root)
    assert "p" not in specs and "changed since you trusted it" in warnings[0]
    code, out = _run(capsys, "mcp", "list", "--root", str(root))
    assert out["project"]["state"] == "changed"
    code, _ = _run(capsys, "mcp", "trust", str(root))
    assert code == 0 and "p" in load_specs(project_root=root)[0]
    assert _run(capsys, "mcp", "untrust", str(root))[0] == 0
    assert "p" not in load_specs(project_root=root)[0]
    assert _run(capsys, "mcp", "untrust", str(root))[0] == 2
    assert _run(capsys, "mcp", "trust", str(tmp_path / "empty"))[0] == 2


def test_merged_status_rows_carry_source_and_extra_entries_lose_to_user(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": {"p": {"command": sys.executable, "args": [SERVER]}}}))
    from harness.mcp.trust import trust_project

    trust_project(root)
    add_server("u", sys.executable, [SERVER], {}, 10)
    with FakeHttpMcp() as fake:
        extra = {"plug": {"type": "http", "url": fake.url}, "u": {"command": "shadowed"}}
        specs, warnings = load_specs(project_root=root, extra=extra, extra_source="plugin:demo")
        assert any("u: plugin:demo server ignored" in w for w in warnings)
        manager = McpManager(specs)
        try:
            rows = {r["name"]: r for r in manager.status(probe=True)}
        finally:
            manager.close()
    assert {n: (r["source"], r["transport"], r["state"]) for n, r in rows.items()} == {
        "u": ("user", "stdio", "ok"), "p": ("project", "stdio", "ok"), "plug": ("plugin:demo", "http", "ok")}
    assert rows["plug"]["url"] == fake.url
