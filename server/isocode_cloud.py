"""isocode cloud: guest quota gateway in front of one upstream llm, openai-compatible.

one file, stdlib server + sqlite + httpx (already a core dependency), so the 1 vcpu / 2 GB vps
needs no new packages. the desktop app sees it as a normal `openai` provider, nothing in the core changes.

    python server/isocode_cloud.py issue --label demo --quota 2000000
    python server/isocode_cloud.py serve
    python server/isocode_cloud.py usage
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

SCHEMA = """
CREATE TABLE IF NOT EXISTS tokens (
    id          TEXT PRIMARY KEY,           -- sha256 of the token, the token itself is never stored
    label       TEXT NOT NULL,
    quota_total INTEGER NOT NULL,           -- lifetime budget in llm tokens (prompt + completion)
    used        INTEGER NOT NULL DEFAULT 0,
    daily_limit INTEGER NOT NULL,           -- 0 means no daily cap
    day         TEXT NOT NULL DEFAULT '',   -- utc date of day_used
    day_used    INTEGER NOT NULL DEFAULT 0,
    disabled    INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS usage_log (
    ts INTEGER NOT NULL, token_id TEXT NOT NULL, model TEXT NOT NULL,
    prompt INTEGER NOT NULL, completion INTEGER NOT NULL, status INTEGER NOT NULL, ms INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS signups (ip TEXT NOT NULL, day TEXT NOT NULL, n INTEGER NOT NULL, PRIMARY KEY (ip, day));
"""


@dataclass(frozen=True)
class Settings:
    db_path: str = "isocode_cloud.db"
    host: str = "127.0.0.1"
    port: int = 8787
    upstream_url: str = ""
    upstream_key: str = ""
    models: tuple[str, ...] = ()        # allow-list; first one answers `default`; empty means pass through
    max_tokens_cap: int = 4096          # per request, protects the budget from one greedy call
    concurrency: int = 4                # simultaneous upstream calls, the rest wait then get 503
    open_signup: bool = False           # POST /v1/guest; off by default, tokens come from the cli
    signup_quota: int = 200_000
    signup_daily: int = 50_000
    signups_per_ip_day: int = 3
    trust_proxy: bool = False           # read the client ip from x-forwarded-for (behind nginx only)

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ.get
        return cls(
            db_path=env("ISOCODE_DB", cls.db_path),
            host=env("ISOCODE_HOST", cls.host),
            port=int(env("ISOCODE_PORT", cls.port)),
            upstream_url=env("ISOCODE_UPSTREAM_URL", "").rstrip("/"),
            upstream_key=env("ISOCODE_UPSTREAM_KEY", ""),
            models=tuple(m.strip() for m in env("ISOCODE_MODELS", "").split(",") if m.strip()),
            max_tokens_cap=int(env("ISOCODE_MAX_TOKENS", cls.max_tokens_cap)),
            concurrency=int(env("ISOCODE_CONCURRENCY", cls.concurrency)),
            open_signup=env("ISOCODE_OPEN_SIGNUP", "0") == "1",
            signup_quota=int(env("ISOCODE_SIGNUP_QUOTA", cls.signup_quota)),
            signup_daily=int(env("ISOCODE_SIGNUP_DAILY", cls.signup_daily)),
            trust_proxy=env("ISOCODE_TRUST_PROXY", "0") == "1",
        )


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    # a connection per operation, wal mode, BEGIN IMMEDIATE around every write so threads cannot race the counters
    def __init__(self, path: str):
        self.path = path
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        return conn

    def issue(self, label: str, quota: int, daily: int = 0) -> str:
        token = "isc_" + secrets.token_urlsafe(24)
        with self._conn() as c:
            c.execute(
                "INSERT INTO tokens (id, label, quota_total, daily_limit, created_at) VALUES (?,?,?,?,?)",
                (_hash(token), label, quota, daily, int(time.time())),
            )
        return token

    def lookup(self, token: str) -> sqlite3.Row | None:
        with self._conn() as c:
            return c.execute("SELECT * FROM tokens WHERE id=?", (_hash(token),)).fetchone()

    @staticmethod
    def remaining(row: sqlite3.Row) -> int:
        # the smaller of lifetime budget and what is left today
        left = row["quota_total"] - row["used"]
        if row["daily_limit"]:
            day_used = row["day_used"] if row["day"] == _today() else 0
            left = min(left, row["daily_limit"] - day_used)
        return max(left, 0)

    def charge(self, token_id: str, model: str, prompt: int, completion: int, status: int, ms: int) -> None:
        total = prompt + completion
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT day, day_used FROM tokens WHERE id=?", (token_id,)).fetchone()
            day_used = row["day_used"] if row and row["day"] == _today() else 0
            c.execute(
                "UPDATE tokens SET used=used+?, day=?, day_used=? WHERE id=?",
                (total, _today(), day_used + total, token_id),
            )
            c.execute(
                "INSERT INTO usage_log VALUES (?,?,?,?,?,?,?)",
                (int(time.time()), token_id, model, prompt, completion, status, ms),
            )
            c.execute("COMMIT")

    def set_disabled(self, label: str, disabled: bool) -> int:
        with self._conn() as c:
            return c.execute("UPDATE tokens SET disabled=? WHERE label=?", (int(disabled), label)).rowcount

    def signup_slot(self, ip: str, limit: int) -> bool:
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT n FROM signups WHERE ip=? AND day=?", (ip, _today())).fetchone()
            if row and row["n"] >= limit:
                c.execute("COMMIT")
                return False
            c.execute(
                "INSERT INTO signups VALUES (?,?,1) ON CONFLICT(ip, day) DO UPDATE SET n=n+1", (ip, _today())
            )
            c.execute("COMMIT")
            return True

    def report(self) -> list[sqlite3.Row]:
        with self._conn() as c:
            return c.execute(
                "SELECT label, quota_total, used, daily_limit, disabled FROM tokens ORDER BY created_at"
            ).fetchall()


def log(event: str, **fields: object) -> None:
    # one json line per event, grep-able on the vps and parseable later
    print(json.dumps({"ts": int(time.time()), "event": event, **fields}, ensure_ascii=False), file=sys.stderr, flush=True)


class Gateway:
    def __init__(self, settings: Settings, store: Store):
        self.settings = settings
        self.store = store
        self.slots = threading.BoundedSemaphore(settings.concurrency)

    def resolve_model(self, requested: str) -> str | None:
        allowed = self.settings.models
        if not allowed:
            return requested or "default"
        if requested in ("", "default"):
            return allowed[0]
        return requested if requested in allowed else None


def make_handler(gw: Gateway) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "isocode-cloud"

        def log_message(self, *_args: object) -> None:  # replaced by structured log()
            pass

        # ---- helpers ----
        def _send(self, status: int, body: dict, headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _error(self, status: int, code: str, message: str) -> None:
            self._send(status, {"error": {"type": code, "message": message}})

        def _client_ip(self) -> str:
            if gw.settings.trust_proxy:
                fwd = self.headers.get("X-Forwarded-For", "")
                if fwd:
                    return fwd.split(",")[0].strip()
            return self.client_address[0]

        def _body(self) -> dict | None:
            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = -1
            if size <= 0 or size > 1_000_000:
                self._error(413 if size > 0 else 400, "bad_request", "body missing or larger than 1 MB")
                return None
            try:
                data = json.loads(self.rfile.read(size))
            except ValueError:
                self._error(400, "bad_request", "body is not valid json")
                return None
            if not isinstance(data, dict):
                self._error(400, "bad_request", "body must be a json object")
                return None
            return data

        def _auth(self) -> sqlite3.Row | None:
            header = self.headers.get("Authorization", "")
            token = header[7:].strip() if header.lower().startswith("bearer ") else ""
            row = gw.store.lookup(token) if token else None
            if row is None:
                self._error(401, "invalid_token", "guest token missing or unknown")
                return None
            if row["disabled"]:
                self._error(403, "token_disabled", "this token was disabled")
                return None
            return row

        # ---- routes ----
        def do_GET(self) -> None:
            if self.path == "/healthz":
                self._send(200, {"ok": True, "upstream_configured": bool(gw.settings.upstream_url)})
            elif self.path == "/v1/models":
                names = gw.settings.models or ("default",)
                self._send(200, {"object": "list", "data": [{"id": m, "object": "model"} for m in names]})
            elif self.path == "/v1/quota":
                row = self._auth()
                if row:
                    self._send(200, {"remaining": gw.store.remaining(row), "used": row["used"], "total": row["quota_total"]})
            else:
                self._error(404, "not_found", "unknown path")

        def do_POST(self) -> None:
            if self.path == "/v1/chat/completions":
                self._chat()
            elif self.path == "/v1/guest":
                self._signup()
            else:
                self._error(404, "not_found", "unknown path")

        def _signup(self) -> None:
            s = gw.settings
            if not s.open_signup:
                return self._error(403, "signup_closed", "ask the owner for a guest token")
            if not gw.store.signup_slot(self._client_ip(), s.signups_per_ip_day):
                return self._error(429, "signup_limit", "too many guest tokens from this address today")
            token = gw.store.issue("guest", s.signup_quota, s.signup_daily)
            self._send(200, {"token": token, "quota": s.signup_quota, "daily_limit": s.signup_daily})

        def _chat(self) -> None:
            s = gw.settings
            row = self._auth()
            if row is None:
                return
            body = self._body()
            if body is None:
                return
            messages = body.get("messages")
            if not isinstance(messages, list) or not messages or not all(
                isinstance(m, dict) and isinstance(m.get("role"), str) and isinstance(m.get("content"), str)
                for m in messages
            ):
                return self._error(400, "bad_request", "messages must be a non-empty list of {role, content}")
            if sum(len(m["content"]) for m in messages) > 400_000:
                return self._error(413, "too_large", "prompt is too long")
            model = gw.resolve_model(str(body.get("model", "")))
            if model is None:
                return self._error(400, "unknown_model", f"allowed models: {list(s.models)}")
            left = gw.store.remaining(row)
            if left <= 0:
                return self._error(429, "quota_exceeded", "guest quota is used up, add your own provider in settings")
            if not s.upstream_url:
                return self._error(503, "no_upstream", "upstream is not configured")

            try:
                requested = int(body.get("max_tokens") or 1024)
            except (TypeError, ValueError):
                requested = 1024
            payload = {
                "model": model,
                "messages": [{"role": m["role"], "content": m["content"]} for m in messages],
                "max_tokens": max(1, min(requested, s.max_tokens_cap, left)),
                "temperature": body.get("temperature", 0.2),
                "stream": False,
            }
            if not gw.slots.acquire(timeout=30):
                return self._error(503, "busy", "gateway is busy, retry in a few seconds")
            started = time.monotonic()
            try:
                resp = httpx.post(
                    f"{s.upstream_url}/v1/chat/completions",
                    json=payload,
                    headers={"Authorization": f"Bearer {s.upstream_key}"} if s.upstream_key else {},
                    timeout=120,
                )
            except httpx.HTTPError as exc:
                log("upstream_unreachable", token=row["label"], error=str(exc)[:200])
                return self._error(502, "upstream_unreachable", "model provider did not answer")
            finally:
                gw.slots.release()
            ms = int((time.monotonic() - started) * 1000)
            if resp.status_code >= 400:
                # not charged; the upstream text can mention our key, so only the status leaves the box
                log("upstream_error", token=row["label"], status=resp.status_code, body=resp.text[:200])
                return self._error(502, "upstream_error", f"model provider answered http {resp.status_code}")
            try:
                data = resp.json()
                data["choices"][0]["message"]["content"]
            except (ValueError, KeyError, IndexError, TypeError):
                return self._error(502, "upstream_bad_shape", "model provider returned an unexpected answer")
            usage = data.get("usage") or {}
            prompt = int(usage.get("prompt_tokens") or sum(len(m["content"]) for m in messages) // 4)
            completion = int(usage.get("completion_tokens") or len(data["choices"][0]["message"]["content"]) // 4)
            gw.store.charge(row["id"], model, prompt, completion, resp.status_code, ms)
            log("chat", token=row["label"], model=model, prompt=prompt, completion=completion, ms=ms)
            self._send(200, data, {"X-Isocode-Remaining": str(max(left - prompt - completion, 0))})

    return Handler


def serve(settings: Settings) -> None:
    store = Store(settings.db_path)
    server = ThreadingHTTPServer((settings.host, settings.port), make_handler(Gateway(settings, store)))
    server.daemon_threads = True
    log("listening", host=settings.host, port=settings.port, upstream=settings.upstream_url or None)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="isocode_cloud")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve")
    issue = sub.add_parser("issue", help="print a new guest token")
    issue.add_argument("--label", required=True)
    issue.add_argument("--quota", type=int, default=200_000)
    issue.add_argument("--daily", type=int, default=0)
    sub.add_parser("usage")
    for name in ("disable", "enable"):
        sub.add_parser(name).add_argument("--label", required=True)
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    if args.cmd == "serve":
        serve(settings)
        return 0
    store = Store(settings.db_path)
    if args.cmd == "issue":
        print(store.issue(args.label, args.quota, args.daily))
    elif args.cmd == "usage":
        for r in store.report():
            print(f"{r['label']:<20} {r['used']:>10} / {r['quota_total']:<10} daily={r['daily_limit']} {'DISABLED' if r['disabled'] else ''}")
    else:
        print(store.set_disabled(args.label, args.cmd == "disable"), "token(s) updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
