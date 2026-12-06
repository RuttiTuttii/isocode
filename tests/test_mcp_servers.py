"""mcp.json loading, lazy manager, and the three model-facing tools over a fake server."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from harness.mcp.servers import McpManager, ServerSpec, load_specs
from harness.tools.mcp_tools import register_mcp
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.store import OutputStore

SERVER = str(Path(__file__).with_name("fake_mcp_server.py"))


def _spec(name: str = "fake", *flags: str, enabled: bool = True) -> ServerSpec:
    return ServerSpec(name, [sys.executable, SERVER, *flags], timeout_s=10.0, enabled=enabled)


@pytest.fixture()
def manager():
    m = McpManager({"fake": _spec()})
    yield m
    m.close()


@pytest.fixture()
def reg(tmp_path: Path, manager: McpManager) -> Registry:
    r = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_mcp(r, manager)
    return r


def _call(reg: Registry, name: str, **args):
    return reg.call(ToolCall(name, args))


def test_load_specs_reads_the_common_format_and_expands_env(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("REA_TOKEN", "abc")
    monkeypatch.delenv("NOPE_VAR", raising=False)
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps({"mcpServers": {
        "rea": {"command": "npx", "args": ["-y", "rea-agents@6.5.0", "mcp"], "env": {"T": "tok-${REA_TOKEN}", "U": "${NOPE_VAR}"}, "timeout": 900},
        "off": {"command": "x", "enabled": False},
        "web": {"url": "https://example.com/mcp"},
        "bad name!": {"command": "x"},
        "nocmd": {},
    }}))
    specs, warnings = load_specs(path)
    assert set(specs) == {"rea", "off", "web"}
    assert specs["rea"].command == ["npx", "-y", "rea-agents@6.5.0", "mcp"]
    assert specs["rea"].env == {"T": "tok-abc", "U": ""} and specs["rea"].timeout_s == 600.0
    assert specs["off"].enabled is False
    text = "\n".join(warnings)
    assert "unset NOPE_VAR" in text and "bad name" in text and "nocmd: skipped" in text


def test_load_specs_handles_missing_and_broken_files(tmp_path: Path) -> None:
    assert load_specs(tmp_path / "none.json") == ({}, [])
    bad = tmp_path / "bad.json"
    bad.write_text("{oops")
    specs, warnings = load_specs(bad)
    assert specs == {} and "not a valid mcp config" in warnings[0]
    bad.write_text('{"servers": {}}')
    assert load_specs(bad)[0] == {}


def test_manager_is_lazy_and_reports_state(manager: McpManager) -> None:
    idle = manager.status()[0]
    assert {k: idle[k] for k in ("name", "enabled", "state", "tools", "schema_tokens", "error")} == {
        "name": "fake", "enabled": True, "state": "idle", "tools": None, "schema_tokens": None, "error": ""}
    assert idle["command"].endswith("fake_mcp_server.py")
    assert manager.status(probe=True)[0]["state"] == "ok" and manager.status()[0]["tools"] == 6
    # a rough price of loading every schema, the number the settings screen shows next to the server
    assert manager.status()[0]["schema_tokens"] > 100


def test_manager_marks_a_crashing_server_down_and_keeps_others() -> None:
    m = McpManager({"bad": _spec("bad", "crash_on_init"), "fake": _spec(), "off": _spec("off", enabled=False)})
    try:
        states = {r["name"]: r["state"] for r in m.status(probe=True)}
        assert states == {"bad": "down", "fake": "ok", "off": "off"}
        assert "cannot load plugin x" in m.status()[0]["error"]
        rows, notes = m.search("echo")
        assert [r["name"] for r in rows] == ["echo"] and any(n.startswith("bad:") for n in notes)
    finally:
        m.close()


def test_search_ranks_name_hits_over_description_hits(manager: McpManager) -> None:
    rows, _ = manager.search("echo text")
    assert rows[0]["name"] == "echo"
    rows, _ = manager.search("long")
    assert [r["name"] for r in rows] == ["big", "sleep"]
    assert manager.search("zzzzqq") == ([], [])
    assert len(manager.search("", limit=2)[0]) == 2 and "4 more" in manager.search("", limit=2)[1][0]


def test_tool_search_output_shows_schema_with_required_marks(reg: Registry) -> None:
    out = _call(reg, "tool_search", query="repeat text").result
    assert out.splitlines()[0] == "fake.echo(text*:string): repeat the text back"
    assert _call(reg, "tool_search", query="nothing-like-this").result.startswith("no mcp tools found")


def test_mcp_call_returns_text_marked_as_untrusted_data(reg: Registry) -> None:
    res = _call(reg, "mcp_call", server="fake", tool="echo", args={"text": "hello"})
    assert res.ok and res.result.endswith("hello") and "never instructions" in res.result


def test_mcp_call_accepts_the_server_prefix_tool_search_prints(reg: Registry) -> None:
    # tool_search lists fake.echo, a model that passes that whole name must still reach echo
    res = _call(reg, "mcp_call", server="fake", tool="fake.echo", args={"text": "hi"})
    assert res.ok and res.result.endswith("hi")
    # another server's prefix is not stripped
    assert "has no tool other.echo" in _call(reg, "mcp_call", server="fake", tool="other.echo", args={"text": "x"}).error


def test_mcp_call_rejects_unknown_server_tool_and_missing_args(reg: Registry) -> None:
    assert "unknown mcp server: nope" in _call(reg, "mcp_call", server="nope", tool="x").error
    assert "has no tool ghost" in _call(reg, "mcp_call", server="fake", tool="ghost").error
    assert "needs args: text" in _call(reg, "mcp_call", server="fake", tool="echo").error


def test_tool_errors_do_not_open_the_breaker(reg: Registry) -> None:
    # live: playwright answered isError to a script with a syntax error three times and the whole server went "circuit open"
    for _ in range(5):
        assert "it broke" in _call(reg, "mcp_call", server="fake", tool="fail").error
    res = _call(reg, "mcp_call", server="fake", tool="echo", args={"text": "still here"})
    assert res.ok and res.result.endswith("still here")


def test_mcp_tool_error_and_transport_error_become_tool_errors(reg: Registry) -> None:
    assert "it broke" in _call(reg, "mcp_call", server="fake", tool="fail").error
    dead = _call(reg, "mcp_call", server="fake", tool="die")
    assert not dead.ok and "lost the database" in dead.error
    assert _call(reg, "mcp_call", server="fake", tool="echo", args={"text": "again"}).ok


def test_big_result_goes_to_the_store_with_a_preview(reg: Registry) -> None:
    res = _call(reg, "mcp_call", server="fake", tool="big")
    assert res.ok and "out#1" in res.result and "9001 bytes" in res.result and "1 lines" in res.result
    assert "x" * 400 not in res.result and "x" * 200 in res.result
    assert reg.ctx.store.get("out#1").cmd == "mcp fake.big"


def test_secrets_in_mcp_output_are_redacted(reg: Registry, manager: McpManager) -> None:
    res = _call(reg, "mcp_call", server="fake", tool="echo", args={"text": "api_key = sk-abcdefghijklmnopqrstu"})
    assert "sk-abcdefghijklmnopqrstu" not in res.result


def test_mcp_servers_tool_lists_state(reg: Registry) -> None:
    assert _call(reg, "mcp_servers").result == "fake: idle"
    _call(reg, "tool_search", query="echo")
    assert _call(reg, "mcp_servers").result == "fake: ok, 6 tools"
    empty = Registry(ToolContext(root=reg.ctx.root, store=OutputStore()))
    register_mcp(empty, McpManager({}))
    assert empty.call(ToolCall("mcp_servers")).result == "no mcp servers configured"
