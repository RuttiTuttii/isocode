"""streamable http mcp client against a threaded fake server, json and sse replies."""

from __future__ import annotations

import pytest
from fake_mcp_http import FakeHttpMcp

from harness.mcp.client import McpError, result_text
from harness.mcp.http_client import HttpMcpClient, display_url
from harness.mcp.servers import McpManager, ServerSpec
from harness.tools.mcp_tools import register_mcp
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.store import OutputStore


@pytest.fixture(params=["json", "sse"])
def server(request):
    with FakeHttpMcp(mode=request.param) as fake:
        yield fake


def test_handshake_session_and_version_headers(server: FakeHttpMcp) -> None:
    c = HttpMcpClient("web", server.url, timeout_s=5)
    try:
        tools = c.list_tools()
        assert [t["name"] for t in tools] == ["echo", "fail", "big"]
        assert c.server_info["name"] == "fakehttp"
        # the server answered an older version than offered, that one is kept
        assert c.protocol_version == "2025-03-26" and c.session_id == "sess-1"
        assert result_text(c.call_tool("echo", {"text": "hi"})) == (True, "hi")
        assert result_text(c.call_tool("fail", {})) == (False, "it broke")
    finally:
        c.close()
    # answers to the server's own ping (no method) are posts too, they are checked apart
    answers = [r for r in server.requests if r["method"] is None]
    assert bool(answers) == (server.mode == "sse") and all(r["session"] == "sess-1" for r in answers)
    init, initialized, *rest = [r for r in server.requests if r["method"] is not None]
    assert init["method"] == "initialize" and init["session"] == "" and init["version"] == ""
    assert "text/event-stream" in init["accept"] and "application/json" in init["accept"]
    # the notification gets 202 and every later message carries session and version
    assert initialized["method"] == "notifications/initialized" and initialized["session"] == "sess-1"
    assert all(r["session"] == "sess-1" and r["version"] == "2025-03-26" for r in [initialized, *rest])
    assert server.deleted == ["sess-1"]


def test_paged_tool_list_is_joined() -> None:
    with FakeHttpMcp(page=True) as fake:
        c = HttpMcpClient("web", fake.url, timeout_s=5)
        try:
            assert len(c.list_tools()) == 3
        finally:
            c.close()


def test_expired_session_reinitializes_once(server: FakeHttpMcp) -> None:
    c = HttpMcpClient("web", server.url, timeout_s=5)
    try:
        c.list_tools()
        server.expire_sessions()
        assert result_text(c.call_tool("echo", {"text": "again"})) == (True, "again")
        assert server.inits == 2 and c.session_id == "sess-2"
        # a second expiry in a row is an error, not a loop
        server.expire_sessions()
        original = c._handshake

        def handshake() -> None:
            original()
            server.expire_sessions()

        c._handshake = handshake  # type: ignore[method-assign]
        with pytest.raises(McpError, match="http 404"):
            c.call_tool("echo", {"text": "x"})
    finally:
        c.close()


def test_http_errors_name_server_and_status_but_not_headers() -> None:
    secret = "tok-very-secret-123"
    with FakeHttpMcp(token="right") as fake:
        c = HttpMcpClient("web", fake.url, {"Authorization": f"Bearer {secret}"}, timeout_s=5)
        with pytest.raises(McpError) as err:
            c.start()
        assert "mcp server web" in str(err.value) and "http 401" in str(err.value) and secret not in str(err.value)
        ok = HttpMcpClient("web", fake.url, {"Authorization": "Bearer right"}, timeout_s=5)
        try:
            assert ok.list_tools()
            assert fake.requests[-1]["auth"] == "Bearer right"
        finally:
            ok.close()


def test_server_failure_and_dead_port_are_transport_errors() -> None:
    with FakeHttpMcp() as fake:
        fake.status_override = 500
        with pytest.raises(McpError, match="http 500"):
            HttpMcpClient("web", fake.url, timeout_s=5).start()
    with pytest.raises(McpError, match="cannot connect to http://127.0.0.1:9/mcp"):
        HttpMcpClient("web", "http://127.0.0.1:9/mcp?key=abc", timeout_s=2).start()


def test_display_url_drops_the_query() -> None:
    assert display_url("https://h.example:8443/mcp?token=abc") == "https://h.example:8443/mcp?..."


def test_manager_and_model_tools_work_over_http(server: FakeHttpMcp) -> None:
    manager = McpManager({"web": ServerSpec("web", transport="http", url=server.url, timeout_s=5, source="plugin:demo")})
    try:
        reg = Registry(ToolContext(root=__import__("pathlib").Path("."), store=OutputStore()))
        register_mcp(reg, manager)
        found = reg.call(ToolCall("tool_search", {"query": "repeat"})).result
        assert found.splitlines()[0] == "web.echo(text*:string): repeat the text back"
        res = reg.call(ToolCall("mcp_call", {"server": "web", "tool": "echo", "args": {"text": "pong"}}))
        assert res.ok and res.result.endswith("pong")
        big = reg.call(ToolCall("mcp_call", {"server": "web", "tool": "big"}))
        assert big.ok and "out#1" in big.result
        row = manager.status()[0]
        assert row["state"] == "ok" and row["tools"] == 3 and row["source"] == "plugin:demo"
        assert row["transport"] == "http" and row["url"] == server.url
    finally:
        manager.close()
