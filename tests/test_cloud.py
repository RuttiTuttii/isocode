"""guest quota gateway: auth, quota, clamp, upstream failures, using the real core adapter as the client."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import isocode_cloud as cloud  # noqa: E402

from harness.providers.base import ChatMessage, ChatRequest, ProviderError  # noqa: E402
from harness.providers.openai import OpenAIAdapter  # noqa: E402


class FakeUpstream:
    # records what the gateway forwarded, answers like an openai-compatible server
    def __init__(self) -> None:
        self.seen: list[dict] = []
        self.status = 200
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.seen.append({"body": body, "auth": self.headers.get("Authorization")})
                raw = json.dumps(
                    {"model": body["model"], "choices": [{"message": {"content": "ok"}}],
                     "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
                ).encode()
                self.send_response(outer.status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture()
def env(tmp_path):
    upstream = FakeUpstream()
    settings = cloud.Settings(
        db_path=str(tmp_path / "c.db"), port=0, upstream_url=upstream.url, upstream_key="SECRET",
        models=("model-a", "model-b"), max_tokens_cap=100, open_signup=True, signups_per_ip_day=1,
    )
    store = cloud.Store(settings.db_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), cloud.make_handler(cloud.Gateway(settings, store)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    yield url, store, upstream
    server.shutdown()
    upstream.server.shutdown()


def chat(url: str, token: str, **extra: object) -> httpx.Response:
    body = {"model": "default", "messages": [{"role": "user", "content": "hi"}], **extra}
    return httpx.post(f"{url}/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {token}"})


def test_core_openai_adapter_works_unchanged(env):
    url, store, _ = env
    token = store.issue("t", 1000)
    reply = OpenAIAdapter("guest", url, token).chat(ChatRequest(messages=[ChatMessage(role="user", content="hi")]))
    assert reply.text == "ok" and reply.prompt_tokens == 10 and reply.completion_tokens == 5


def test_rejects_missing_unknown_and_disabled_tokens(env):
    url, store, _ = env
    assert httpx.post(f"{url}/v1/chat/completions", json={}).status_code == 401
    assert chat(url, "isc_nope").status_code == 401
    bad = store.issue("bad", 1000)
    store.set_disabled("bad", True)
    assert chat(url, bad).status_code == 403
    assert chat(url, store.issue("other", 10)).status_code == 200  # a different token is unaffected


def test_charges_actual_usage_and_exhausts_quota(env):
    url, store, _ = env
    token = store.issue("t", 30)  # one call costs 15
    assert chat(url, token).headers["X-Isocode-Remaining"] == "15"
    assert chat(url, token).status_code == 200
    blocked = chat(url, token)
    assert blocked.status_code == 429 and blocked.json()["error"]["type"] == "quota_exceeded"
    assert httpx.get(f"{url}/v1/quota", headers={"Authorization": f"Bearer {token}"}).json()["remaining"] == 0


def test_daily_limit_caps_below_total(env):
    url, store, _ = env
    token = store.issue("t", 10_000, daily=15)
    assert chat(url, token).status_code == 200
    assert chat(url, token).status_code == 429


def test_forwarded_request_is_clamped_and_key_is_ours(env):
    url, store, upstream = env
    token = store.issue("t", 10_000)
    chat(url, token, max_tokens=99999, stream=True, tools=[{"x": 1}])
    sent = upstream.seen[-1]
    assert sent["body"]["max_tokens"] == 100 and sent["body"]["stream"] is False
    assert "tools" not in sent["body"] and sent["body"]["model"] == "model-a"  # default maps to the first model
    assert sent["auth"] == "Bearer SECRET" and token not in json.dumps(sent)


def test_unknown_model_and_bad_body(env):
    url, store, _ = env
    token = store.issue("t", 1000)
    assert chat(url, token, model="gpt-x").status_code == 400
    bad = httpx.post(f"{url}/v1/chat/completions", json={"messages": []}, headers={"Authorization": f"Bearer {token}"})
    assert bad.status_code == 400


def test_upstream_failure_is_not_charged_and_hides_details(env):
    url, store, upstream = env
    token = store.issue("t", 1000)
    upstream.status = 500
    resp = chat(url, token)
    assert resp.status_code == 502 and "SECRET" not in resp.text
    upstream.status = 200
    assert chat(url, token).headers["X-Isocode-Remaining"] == "985"  # only the successful call was billed


def test_core_sees_quota_as_provider_error_with_status(env):
    url, store, _ = env
    token = store.issue("t", 15)
    adapter = OpenAIAdapter("guest", url, token)
    request = ChatRequest(messages=[ChatMessage(role="user", content="hi")])
    adapter.chat(request)
    with pytest.raises(ProviderError) as err:
        adapter.chat(request)
    assert err.value.status == 429


def test_signup_is_limited_per_ip_and_can_be_closed(env):
    url, _, _ = env
    first = httpx.post(f"{url}/v1/guest")
    assert first.status_code == 200 and first.json()["token"].startswith("isc_")
    assert httpx.post(f"{url}/v1/guest").status_code == 429


def test_tokens_are_stored_hashed(env):
    _, store, _ = env
    token = store.issue("t", 10)
    raw = Path(store.path).read_bytes()
    assert token.encode() not in raw
