"""sign in with chatgpt: openai's self-serve oauth flow for local open-source apps.

ported from microsoft/FreeHand (src/freehand/runtime/auth.py, MIT), reworked for httpx and the harness store layout.
the first sign-in registers this app with client_id=dynamic_agent_client, openai returns an issued client id bound to
the user, every later sign-in and refresh uses it. the access token is a bearer for https://api.openai.com/v1/responses
and draws on the chatgpt plan usage. tokens live in $HARNESS_HOME/chatgpt_auth.json (0600, atomic) and are never printed.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import secrets
import threading
import time
import urllib.parse
import uuid
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx

from harness.gitprovision import harness_home

try:
    import fcntl
except ImportError:  # windows: msvcrt.locking takes its place
    fcntl = None  # type: ignore[assignment]
try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

# threads of one process share the file handle rules of the os, so they are serialized here first
_REFRESH_LOCK = threading.Lock()
WIN_LOCK_TRIES = 600

AGENT_NAME = "IsoCode"
DYNAMIC_CLIENT_ID = "dynamic_agent_client"
RESOURCE = "https://api.openai.com/v1"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
SCOPE = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"
CALLBACK_PATH = "/auth/callback"
DEFAULT_PORT = 1455
USAGE_URL = "https://chatgpt.com/settings/usage"
# refresh this close to expiry so no request starts with a token about to lapse
REFRESH_MARGIN_S = 300
# refresh errors after which the token set is unusable: clear it and sign in again with the issued client id
TERMINAL_REFRESH_ERRORS = {
    "invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
    "refresh_token_invalidated", "refresh_token_reused",
}


class AuthError(Exception):
    # a sign-in or refresh problem; temporary unless it is a NeedLogin
    pass


class NeedLogin(AuthError):
    # no usable credentials: the user has to run "harness chatgpt login"
    pass


class HTTPStatusError(Exception):
    # the auth server answered with an error status
    def __init__(self, status: int, body: str):
        super().__init__(f"HTTP {status}")
        self.status = status
        self.body = body


def auth_base() -> str:
    # overridable for tests, the real service is auth.openai.com
    return (os.environ.get("HARNESS_CHATGPT_AUTH_BASE") or "https://auth.openai.com").rstrip("/")


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def jwt_claims(token: str) -> dict[str, Any]:
    # claims only, the signature is not checked here (see check_id_token)
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except Exception as exc:  # noqa: BLE001
        raise AuthError(f"malformed ID token ({exc.__class__.__name__})") from None
    if not isinstance(claims, dict):
        raise AuthError("malformed ID token (claims are not an object)")
    return claims


def error_code(body: str) -> str | None:
    # oauth error body: {"error": "code"} or {"error": {"code"|"type": ...}}
    try:
        data = json.loads(body)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    err = data.get("error")
    if isinstance(err, dict):
        code = err.get("code") or err.get("type")
        return code if isinstance(code, str) else None
    if isinstance(err, str):
        return err
    code = data.get("code")
    return code if isinstance(code, str) else None


def _post_form(url: str, fields: dict[str, str], timeout: float = 60) -> dict[str, Any]:
    resp = httpx.post(url, data=fields, headers={"Accept": "application/json"}, timeout=timeout)
    if resp.status_code >= 400:
        raise HTTPStatusError(resp.status_code, resp.text)
    if not resp.content.strip():
        return {}
    data = resp.json()
    if not isinstance(data, dict):
        raise ValueError("response is not a json object")  # noqa: TRY004
    return data


def _get_json(url: str, token: str | None = None, timeout: float = 60) -> Any:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = httpx.get(url, headers=headers, timeout=timeout)
    if resp.status_code >= 400:
        raise HTTPStatusError(resp.status_code, resp.text)
    return resp.json()


def _clear_tokens(acct: dict[str, Any]) -> None:
    for key in ("access_token", "refresh_token", "id_token", "expires_at"):
        acct.pop(key, None)


def _apply_token_response(acct: dict[str, Any], token: dict[str, Any]) -> None:
    # replace access token, expiry, scopes and the (rotated) refresh token together
    for field in ("access_token", "refresh_token", "expires_in"):
        if not token.get(field):
            raise AuthError(f"token response is missing {field}")
    scopes = str(token.get("scope") or "").split() or acct.get("scopes") or []
    acct.update(
        access_token=token["access_token"],
        refresh_token=token["refresh_token"],
        token_type=token.get("token_type") or "Bearer",
        expires_at=time.time() + float(token["expires_in"]),
        scopes=scopes,
        plan_usage=PLAN_SCOPE in scopes,
        saved_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )
    if token.get("id_token"):
        acct["id_token"] = token["id_token"]


def _win_lock(f: Any) -> None:
    # windows: lock the first byte, wait up to a minute for another process that is refreshing
    f.seek(0)
    for _ in range(WIN_LOCK_TRIES):
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            time.sleep(0.1)
    raise AuthError("another process holds the sign-in lock for over a minute")


class Store:
    # chatgpt_auth.json: {"active": subject, "accounts": {subject: record}}, plus a stable per-install host id

    def __init__(self, root: Path | None = None) -> None:
        self.root = Path(root) if root else harness_home()
        self.path = self.root / "chatgpt_auth.json"

    def load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        data.setdefault("active", None)
        if not isinstance(data.get("accounts"), dict):
            data["accounts"] = {}
        return data

    def _write_private(self, path: Path, text: str) -> None:
        # temp file with 0600 from the first byte, then an atomic rename
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        if os.name != "nt":
            os.chmod(path, 0o600)

    def save(self, data: dict[str, Any]) -> None:
        self._write_private(self.path, json.dumps(data, indent=1) + "\n")

    def host_id(self) -> str:
        # opaque, stable, per-install id (urn:uuid form), created once before the first sign-in
        path = self.root / "chatgpt_host_id"
        try:
            value = path.read_text(encoding="utf-8").strip()
            if value.startswith("urn:uuid:"):
                return value
        except FileNotFoundError:
            pass
        value = f"urn:uuid:{uuid.uuid4()}"
        self._write_private(path, value + "\n")
        return value

    def active(self) -> dict[str, Any] | None:
        data = self.load()
        acct = data["accounts"].get(data["active"]) if data["active"] else None
        return acct if isinstance(acct, dict) else None

    def has_login(self) -> bool:
        acct = self.active()
        return bool(acct and acct.get("refresh_token"))

    @contextlib.contextmanager
    def _locked(self) -> Iterator[None]:
        # refresh tokens rotate, so a race between two processes would invalidate one of them
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        with _REFRESH_LOCK, open(self.root / "chatgpt_auth.lock", "a+") as f:
            if fcntl:
                fcntl.flock(f, fcntl.LOCK_EX)
            elif msvcrt:
                _win_lock(f)
            try:
                yield
            finally:
                if fcntl:
                    fcntl.flock(f, fcntl.LOCK_UN)
                elif msvcrt:
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

    def access_token(self, force_refresh: bool = False, timeout: float = 60) -> str:
        # a valid access token for the active account, refreshed near expiry or when forced
        acct = self.active()
        if not acct or not acct.get("refresh_token"):
            raise NeedLogin("not signed in with ChatGPT; run `harness chatgpt login`")
        if not force_refresh and float(acct.get("expires_at") or 0) - REFRESH_MARGIN_S > time.time():
            return acct["access_token"]
        seen = acct.get("access_token")
        with self._locked():
            # another process may have refreshed while we waited for the lock
            data = self.load()
            acct = data["accounts"].get(data["active"]) if data["active"] else None
            if not acct or not acct.get("refresh_token"):
                raise NeedLogin("not signed in with ChatGPT; run `harness chatgpt login`")
            fresh = float(acct.get("expires_at") or 0) - REFRESH_MARGIN_S > time.time()
            if fresh and (not force_refresh or acct.get("access_token") != seen):
                return acct["access_token"]
            try:
                # no scope in a refresh: the grant keeps the scopes it was issued with
                token = _post_form(
                    f"{auth_base()}/api/accounts/oauth/token",
                    {
                        "grant_type": "refresh_token",
                        "client_id": acct["client_id"],
                        "refresh_token": acct["refresh_token"],
                        "resource": RESOURCE,
                    },
                    timeout=timeout,
                )
            except HTTPStatusError as exc:
                code = error_code(exc.body)
                if code in TERMINAL_REFRESH_ERRORS:
                    _clear_tokens(acct)
                    self.save(data)
                    raise NeedLogin(
                        f"the ChatGPT sign-in is no longer valid ({code}); run `harness chatgpt login`"
                    ) from None
                raise AuthError(f"token refresh failed (HTTP {exc.status}, {code or 'no error code'})") from None
            except (httpx.HTTPError, ValueError) as exc:
                raise AuthError(f"token refresh failed ({exc.__class__.__name__})") from None
            _apply_token_response(acct, token)
            self.save(data)
            return acct["access_token"]


class _Callback:
    # loopback listener for the browser redirect, started before the browser opens

    def __init__(self, state: str, port: int) -> None:
        self.state = state
        self.result: dict[str, str] = {}
        self.done = threading.Event()
        cb = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a: Any) -> None:
                pass

            def _page(self, status: int, text: str) -> None:
                body = (
                    f"<!doctype html><meta charset=utf-8><title>{AGENT_NAME}</title>"
                    f"<body style='font-family:system-ui;padding:3em'><p>{text}</p></body>"
                ).encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                url = urllib.parse.urlsplit(self.path)
                if url.path != CALLBACK_PATH:
                    self._page(404, "Not found.")
                    return
                q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
                # state is validated before anything else
                if q.get("state") != cb.state:
                    self._page(400, f"This sign-in link does not match the pending {AGENT_NAME} sign-in.")
                    return
                if q.get("error"):
                    self._page(400, "ChatGPT was not connected. You can close this window.")
                elif not q.get("code"):
                    self._page(400, "The callback did not contain an authorization code.")
                    q = {"error": "missing_code"}
                else:
                    self._page(200, "Signed in. You can close this window and return to the app.")
                cb.result = q
                cb.done.set()

        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        except OSError:
            if port == 0:
                raise
            # the default port is taken: only the port may vary
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def redirect_uri(self) -> str:
        # 127.0.0.1, never localhost
        return f"http://127.0.0.1:{self.port}{CALLBACK_PATH}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def check_id_token(id_token: str, client_id: str, nonce: str) -> dict[str, Any]:
    # claims of an id token that came straight from the token endpoint over tls: openid connect core 3.1.3.7
    # accepts that in place of a signature check, and there is no rs256 verifier in the dependencies
    claims = jwt_claims(id_token)
    aud = claims.get("aud")
    if claims.get("iss") != auth_base():
        raise AuthError("ID token issuer does not match")
    if client_id not in (aud if isinstance(aud, list) else [aud]):
        raise AuthError("ID token audience does not match the issued client ID")
    if float(claims.get("exp") or 0) < time.time() - 60:
        raise AuthError("ID token has expired")
    if claims.get("nonce") != nonce:
        raise AuthError("ID token nonce does not match this sign-in")
    if not claims.get("sub"):
        raise AuthError("ID token has no subject")
    return claims


def login(
    store: Store,
    *,
    port: int = DEFAULT_PORT,
    open_browser: Callable[[str], Any] | None = None,
    notify: Callable[[str], Any] = print,
    timeout: float = 600,
) -> tuple[dict[str, Any], bool]:
    # runs the browser sign-in, returns (account record, first_sign_in); open_browser=lambda url: None prints only
    host_id = store.host_id()
    existing = store.active()
    reauth = bool(existing and existing.get("client_id"))
    client_id = existing["client_id"] if reauth else DYNAMIC_CLIENT_ID
    verifier = b64url(secrets.token_bytes(32))
    state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    cb = _Callback(state, port)
    try:
        params = {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": cb.redirect_uri,
            "scope": SCOPE,
            "resource": RESOURCE,
            "state": state,
            "nonce": nonce,
            "code_challenge": b64url(hashlib.sha256(verifier.encode()).digest()),
            "code_challenge_method": "S256",
            "ext_agent_host_id": host_id,
        }
        if reauth:
            if existing.get("email"):
                params["login_hint"] = existing["email"]
        else:
            # the name hint is for the first registration only
            params["agent_name_hint"] = AGENT_NAME
        url = f"{auth_base()}/api/accounts/authorize?{urllib.parse.urlencode(params)}"
        notify(f"Continue with ChatGPT in your browser. If it does not open, visit:\n{url}")
        if open_browser is None:
            import webbrowser

            open_browser = webbrowser.open
        open_browser(url)
        if not cb.done.wait(timeout):
            raise AuthError("timed out waiting for the browser sign-in")
        result = cb.result
    finally:
        cb.close()
    if result.get("error"):
        raise AuthError(f"ChatGPT sign-in was not completed ({result['error']})")
    issued = result.get("client_id")
    if reauth:
        if issued and issued != client_id:
            raise AuthError("the callback returned a different client ID than this registration; not saved")
        issued = client_id
    elif not issued or issued == DYNAMIC_CLIENT_ID:
        raise AuthError("registration incomplete: the callback did not contain an issued client ID")
    try:
        token = _post_form(
            f"{auth_base()}/api/accounts/oauth/token",
            {
                "grant_type": "authorization_code",
                "client_id": issued,
                "code": result["code"],
                "code_verifier": verifier,
                "redirect_uri": cb.redirect_uri,
                "resource": RESOURCE,
            },
        )
    except HTTPStatusError as exc:
        code = error_code(exc.body)
        raise AuthError(
            f"code exchange failed (HTTP {exc.status}, {code or 'no error code'}); run the sign-in again"
        ) from None
    except (httpx.HTTPError, ValueError) as exc:
        raise AuthError(f"code exchange failed ({exc.__class__.__name__})") from None
    if not token.get("id_token"):
        raise AuthError("token response did not contain an ID token")
    claims = check_id_token(token["id_token"], issued, nonce)
    if reauth and existing.get("subject") and claims["sub"] != existing["subject"]:
        raise AuthError("signed in as a different account; run `harness chatgpt logout` first")
    data = store.load()
    acct = data["accounts"].get(claims["sub"]) or {}
    first = not acct.get("client_id")
    acct.update(
        subject=claims["sub"], email=claims.get("email"), issuer=claims.get("iss"),
        client_id=issued, ext_agent_host_id=host_id,
    )
    _apply_token_response(acct, token)
    data["accounts"][claims["sub"]] = acct
    data["active"] = claims["sub"]
    store.save(data)
    return acct, first


def logout(store: Store, retry_delay: float = 1.0) -> bool:
    # revokes the refresh token, then clears the tokens; the issued client id and the host id stay
    # returns whether the revocation was confirmed, the local tokens are cleared either way
    data = store.load()
    acct = data["accounts"].get(data["active"]) if data["active"] else None
    if not isinstance(acct, dict) or not acct.get("refresh_token"):
        return True
    revoked = False
    for attempt in range(3):
        try:
            endpoint = _get_json(f"{auth_base()}/.well-known/openid-configuration")["revocation_endpoint"]
            _post_form(
                endpoint,
                {"token": acct["refresh_token"], "token_type_hint": "refresh_token", "client_id": acct["client_id"]},
            )
            revoked = True
            break
        except HTTPStatusError as exc:
            # a 4xx will not get better by asking again
            if exc.status < 500:
                break
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            pass
        time.sleep(retry_delay * (attempt + 1))
    with store._locked():
        # reload under the lock so a concurrent refresh is not overwritten with stale tokens
        data = store.load()
        acct = data["accounts"].get(data["active"]) if data["active"] else None
        if isinstance(acct, dict):
            _clear_tokens(acct)
            store.save(data)
    return revoked


def status(store: Store) -> dict[str, Any]:
    # what the ui and "status" show: never a token
    acct = store.active()
    signed_in = bool(acct and acct.get("refresh_token"))
    if not acct:
        return {"signed_in": False, "email": None, "plan_usage": False, "expires_at": None, "expires_in_s": None}
    expires = float(acct.get("expires_at") or 0) if signed_in else 0.0
    return {
        "signed_in": signed_in,
        "email": acct.get("email"),
        "plan_usage": bool(acct.get("plan_usage")) if signed_in else False,
        "expires_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(expires)) if expires else None,
        "expires_in_s": int(expires - time.time()) if expires else None,
    }


def parse_model_list(data: Any) -> list[dict[str, Any]]:
    # plan sign-in returns {"models": [{slug, display_name, visibility}]}, show only visibility "list";
    # an api key returns the standard {"data": [{"id": ...}]}
    if not isinstance(data, dict):
        return []
    if isinstance(data.get("models"), list):
        return [
            {"slug": m.get("slug"), "name": m.get("display_name") or m.get("slug")}
            for m in data["models"]
            if isinstance(m, dict) and m.get("visibility", "list") == "list" and m.get("slug")
        ]
    return [{"slug": m.get("id"), "name": m.get("id")} for m in data.get("data") or [] if isinstance(m, dict) and m.get("id")]


def list_models(token: str, api_base: str = RESOURCE, timeout: float = 5) -> list[dict[str, Any]]:
    # models this credential may use, in the server's order
    return parse_model_list(_get_json(f"{api_base.rstrip('/')}/models", token, timeout=timeout))
