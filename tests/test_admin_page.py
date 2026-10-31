"""the admin page route of the gateway: three static files, strict headers, nothing else under /admin."""

from __future__ import annotations

import http.client
from pathlib import Path

import httpx
import pytest

# the gateway fixtures live in test_accounts, that file is not changed
from test_accounts import make_service, upstream  # noqa: F401
import isocode_cloud as cloud


@pytest.fixture()
def page(tmp_path: Path, monkeypatch, make_service):  # noqa: F811
    web = tmp_path / "web-admin"
    web.mkdir()
    (web / "index.html").write_text('<!doctype html><link rel="stylesheet" href="admin.css"><script src="admin.js"></script>')
    (web / "admin.css").write_text("body{margin:0}")
    (web / "admin.js").write_text("console.log('x')")
    (web / "secret.txt").write_text("not a page file")
    monkeypatch.setenv("ISOCODE_WEB_ADMIN", str(web))
    return make_service()


def test_the_page_is_served_with_a_policy_that_forbids_inline_code(page) -> None:
    resp = httpx.get(f"{page.url}/admin/")
    assert resp.status_code == 200 and resp.headers["content-type"] == "text/html; charset=utf-8" and "admin.js" in resp.text
    assert resp.headers["content-security-policy"] == cloud.ADMIN_PAGE_CSP
    for needle in ("default-src 'none'", "script-src 'self'", "style-src 'self'", "frame-ancestors 'none'", "base-uri 'none'", "form-action 'none'"):
        assert needle in resp.headers["content-security-policy"]
    assert "unsafe-inline" not in resp.headers["content-security-policy"] and "unsafe-eval" not in resp.headers["content-security-policy"]
    assert resp.headers["x-frame-options"] == "DENY" and resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["referrer-policy"] == "no-referrer" and resp.headers["cache-control"] == "no-store"
    assert resp.headers["cross-origin-opener-policy"] == "same-origin"


def test_index_name_and_query_string_reach_the_same_page(page) -> None:
    assert httpx.get(f"{page.url}/admin/index.html").text == httpx.get(f"{page.url}/admin/?mock=1").text


def test_assets_have_their_own_types(page) -> None:
    css, js = httpx.get(f"{page.url}/admin/admin.css"), httpx.get(f"{page.url}/admin/admin.js")
    assert css.headers["content-type"] == "text/css; charset=utf-8" and css.text == "body{margin:0}"
    assert js.headers["content-type"] == "application/javascript; charset=utf-8"
    assert css.headers["content-security-policy"] and js.headers["x-content-type-options"] == "nosniff"


def test_without_the_slash_the_redirect_is_relative_so_a_prefix_proxy_keeps_working(page) -> None:
    resp = httpx.get(f"{page.url}/admin")
    assert resp.status_code == 308 and resp.headers["location"] == "admin/"


@pytest.mark.parametrize("path", ["/admin/secret.txt", "/admin/other.js", "/admin/%2e%2e/isocode_cloud.py", "/admin/index.html/extra", "/admin/.env"])
def test_nothing_else_under_admin_is_served(page, path: str) -> None:
    host, port = page.url.removeprefix("http://").split(":")
    conn = http.client.HTTPConnection(host, int(port))
    conn.request("GET", path)
    resp = conn.getresponse()
    body = resp.read().decode()
    assert resp.status == 404 and "not a page file" not in body
    conn.close()


def test_a_server_without_the_page_says_so_instead_of_crashing(tmp_path: Path, monkeypatch, make_service) -> None:  # noqa: F811
    monkeypatch.setenv("ISOCODE_WEB_ADMIN", str(tmp_path / "nowhere"))
    svc = make_service()
    resp = httpx.get(f"{svc.url}/admin/")
    assert resp.status_code == 404 and "not installed" in resp.json()["error"]["message"]


def test_head_returns_the_headers_without_a_body(page) -> None:
    resp = httpx.head(f"{page.url}/admin/")
    assert resp.status_code == 200 and resp.content == b"" and int(resp.headers["content-length"]) > 0
    assert "content-security-policy" in resp.headers


def test_the_rest_of_the_gateway_is_untouched(page) -> None:
    assert httpx.get(f"{page.url}/healthz").status_code == 200
    assert httpx.get(f"{page.url}/v1/auth/me").status_code == 401
    assert httpx.get(f"{page.url}/administrator").status_code == 404
