"""stdio mcp client tests against a real child process, a tiny fake server speaking json-rpc."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from harness.mcp.client import McpError, McpProvider, StdioMcpClient, result_text
from harness.mcp.hub import Hub

SERVER = str(Path(__file__).with_name("fake_mcp_server.py"))


def _client(*flags: str, timeout_s: float = 10.0) -> StdioMcpClient:
    return StdioMcpClient("fake", [sys.executable, SERVER, *flags], timeout_s=timeout_s)


@pytest.fixture()
def client():
    c = _client()
    yield c
    c.close()


def test_handshake_lists_tools_and_calls_one(client: StdioMcpClient) -> None:
    tools = client.list_tools()
    assert [t["name"] for t in tools][:2] == ["echo", "fail"] and client.server_info["name"] == "fake"
    assert result_text(client.call_tool("echo", {"text": "hi"})) == (True, "hi")


def test_paged_tool_lists_are_joined() -> None:
    c = _client("page")
    try:
        assert len(c.list_tools()) == 6
    finally:
        c.close()


def test_banner_lines_on_stdout_are_ignored() -> None:
    c = _client("banner")
    try:
        assert c.list_tools()
    finally:
        c.close()


def test_tool_error_is_a_result_not_an_exception(client: StdioMcpClient) -> None:
    assert result_text(client.call_tool("fail", {})) == (False, "it broke")
    with pytest.raises(McpError, match="unknown tool nope"):
        client.call_tool("nope", {})


def test_image_blocks_are_named_not_inlined(client: StdioMcpClient) -> None:
    ok, text = result_text(client.call_tool("image", {}))
    assert ok and text == "chart\n[image omitted, 40 base64 chars]"


def test_server_crash_on_start_reports_exit_code_and_stderr() -> None:
    c = _client("crash_on_init")
    with pytest.raises(McpError) as info:
        c.start()
    assert "exit 3" in str(info.value) and "cannot load plugin x" in str(info.value)


def test_server_dying_mid_call_reports_stderr_and_next_call_restarts(client: StdioMcpClient) -> None:
    client.list_tools()
    with pytest.raises(McpError) as info:
        client.call_tool("die", {})
    assert "exit 7" in str(info.value) and "lost the database" in str(info.value)
    assert result_text(client.call_tool("echo", {"text": "back"})) == (True, "back")


def test_request_timeout_is_an_error_and_close_kills_the_hung_server() -> None:
    c = _client(timeout_s=0.5)
    try:
        c.list_tools()
        with pytest.raises(McpError, match="timed out"):
            c.call_tool("sleep", {})
    finally:
        c.close()
    assert c._proc is None


def test_missing_command_and_empty_command_are_clear_errors() -> None:
    with pytest.raises(McpError, match="cannot start"):
        StdioMcpClient("x", ["definitely-not-a-real-binary-xyz"]).start()
    with pytest.raises(ValueError):
        StdioMcpClient("x", [])


def test_host_secrets_do_not_reach_the_server(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-not-leak")
    c = StdioMcpClient("fake", [sys.executable, "-c", "import os,sys,json;print(json.dumps({'jsonrpc':'2.0','id':1,'result':"
                       "{'serverInfo':{'name':os.environ.get('OPENAI_API_KEY','absent')+os.environ.get('MY_VAR','')}}}),flush=True);sys.stdin.read()"],
                       env={"MY_VAR": "!"})
    try:
        c.start()
        assert c.server_info["name"] == "absent!"
    finally:
        c.close()


def test_provider_works_inside_the_hub_with_breaker_and_ping() -> None:
    c = _client()
    hub = Hub()
    provider = McpProvider(c)
    hub.register(provider, max_failures=2)
    try:
        assert provider.ping() is True
        assert hub.call("fake", "echo", {"text": "x"}).result == "x"
        failed = hub.call("fake", "fail", {})
        assert not failed.ok and failed.error == "it broke"
        assert not hub.call("fake", "unknown", {}).ok
    finally:
        c.close()
    dead = McpProvider(StdioMcpClient("dead", ["definitely-not-a-real-binary-xyz"]))
    assert dead.ping() is False
