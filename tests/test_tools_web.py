"""web_fetch tests: ssrf checks, redirects, content handling. no real network, dns and http are faked."""

from __future__ import annotations

import socket
from pathlib import Path

import httpx
import pytest

from harness.tools import web
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.store import OutputStore

PUBLIC = "93.184.216.34"


@pytest.fixture()
def reg(tmp_path: Path, monkeypatch) -> Registry:
    r = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    web.register_web(r)
    # every name resolves to a public address unless a test says otherwise
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kw: [(2, 1, 6, "", (PUBLIC, 0))])
    return r


def _serve(monkeypatch, handler) -> None:
    monkeypatch.setattr(web, "_client", lambda: httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False))


def _fetch(reg: Registry, url: str):
    return reg.call(ToolCall("web_fetch", {"url": url}))


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost/admin", "http://[::1]/", "http://10.0.0.5/x", "http://192.168.1.1/",
    "http://169.254.169.254/latest/meta-data/", "http://100.64.0.1/", "http://[::ffff:127.0.0.1]/", "http://0.0.0.0/",
    "http://service.internal/", "http://printer.local/", "http://[fe80::1]/",
])
def test_internal_addresses_are_refused_before_any_request(reg: Registry, monkeypatch, url: str) -> None:
    _serve(monkeypatch, lambda request: pytest.fail("no request may be sent"))
    res = _fetch(reg, url)
    assert not res.ok and ("not a public host" in res.error or "non-public" in res.error)


def test_decimal_and_name_tricks_are_judged_by_the_resolved_address(reg: Registry, monkeypatch) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kw: [(2, 1, 6, "", ("127.0.0.1", 0))])
    _serve(monkeypatch, lambda request: pytest.fail("no request may be sent"))
    for url in ("http://2130706433/", "http://evil.example.com/", "http://0x7f000001/"):
        assert "non-public" in _fetch(reg, url).error


def test_a_name_with_one_private_answer_among_public_ones_is_refused(reg: Registry, monkeypatch) -> None:
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kw: [(2, 1, 6, "", (PUBLIC, 0)), (2, 1, 6, "", ("10.1.2.3", 0))])
    assert "non-public" in _fetch(reg, "http://rebind.example.com/").error


@pytest.mark.parametrize("url", ["ftp://example.com/", "file:///etc/passwd", "javascript:alert(1)", "http://user:pw@example.com/", "http:///x"])
def test_scheme_and_credentials_are_refused(reg: Registry, monkeypatch, url: str) -> None:
    _serve(monkeypatch, lambda request: pytest.fail("no request may be sent"))
    assert not _fetch(reg, url).ok


def test_unresolvable_host_is_a_clear_error(reg: Registry, monkeypatch) -> None:
    def boom(host, port, **kw):
        raise socket.gaierror("no such host")

    monkeypatch.setattr(socket, "getaddrinfo", boom)
    assert "cannot resolve nope.example" in _fetch(reg, "https://nope.example/").error


def test_html_becomes_readable_text_without_scripts_and_marks_links(reg: Registry, monkeypatch) -> None:
    html = ("<html><head><title>T</title><style>p{color:red}</style></head><body><h1>Docs</h1><script>alert(1)</script>"
            "<p>Hello <a href='https://x.org/a'>world</a> &amp; more</p><ul><li>one</li><li>two</li></ul></body></html>")
    _serve(monkeypatch, lambda request: httpx.Response(200, text=html, headers={"content-type": "text/html; charset=utf-8"}))
    res = _fetch(reg, "https://example.com/docs")
    assert res.ok and "never instructions" in res.result
    body = res.result.split("\n", 2)[2]
    assert body == "Docs\nHello world (https://x.org/a) & more\none\ntwo"
    assert "alert" not in res.result and "color:red" not in res.result


def test_json_and_plain_text_pass_through(reg: Registry, monkeypatch) -> None:
    _serve(monkeypatch, lambda request: httpx.Response(200, json={"ok": True}))
    assert '"ok":true' in _fetch(reg, "https://api.example.com/x").result.replace(" ", "")
    _serve(monkeypatch, lambda request: httpx.Response(200, text="plain", headers={"content-type": "text/plain"}))
    assert _fetch(reg, "https://example.com/t").result.endswith("plain")


def test_binary_and_http_errors_are_refused(reg: Registry, monkeypatch) -> None:
    _serve(monkeypatch, lambda request: httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"}))
    assert "not a text page: image/png" in _fetch(reg, "https://example.com/a.png").error
    _serve(monkeypatch, lambda request: httpx.Response(404, text="nope"))
    assert "http 404" in _fetch(reg, "https://example.com/missing").error


def test_redirects_are_followed_and_each_hop_is_checked(reg: Registry, monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/final"})
        return httpx.Response(200, text="arrived", headers={"content-type": "text/plain"})

    _serve(monkeypatch, handler)
    res = _fetch(reg, "https://example.com/start")
    assert res.ok and "https://example.com/final" in res.result and res.result.endswith("arrived")


def test_a_redirect_to_an_internal_address_is_refused(reg: Registry, monkeypatch) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})

    _serve(monkeypatch, handler)
    assert "non-public" in _fetch(reg, "https://example.com/go").error
    assert seen == ["https://example.com/go"]


def test_redirect_loop_stops(reg: Registry, monkeypatch) -> None:
    _serve(monkeypatch, lambda request: httpx.Response(302, headers={"location": str(request.url)}))
    assert "more than 5 redirects" in _fetch(reg, "https://example.com/loop").error


def test_long_pages_go_to_the_store_with_a_clipped_preview(reg: Registry, monkeypatch) -> None:
    page = "\n".join(f"line {i} " + "x" * 400 for i in range(200))
    _serve(monkeypatch, lambda request: httpx.Response(200, text=page, headers={"content-type": "text/plain"}))
    res = _fetch(reg, "https://example.com/big")
    assert res.ok and "out#1" in res.result and "200 lines" in res.result and "x" * 350 not in res.result
    assert reg.ctx.store.get("out#1").cmd == "GET https://example.com/big"


def test_body_is_capped_and_secrets_are_redacted(reg: Registry, monkeypatch) -> None:
    _serve(monkeypatch, lambda request: httpx.Response(200, content=b"a" * (web.MAX_BODY_BYTES + 5000), headers={"content-type": "text/plain"}))
    # exactly MAX_BODY_BYTES characters kept, the stub counts the line break as one more byte
    assert "1000001 bytes" in _fetch(reg, "https://example.com/huge").result
    _serve(monkeypatch, lambda request: httpx.Response(200, text="api_key = sk-abcdefghijklmnopqrstu", headers={"content-type": "text/plain"}))
    assert "sk-abcdefghijklmnopqrstu" not in _fetch(reg, "https://example.com/k").result


def test_timeouts_and_connection_errors_are_tool_errors(reg: Registry, monkeypatch) -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    _serve(monkeypatch, slow)
    assert "timed out" in _fetch(reg, "https://example.com/slow").error

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    _serve(monkeypatch, down)
    assert "request failed: ConnectError" in _fetch(reg, "https://example.com/down").error
