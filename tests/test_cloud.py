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
        self.message: dict = {"content": "ok"}   # what the fake model says; tests swap it for a tool call
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.seen.append({"body": body, "auth": self.headers.get("Authorization")})
                raw = json.dumps(
                    {"model": body["model"], "choices": [{"message": outer.message}],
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
        models=("model-a", "model-b"), max_tokens_cap=100, open_signup=True, signups_per_ip_day=2,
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
    chat(url, token, max_tokens=99999, stream=True, temperature=0.9, user="someone")
    sent = upstream.seen[-1]
    assert sent["body"]["max_tokens"] == 100 and sent["body"]["stream"] is False
    # only known fields go up: no tools unless asked, no client-side extras like user; default maps to the first model
    assert "tools" not in sent["body"] and "user" not in sent["body"] and sent["body"]["model"] == "model-a"
    assert sent["auth"] == "Bearer SECRET" and token not in json.dumps(sent)


def test_unknown_model_falls_back_and_bad_body_is_refused(env, capfd):
    url, store, upstream = env
    token = store.issue("t", 1000)
    # a model removed from ISOCODE_MODELS: the client's saved name goes up as the default model
    assert chat(url, token, model="gpt-x").status_code == 200
    assert upstream.seen[-1]["body"]["model"] == "model-a"
    assert chat(url, token, model="model-b").status_code == 200 and upstream.seen[-1]["body"]["model"] == "model-b"
    bad = httpx.post(f"{url}/v1/chat/completions", json={"messages": []}, headers={"Authorization": f"Bearer {token}"})
    assert bad.status_code == 400
    # the refusal reaches the journal with its code, without the token
    err = capfd.readouterr().err
    assert '"event": "rejected"' in err and '"code": "bad_request"' in err and token not in err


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


def guest(url: str, device: str) -> httpx.Response:
    return httpx.post(f"{url}/v1/guest", json={"device_id": device})


def test_guest_registration_is_idempotent_per_device(env):
    url, store, _ = env
    first = guest(url, "device-aaaaaaaaaaaa")
    again = guest(url, "device-aaaaaaaaaaaa")
    other = guest(url, "device-bbbbbbbbbbbb")
    assert first.status_code == 200 and first.json()["token"].startswith("isc_")
    assert again.json()["token"] == first.json()["token"] != other.json()["token"]
    assert first.json()["state"] == "ok" and first.json()["remaining"] > 0
    assert chat(url, first.json()["token"]).status_code == 200  # the issued token really works


def test_guest_signups_are_limited_per_ip_but_known_devices_still_get_in(env):
    url, _, _ = env  # fixture allows 2 new devices per ip per day
    assert guest(url, "device-aaaaaaaaaaaa").status_code == 200
    assert guest(url, "device-bbbbbbbbbbbb").status_code == 200
    blocked = guest(url, "device-cccccccccccc")
    assert blocked.status_code == 429 and blocked.json()["error"]["type"] == "signup_limit"
    assert guest(url, "device-aaaaaaaaaaaa").status_code == 200  # same device is not a new signup


def test_guest_rejects_bad_device_id_and_closed_signup(env):
    url, _, _ = env
    assert guest(url, "short").status_code == 400
    assert httpx.post(f"{url}/v1/guest").status_code == 400


def test_ip_pool_stops_all_guests_of_one_address_but_not_manual_tokens(env, tmp_path):
    url, store, upstream = env
    # rebuild the server with a tiny per-ip pool: the fixture server keeps its own settings, so use a second one
    settings = cloud.Settings(db_path=str(tmp_path / "pool.db"), upstream_url=upstream.url, models=("m",),
                              open_signup=True, guest_ip_daily=20, signups_per_ip_day=5)
    pool_store = cloud.Store(settings.db_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), cloud.make_handler(cloud.Gateway(settings, pool_store)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    a = guest(base, "device-aaaaaaaaaaaa").json()["token"]
    b = guest(base, "device-bbbbbbbbbbbb").json()["token"]
    assert chat(base, a).status_code == 200  # costs 15 of the 20 shared by this ip
    second = chat(base, b)                   # b is a different device but the same ip
    assert second.status_code == 200         # 5 left, clamped, still answers
    blocked = chat(base, b)
    assert blocked.status_code == 429 and blocked.json()["error"]["type"] == "quota_day_exceeded"
    manual = pool_store.issue("manual", 1000)
    assert chat(base, manual).status_code == 200  # hand-issued tokens ignore the guest pool
    quota = httpx.get(f"{base}/v1/quota", headers={"Authorization": f"Bearer {a}"}).json()
    assert quota["state"] == "day_exhausted" and quota["resets_at"] > 0
    server.shutdown()


def test_tokens_are_stored_hashed(env):
    _, store, _ = env
    token = store.issue("t", 10)
    raw = Path(store.path).read_bytes()
    assert token.encode() not in raw


TOOL = {"type": "function", "function": {"name": "run", "description": "run a command",
                                         "parameters": {"type": "object", "properties": {"command": {"type": "string"}}}}}
CALL = {"id": "call_1", "type": "function", "function": {"name": "run", "arguments": "{\"command\": \"ls\"}"}}


def test_tool_schemas_reach_the_model_and_its_calls_come_back_charged(env):
    url, store, upstream = env
    token = store.issue("t", 1000)
    upstream.message = {"content": None, "tool_calls": [CALL]}
    reply = chat(url, token, tools=[TOOL], tool_choice="auto")
    assert reply.status_code == 200
    assert reply.json()["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "run"
    sent = upstream.seen[-1]["body"]
    assert sent["tools"] == [TOOL] and sent["tool_choice"] == "auto"
    assert reply.headers["X-Isocode-Remaining"] == "985"  # usage from the upstream, 10 + 5


def test_tool_history_is_forwarded_whole(env):
    url, store, upstream = env
    token = store.issue("t", 1000)
    history = [
        {"role": "user", "content": "list the files"},
        {"role": "assistant", "content": None, "tool_calls": [CALL]},
        {"role": "tool", "tool_call_id": "call_1", "content": "a.txt"},
    ]
    body = {"model": "default", "messages": history, "tools": [TOOL]}
    reply = httpx.post(f"{url}/v1/chat/completions", json=body, headers={"Authorization": f"Bearer {token}"})
    assert reply.status_code == 200
    assert upstream.seen[-1]["body"]["messages"] == history


def test_plain_chat_sends_no_tools_and_junk_is_rejected(env):
    url, store, upstream = env
    token = store.issue("t", 1000)
    assert chat(url, token).status_code == 200
    assert "tools" not in upstream.seen[-1]["body"]
    assert chat(url, token, tools="run").status_code == 400
    assert chat(url, token, tools=[{"type": "function"}]).status_code == 400
    assert chat(url, token, tools=[TOOL] * 65).status_code == 400
    orphan = {"messages": [{"role": "tool", "content": "x"}]}  # a result with no call id
    assert httpx.post(f"{url}/v1/chat/completions", json=orphan, headers={"Authorization": f"Bearer {token}"}).status_code == 400


def test_core_adapter_gets_native_tool_calls_through_the_gateway(env):
    url, store, upstream = env
    upstream.message = {"content": None, "tool_calls": [CALL]}
    from harness.providers.base import ToolSpec

    spec = ToolSpec(name="run", description="run a command", parameters=TOOL["function"]["parameters"])
    reply = OpenAIAdapter("guest", url, store.issue("t", 1000)).chat(
        ChatRequest(messages=[ChatMessage(role="user", content="ls")], tools=[spec])
    )
    assert [(c.name, c.args) for c in reply.tool_calls] == [("run", {"command": "ls"})]


def test_catalog_multipliers_and_weighted_billing(tmp_path):
    catalog = {
        "data": [
            {"id": "cheap-1017", "context_window": 1000000, "max_output_tokens": 65536, "multiplier": 0.2, "supports_reasoning": True},
            {"id": "heavy", "context_length": 200000, "multiplier": 2.0, "supports_reasoning": False},
        ],
        "models": [
            {"slug": "cheap-1017", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "max"}]},
        ],
    }

    class CatalogUpstream:
        def __init__(self) -> None:
            self.seen: list[dict] = []
            self.models_status = 200
            self.refuse_effort = False
            outer = self

            class H(BaseHTTPRequestHandler):
                def log_message(self, *_a: object) -> None:
                    pass

                def do_GET(self) -> None:
                    raw = json.dumps(catalog).encode()
                    self.send_response(outer.models_status)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

                def do_POST(self) -> None:
                    body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    outer.seen.append(body)
                    if outer.refuse_effort and "reasoning_effort" in body:
                        raw = b'{"error":{"message":"unsupported reasoning_effort"}}'
                        self.send_response(400)
                    else:
                        raw = json.dumps({
                            "model": body["model"],
                            "choices": [{"message": {"content": "ok"}}],
                            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                        }).encode()
                        self.send_response(200)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)

            self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            self.url = f"http://127.0.0.1:{self.server.server_port}"

    upstream = CatalogUpstream()
    try:
        settings = cloud.Settings(
            db_path=str(tmp_path / "cat.db"), port=0, upstream_url=upstream.url,
            models=("cheap", "heavy"), max_tokens_cap=1000, model_multipliers="heavy=3.0",
        )
        store = cloud.Store(settings.db_path)
        server = ThreadingHTTPServer(("127.0.0.1", 0), cloud.make_handler(cloud.Gateway(settings, store)))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            listed = httpx.get(f"{url}/v1/models").json()["data"]
            by_id = {m["id"]: m for m in listed}
            # cheap matched cheap-1017 prefix; heavy used ISOCODE_MODEL_MULTIPLIERS override
            assert by_id["cheap"]["cost_multiplier"] == 0.2
            assert by_id["cheap"]["context_length"] == 1000000
            assert by_id["cheap"]["reasoning_efforts"] == ["low", "max"]
            assert by_id["heavy"]["cost_multiplier"] == 3.0

            token = store.issue("t", 100)
            # 15 raw tokens * 0.2 = 3 billed tokens -> remaining 97; max_tokens scaled by int(100 / 0.2) -> capped at 1000
            resp = chat(url, token, model="cheap", max_tokens=5000, reasoning_effort="max")
            assert resp.status_code == 200
            assert resp.headers["X-Isocode-Remaining"] == "97"
            assert upstream.seen[-1]["reasoning_effort"] == "max"
            assert upstream.seen[-1]["max_tokens"] == 500

            # cached catalog keeps serving even when upstream /v1/models temporarily fails
            upstream.models_status = 500
            assert httpx.get(f"{url}/v1/models").json()["data"][0]["cost_multiplier"] == 0.2

            # 400 on reasoning_effort retries automatically without the field
            upstream.refuse_effort = True
            retry_resp = chat(url, token, model="heavy", reasoning_effort="high")
            assert retry_resp.status_code == 200
            assert "reasoning_effort" not in upstream.seen[-1]
            # 15 raw tokens * 3.0 = 45 -> remaining 97 - 45 = 52
            assert retry_resp.headers["X-Isocode-Remaining"] == "52"
        finally:
            server.shutdown()
    finally:
        upstream.server.shutdown()
