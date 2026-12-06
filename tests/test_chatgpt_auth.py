"""sign in with chatgpt: store, login against a fake auth server, refresh, revocation, cli."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from harness import chatgpt_auth, cli
from harness.chatgpt_auth import AuthError, NeedLogin, Store


def jwt(claims: dict) -> str:
    # unsigned token: the client only reads claims
    def seg(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    return f"{seg({'alg': 'none'})}.{seg(claims)}."


class FakeAuth:
    # in-memory authorization server: registration, pkce, rotation, revocation
    ISSUED = "client_issued_1"

    def __init__(self) -> None:
        self.codes: dict[str, dict] = {}
        self.refresh_tokens: dict[str, str] = {}
        self.revoked: list[str] = []
        self.token_calls: list[dict] = []
        self.refresh_error: str | None = None
        self.revoke_status = 200
        self.scope = chatgpt_auth.SCOPE
        self.expires_in = 3600
        self.counter = 0
        self.email = "me@example.com"
        self.id_token_overrides: dict = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a) -> None:
                pass

            def _send(self, status: int, body: dict) -> None:
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                if self.path == "/.well-known/openid-configuration":
                    self._send(200, {"revocation_endpoint": f"{outer.base}/oauth/revoke"})
                else:
                    self._send(404, {})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(length).decode()).items()}
                if self.path == "/oauth/revoke":
                    outer.revoked.append(form["token"])
                    self._send(outer.revoke_status, {})
                elif self.path == "/api/accounts/oauth/token":
                    outer.token_calls.append(form)
                    status, body = outer.token(form)
                    self._send(status, body)
                else:
                    self._send(404, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def mint(self, client_id: str, nonce: str | None) -> dict:
        self.counter += 1
        refresh = f"refresh-{self.counter}"
        self.refresh_tokens[refresh] = client_id
        claims = {
            "iss": self.base, "aud": client_id, "sub": "user-1", "email": self.email,
            "exp": time.time() + 3600, "nonce": nonce,
        }
        claims.update(self.id_token_overrides)
        return {
            "access_token": f"access-{self.counter}", "refresh_token": refresh, "expires_in": self.expires_in,
            "token_type": "Bearer", "scope": self.scope, "id_token": jwt(claims),
        }

    def token(self, form: dict) -> tuple[int, dict]:
        if form["grant_type"] == "authorization_code":
            grant = self.codes.pop(form["code"], None)
            if grant is None or form["client_id"] != grant["client_id"]:
                return 400, {"error": "invalid_grant"}
            digest = hashlib.sha256(form["code_verifier"].encode()).digest()
            if base64.urlsafe_b64encode(digest).rstrip(b"=").decode() != grant["challenge"]:
                return 400, {"error": "invalid_grant"}
            if form["redirect_uri"] != grant["redirect_uri"] or form.get("resource") != chatgpt_auth.RESOURCE:
                return 400, {"error": "invalid_request"}
            return 200, self.mint(form["client_id"], grant["nonce"])
        if self.refresh_error:
            return 400, {"error": {"code": self.refresh_error}}
        if self.refresh_tokens.pop(form["refresh_token"], None) is None:
            return 400, {"error": "invalid_grant"}
        return 200, self.mint(form["client_id"], None)

    def browser(self, url: str) -> None:
        # plays the user: checks the authorize request, then calls the loopback callback
        parts = urllib.parse.urlsplit(url)
        assert parts.path == "/api/accounts/authorize"
        q = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query).items()}
        assert q["code_challenge_method"] == "S256"
        assert q["response_type"] == "code"
        assert q["resource"] == chatgpt_auth.RESOURCE
        assert chatgpt_auth.PLAN_SCOPE in q["scope"].split()
        assert q["redirect_uri"].startswith("http://127.0.0.1:")
        assert q["ext_agent_host_id"].startswith("urn:uuid:")
        first = q["client_id"] == chatgpt_auth.DYNAMIC_CLIENT_ID
        assert (q.get("agent_name_hint") == "IsoCode") == first
        client_id = self.ISSUED if first else q["client_id"]
        code = f"code-{len(self.codes) + 1}-{self.counter}"
        self.codes[code] = {
            "client_id": client_id, "challenge": q["code_challenge"], "nonce": q["nonce"],
            "redirect_uri": q["redirect_uri"],
        }
        cb = {"code": code, "state": q["state"], "client_id": client_id}
        threading.Thread(
            target=lambda: httpx.get(q["redirect_uri"], params=cb, timeout=5), daemon=True
        ).start()


@pytest.fixture
def auth(monkeypatch):
    server = FakeAuth()
    monkeypatch.setenv("HARNESS_CHATGPT_AUTH_BASE", server.base)
    yield server
    server.close()


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "home"))
    return Store()


def sign_in(store: Store, auth: FakeAuth) -> dict:
    acct, _ = chatgpt_auth.login(store, port=0, open_browser=auth.browser, notify=lambda _: None, timeout=10)
    return acct


def test_first_login_registers_and_saves(store, auth):
    acct, first = chatgpt_auth.login(store, port=0, open_browser=auth.browser, notify=lambda _: None, timeout=10)
    assert first is True
    assert acct["client_id"] == FakeAuth.ISSUED
    assert acct["email"] == "me@example.com"
    assert acct["plan_usage"] is True
    assert store.access_token() == "access-1"
    assert store.has_login()
    # the code exchange went out with the issued client id, not the dynamic one
    assert auth.token_calls[0]["client_id"] == FakeAuth.ISSUED


def test_second_login_reuses_client_id_and_hint(store, auth):
    sign_in(store, auth)
    acct, first = chatgpt_auth.login(store, port=0, open_browser=auth.browser, notify=lambda _: None, timeout=10)
    assert first is False
    assert acct["client_id"] == FakeAuth.ISSUED


def test_login_prints_url_and_no_browser_path(store, auth):
    lines: list[str] = []
    seen: list[str] = []

    def quiet_open(url: str) -> None:
        # the --no-browser path opens nothing, the test plays the user by hand from the printed url
        seen.append(url)
        auth.browser(url)

    chatgpt_auth.login(store, port=0, open_browser=quiet_open, notify=lines.append, timeout=10)
    assert seen[0] in lines[0]
    assert lines[0].startswith("Continue with ChatGPT")


def test_state_mismatch_is_ignored_until_timeout(store, auth):
    def wrong_state(url: str) -> None:
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        resp = httpx.get(q["redirect_uri"], params={"code": "x", "state": "nope", "client_id": "c"}, timeout=5)
        assert resp.status_code == 400

    with pytest.raises(AuthError, match="timed out"):
        chatgpt_auth.login(store, port=0, open_browser=wrong_state, notify=lambda _: None, timeout=0.5)
    assert not store.has_login()


def test_callback_error_is_reported(store, auth):
    def deny(url: str) -> None:
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        httpx.get(q["redirect_uri"], params={"error": "access_denied", "state": q["state"]}, timeout=5)

    with pytest.raises(AuthError, match="access_denied"):
        chatgpt_auth.login(store, port=0, open_browser=deny, notify=lambda _: None, timeout=10)


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"iss": "https://evil.example"}, "issuer"),
        ({"aud": "someone-else"}, "audience"),
        ({"exp": 1}, "expired"),
        ({"nonce": "other"}, "nonce"),
        ({"sub": ""}, "subject"),
    ],
)
def test_id_token_claim_checks(store, auth, override, message):
    auth.id_token_overrides = override
    with pytest.raises(AuthError, match=message):
        sign_in(store, auth)
    assert not store.has_login()


def test_missing_issued_client_id_is_refused(store, auth):
    def no_client(url: str) -> None:
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        httpx.get(q["redirect_uri"], params={"code": "c", "state": q["state"]}, timeout=5)

    with pytest.raises(AuthError, match="issued client ID"):
        chatgpt_auth.login(store, port=0, open_browser=no_client, notify=lambda _: None, timeout=10)


def test_refresh_rotates_tokens(store, auth):
    sign_in(store, auth)
    # fresh token: no network call
    calls = len(auth.token_calls)
    assert store.access_token() == "access-1"
    assert len(auth.token_calls) == calls
    # forced refresh rotates both tokens, the old refresh token is spent
    assert store.access_token(force_refresh=True) == "access-2"
    refresh_call = auth.token_calls[-1]
    assert refresh_call["grant_type"] == "refresh_token"
    assert refresh_call["refresh_token"] == "refresh-1"
    assert "scope" not in refresh_call
    assert refresh_call["resource"] == chatgpt_auth.RESOURCE
    assert store.active()["refresh_token"] == "refresh-2"


def test_refresh_near_expiry(store, auth):
    # a token that lives less than the margin is refreshed on the next use
    auth.expires_in = 100
    sign_in(store, auth)
    assert store.access_token() == "access-2"


def test_terminal_refresh_error_clears_tokens(store, auth):
    sign_in(store, auth)
    auth.refresh_error = "refresh_token_reused"
    with pytest.raises(NeedLogin, match="refresh_token_reused"):
        store.access_token(force_refresh=True)
    acct = store.active()
    assert "refresh_token" not in acct and "access_token" not in acct
    # the issued client id survives for the next sign-in
    assert acct["client_id"] == FakeAuth.ISSUED
    with pytest.raises(NeedLogin):
        store.access_token()


def test_temporary_refresh_error_keeps_tokens(store, auth):
    sign_in(store, auth)
    auth.refresh_error = "server_error"
    with pytest.raises(AuthError) as info:
        store.access_token(force_refresh=True)
    assert not isinstance(info.value, NeedLogin)
    assert store.has_login()


def test_parallel_refresh_uses_the_token_once(store, auth):
    auth.expires_in = 100
    sign_in(store, auth)
    # refreshed tokens live long, only the first one is about to lapse
    auth.expires_in = 3600
    results: list[str] = []
    threads = [threading.Thread(target=lambda: results.append(Store().access_token())) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    # the lock serializes them, the later ones see the fresh token of the first
    assert len(set(results)) == 1
    assert [c["refresh_token"] for c in auth.token_calls if c["grant_type"] == "refresh_token"] == ["refresh-1"]


def test_logout_revokes_and_clears(store, auth):
    sign_in(store, auth)
    assert chatgpt_auth.logout(store, retry_delay=0) is True
    assert auth.revoked == ["refresh-1"]
    assert not store.has_login()
    assert store.active()["client_id"] == FakeAuth.ISSUED
    assert chatgpt_auth.status(store)["signed_in"] is False


def test_logout_clears_even_when_revocation_fails(store, auth):
    sign_in(store, auth)
    auth.revoke_status = 500
    assert chatgpt_auth.logout(store, retry_delay=0) is False
    assert not store.has_login()


@pytest.mark.skipif(os.name == "nt", reason="windows has no posix modes")
def test_files_are_private(store, auth):
    sign_in(store, auth)
    assert (store.path.stat().st_mode & 0o777) == 0o600
    assert ((store.root / "chatgpt_host_id").stat().st_mode & 0o777) == 0o600
    assert not list(store.root.glob(".*.tmp"))


def test_status_has_no_tokens(store, auth):
    sign_in(store, auth)
    info = chatgpt_auth.status(store)
    assert info["signed_in"] is True and info["plan_usage"] is True and info["email"] == "me@example.com"
    assert 3000 < info["expires_in_s"] <= 3600
    assert "access" not in json.dumps(info) and "refresh" not in json.dumps(info)


def test_plan_scope_missing_is_flagged(store, auth):
    auth.scope = "openid profile email offline_access resource.invoke"
    acct = sign_in(store, auth)
    assert acct["plan_usage"] is False


def test_parse_model_list_both_shapes():
    plan = {"models": [
        {"slug": "a", "display_name": "A", "visibility": "list"},
        {"slug": "b", "visibility": "hide"},
        {"slug": "c"},
    ]}
    assert chatgpt_auth.parse_model_list(plan) == [{"slug": "a", "name": "A"}, {"slug": "c", "name": "c"}]
    assert chatgpt_auth.parse_model_list({"data": [{"id": "m1"}]}) == [{"slug": "m1", "name": "m1"}]
    assert chatgpt_auth.parse_model_list([]) == []


# ---- cli ----


def run_cli(argv: list[str], capsys) -> tuple[int, dict]:
    code = cli.main(argv)
    out = capsys.readouterr().out.strip().splitlines()
    return code, json.loads(out[-1]) if out else {}


def test_cli_login_status_models_logout(store, auth, tmp_path, monkeypatch, capsys):
    import webbrowser

    monkeypatch.setattr(webbrowser, "open", lambda url: auth.browser(url) or True)
    api = FakeModelsApi()
    monkeypatch.setattr(cli, "CHATGPT_BASE_URL", api.base)
    config = tmp_path / "config.yaml"
    root = str(tmp_path)

    code, out = run_cli(["chatgpt", "login", "--json", "--port", "0", "--root", root, "--config", str(config)], capsys)
    assert code == 0, out
    assert out["ok"] and out["email"] == "me@example.com" and out["plan_usage"] is True
    assert out["provider"] == "chatgpt" and out["first_sign_in"] is True
    assert "access" not in json.dumps(out) and "refresh" not in json.dumps(out)

    # the provider entry is in the config without any key
    from harness.config import load_config

    entry = next(p for p in load_config(config).providers if p.name == "chatgpt")
    assert entry.protocol_type == "chatgpt" and entry.api_key == "" and entry.is_active
    assert entry.base_url == api.base

    code, out = run_cli(["chatgpt", "status", "--json"], capsys)
    assert code == 0 and out["signed_in"] is True and out["email"] == "me@example.com"

    code, out = run_cli(["provider", "list", "--json", "--root", root, "--config", str(config)], capsys)
    assert next(p for p in out["providers"] if p["name"] == "chatgpt")["has_key"] is True

    code, out = run_cli(["chatgpt", "logout", "--json"], capsys)
    assert code == 0 and out == {"ok": True, "signed_in": False, "revoked": True}
    code, out = run_cli(["chatgpt", "status", "--json"], capsys)
    assert out["signed_in"] is False
    code, out = run_cli(["chatgpt", "models", "--json"], capsys)
    assert code == 2 and out["reason"] == "not_signed_in"
    api.close()


def test_cli_login_failure_envelope(store, auth, tmp_path, monkeypatch, capsys):
    import webbrowser

    auth.id_token_overrides = {"aud": "other"}
    monkeypatch.setattr(webbrowser, "open", lambda url: auth.browser(url) or True)
    config = tmp_path / "config.yaml"
    code, out = run_cli(["chatgpt", "login", "--json", "--port", "0", "--root", str(tmp_path), "--config", str(config)], capsys)
    assert code == 1 and out["ok"] is False and out["reason"] == "auth_error"
    assert not config.exists()


def test_cli_login_keeps_other_providers_and_primary(store, auth, tmp_path, monkeypatch, capsys):
    import webbrowser

    import yaml

    monkeypatch.setattr(webbrowser, "open", lambda url: auth.browser(url) or True)
    api = FakeModelsApi()
    monkeypatch.setattr(cli, "CHATGPT_BASE_URL", api.base)
    config = tmp_path / "config.yaml"
    config.write_text(yaml.safe_dump({"providers": [
        {"name": "local", "base_url": "http://localhost:11434", "protocol_type": "ollama", "is_active": True},
    ]}), encoding="utf-8")
    code, out = run_cli(["chatgpt", "login", "--json", "--port", "0", "--root", str(tmp_path), "--config", str(config)], capsys)
    assert code == 0
    names = [p["name"] for p in yaml.safe_load(config.read_text())["providers"]]
    assert names == ["local", "chatgpt"]
    code, out = run_cli(["chatgpt", "login", "--json", "--primary", "--port", "0", "--root", str(tmp_path), "--config", str(config)], capsys)
    assert code == 0 and out["first_sign_in"] is False
    names = [p["name"] for p in yaml.safe_load(config.read_text())["providers"]]
    assert names == ["chatgpt", "local"]
    api.close()


class FakeModelsApi:
    # answers GET /models like the plan sign-in route, with the bearer it expects
    def __init__(self) -> None:
        outer = self
        self.seen_auth: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a) -> None:
                pass

            def do_GET(self) -> None:
                outer.seen_auth.append(self.headers.get("Authorization", ""))
                raw = json.dumps({"models": [
                    {"slug": "gpt-x", "display_name": "GPT X", "visibility": "list"},
                    {"slug": "hidden", "visibility": "hide"},
                ]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
