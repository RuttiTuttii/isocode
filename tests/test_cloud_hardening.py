"""gateway hardening found by the qa pass of 2026-12-10: forwarded addresses, unread bodies, overflowing numbers."""

from __future__ import annotations

import http.client
import json
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import isocode_cloud as cloud  # noqa: E402

from test_cloud import FakeUpstream  # noqa: E402


@pytest.fixture()
def gw(tmp_path):
    upstream = FakeUpstream()
    settings = cloud.Settings(
        db_path=str(tmp_path / "c.db"), port=0, upstream_url=upstream.url, upstream_key="SECRET",
        models=("model-a",), max_tokens_cap=100, open_signup=True, signups_per_ip_day=2, trust_proxy=True,
    )
    store = cloud.Store(settings.db_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), cloud.make_handler(cloud.Gateway(settings, store)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", server.server_port, store
    server.shutdown()
    upstream.server.shutdown()


def test_a_client_cannot_rotate_past_the_per_ip_limit_with_its_own_forwarded_header(gw):
    url, _, _ = gw
    codes = []
    for i in range(4):
        # the proxy appends the real address last; the client controls only what comes before it
        headers = {"X-Forwarded-For": f"10.0.0.{i}, 203.0.113.7"}
        resp = httpx.post(f"{url}/v1/guest", json={"device_id": f"device-{i:012d}"}, headers=headers)
        codes.append(resp.status_code)
    assert codes[:2] == [200, 200] and 429 in codes[2:]


def test_an_answer_before_the_body_is_read_closes_the_connection(gw):
    _, port, _ = gw
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    body = json.dumps({"model": "default", "messages": [{"role": "user", "content": "hi"}]})
    conn.request("POST", "/v1/chat/completions", body=body, headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    assert resp.status == 401 and resp.getheader("Connection") == "close"
    resp.read()
    conn.close()
    # a fresh connection is served normally
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", "/healthz")
    assert conn.getresponse().status == 200


def test_a_read_body_keeps_the_connection_alive(gw):
    url, port, store = gw
    token = store.issue("t", 10_000)
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    body = json.dumps({"model": "default", "messages": [{"role": "user", "content": "hi"}]})
    conn.request("POST", "/v1/chat/completions", body=body, headers={"Authorization": f"Bearer {token}"})
    resp = conn.getresponse()
    assert resp.status == 200 and resp.getheader("Connection") != "close"
    resp.read()
    conn.request("GET", "/healthz")
    assert conn.getresponse().status == 200


def test_an_overflowing_max_tokens_is_clamped_not_a_dropped_connection(gw):
    url, _, store = gw
    token = store.issue("t", 10_000)
    raw = '{"model": "default", "messages": [{"role": "user", "content": "hi"}], "max_tokens": 1e400}'
    resp = httpx.post(f"{url}/v1/chat/completions", content=raw,
                      headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    assert resp.status_code == 200


def test_an_unexpected_failure_answers_json_500(gw, monkeypatch):
    url, _, _ = gw

    def boom(*_args, **_kwargs):
        raise RuntimeError("bug")

    # any route that hits a bug in the store answers json instead of dropping the connection
    monkeypatch.setattr(cloud.Store, "signup_slot", boom)
    resp = httpx.post(f"{url}/v1/guest", json={"device_id": "device-000000000099"})
    assert resp.status_code == 500 and resp.json()["error"]["type"] == "internal_error"
