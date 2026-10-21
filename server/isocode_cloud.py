"""isocode cloud: guest quota gateway in front of one upstream llm, openai-compatible.

one file, stdlib server + sqlite + httpx (already a core dependency), so the 1 vcpu / 2 GB vps
needs no new packages. the desktop app sees it as a normal `openai` provider, nothing in the core changes.

    python server/isocode_cloud.py issue --label demo --quota 2000000
    python server/isocode_cloud.py serve
    python server/isocode_cloud.py usage
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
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
CREATE TABLE IF NOT EXISTS ip_usage (ip TEXT NOT NULL, day TEXT NOT NULL, used INTEGER NOT NULL, PRIMARY KEY (ip, day));
CREATE TABLE IF NOT EXISTS global_usage (day TEXT PRIMARY KEY, used INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""

# columns added after the first release; ALTER keeps the live database working
MIGRATIONS = (
    "ALTER TABLE tokens ADD COLUMN kind TEXT NOT NULL DEFAULT 'issued'",   # 'guest' tokens share the ip and global pools
)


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
    guest_ip_daily: int = 1_000_000     # all guests behind one ip (a college nat) share this per day
    global_daily: int = 3_000_000       # all guests together per day, protects the upstream balance
    signups_per_ip_day: int = 30        # new devices per ip per day
    trust_proxy: bool = False           # read the client ip from x-forwarded-for (behind nginx only)
    admin_token: str = ""               # lets the release workflow upload updates; empty switches uploads off
    updates_dir: str = ""               # default: "updates" next to the database
    public_url: str = ""                # https://host/isocode/api, used to build download links for the updater
    max_update_mb: int = 300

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
            guest_ip_daily=int(env("ISOCODE_GUEST_IP_DAILY", cls.guest_ip_daily)),
            global_daily=int(env("ISOCODE_GLOBAL_DAILY", cls.global_daily)),
            signups_per_ip_day=int(env("ISOCODE_SIGNUPS_PER_IP_DAY", cls.signups_per_ip_day)),
            trust_proxy=env("ISOCODE_TRUST_PROXY", "0") == "1",
            admin_token=env("ISOCODE_ADMIN_TOKEN", ""),
            updates_dir=env("ISOCODE_UPDATES_DIR", ""),
            public_url=env("ISOCODE_PUBLIC_URL", "").rstrip("/"),
        )


DEVICE_ID = re.compile(r"[A-Za-z0-9-]{16,64}")
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
FETCH_ALLOWED = ("https://github.com/git-for-windows/git/releases/download/",)
PLATFORM = re.compile(r"(windows|darwin|linux)-(x86_64|aarch64|i686|armv7)")


def parse_version(text: str) -> tuple[tuple[int, int, int], tuple]:
    # semver with prerelease: 0.1.4-alpha < 0.1.4 ; numeric identifiers compare as numbers, the rest as text
    core, _, pre = text.strip().lstrip("v").partition("+")[0].partition("-")
    nums = [int(x) for x in core.split(".")[:3]]
    nums += [0] * (3 - len(nums))
    ids = tuple((0, int(i)) if i.isdigit() else (1, i) for i in pre.split(".")) if pre else ()
    return (nums[0], nums[1], nums[2]), ids


def is_newer(candidate: str, current: str) -> bool:
    try:
        (c_core, c_pre), (u_core, u_pre) = parse_version(candidate), parse_version(current)
    except ValueError:
        return False
    if c_core != u_core:
        return c_core > u_core
    if bool(c_pre) != bool(u_pre):
        return not c_pre          # a release is newer than its own prerelease
    return c_pre > u_pre


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _next_midnight() -> int:
    now = time.time()
    return int(now - now % 86400 + 86400)


class Store:
    # a connection per operation, wal mode, BEGIN IMMEDIATE around every write so threads cannot race the counters
    def __init__(self, path: str):
        self.path = path
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(SCHEMA)
            have = {r["name"] for r in c.execute("PRAGMA table_info(tokens)")}
            for stmt in MIGRATIONS:
                column = stmt.split("ADD COLUMN ")[1].split()[0]
                if column not in have:
                    c.execute(stmt)
            if not c.execute("SELECT 1 FROM meta WHERE k='secret'").fetchone():
                c.execute("INSERT INTO meta VALUES ('secret', ?)", (secrets.token_hex(32),))

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        # sqlite3's own context manager only commits; this one also closes, so no handle outlives the call
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    def issue(self, label: str, quota: int, daily: int = 0) -> str:
        token = "isc_" + secrets.token_urlsafe(24)
        with self._conn() as c:
            c.execute(
                "INSERT INTO tokens (id, label, quota_total, daily_limit, created_at) VALUES (?,?,?,?,?)",
                (_hash(token), label, quota, daily, int(time.time())),
            )
        return token

    def guest_token(self, device_id: str) -> str:
        # derived from the device id and a server secret: registering again returns the same token,
        # and the database still stores only its hash
        with self._conn() as c:
            secret = c.execute("SELECT v FROM meta WHERE k='secret'").fetchone()["v"]
        mac = hmac.new(secret.encode(), device_id.encode(), hashlib.sha256).digest()
        return "isc_" + base64.urlsafe_b64encode(mac)[:32].decode()

    def register_guest(self, device_id: str, quota: int, daily: int) -> tuple[str, bool]:
        # returns (token, created)
        token = self.guest_token(device_id)
        with self._conn() as c:
            created = c.execute(
                "INSERT OR IGNORE INTO tokens (id, label, quota_total, daily_limit, created_at, kind) VALUES (?,?,?,?,?,'guest')",
                (_hash(token), "guest:" + device_id[:8], quota, daily, int(time.time())),
            ).rowcount == 1
        return token, created

    def pool_left(self, ip: str, per_ip: int, global_cap: int) -> int:
        # what the ip and the whole service may still spend today on guests
        with self._conn() as c:
            mine = c.execute("SELECT used FROM ip_usage WHERE ip=? AND day=?", (ip, _today())).fetchone()
            total = c.execute("SELECT used FROM global_usage WHERE day=?", (_today(),)).fetchone()
        return max(min(per_ip - (mine["used"] if mine else 0), global_cap - (total["used"] if total else 0)), 0)

    def lookup(self, token: str) -> sqlite3.Row | None:
        with self._conn() as c:
            return c.execute("SELECT * FROM tokens WHERE id=?", (_hash(token),)).fetchone()

    @staticmethod
    def lifetime_left(row: sqlite3.Row) -> int:
        return max(row["quota_total"] - row["used"], 0)

    @staticmethod
    def day_left(row: sqlite3.Row) -> int | None:
        # None means the token has no daily cap
        if not row["daily_limit"]:
            return None
        day_used = row["day_used"] if row["day"] == _today() else 0
        return max(row["daily_limit"] - day_used, 0)

    @staticmethod
    def remaining(row: sqlite3.Row) -> int:
        # the smaller of lifetime budget and what is left today
        day = Store.day_left(row)
        left = Store.lifetime_left(row)
        return left if day is None else min(left, day)

    def charge(self, token_id: str, model: str, prompt: int, completion: int, status: int, ms: int, ip: str = "") -> None:
        total = prompt + completion
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT day, day_used FROM tokens WHERE id=?", (token_id,)).fetchone()
            day_used = row["day_used"] if row and row["day"] == _today() else 0
            c.execute(
                "UPDATE tokens SET used=used+?, day=?, day_used=? WHERE id=?",
                (total, _today(), day_used + total, token_id),
            )
            kind = c.execute("SELECT kind FROM tokens WHERE id=?", (token_id,)).fetchone()
            if kind and kind["kind"] == "guest":
                c.execute("INSERT INTO ip_usage VALUES (?,?,?) ON CONFLICT(ip, day) DO UPDATE SET used=used+?", (ip, _today(), total, total))
                c.execute("INSERT INTO global_usage VALUES (?,?) ON CONFLICT(day) DO UPDATE SET used=used+?", (_today(), total, total))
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
        base = settings.updates_dir or os.path.join(os.path.dirname(os.path.abspath(settings.db_path)), "updates")
        self.updates = base
        self.assets = os.path.join(os.path.dirname(base), "assets")   # static downloads for the app, e.g. portable git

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
        # a client that goes silent (a dropped relay hop) must not hold a thread and a half-written upload forever
        timeout = 120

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
            elif self.path.startswith("/v1/assets/files/"):
                self._serve_update_file(self.path[len("/v1/assets/files/"):], gw.assets)
            elif self.path.startswith("/v1/assets/"):
                self._asset_info(self.path[len("/v1/assets/"):])
            elif self.path.startswith("/v1/updates/files/"):
                self._serve_update_file(self.path[len("/v1/updates/files/"):])
            elif self.path.startswith("/v1/updates/"):
                self._update_check(self.path[len("/v1/updates/"):])
            elif self.path == "/v1/quota":
                row = self._auth()
                if row:
                    self._send(200, self._quota_view(row))
            else:
                self._error(404, "not_found", "unknown path")

        def do_PUT(self) -> None:
            path, _, query = self.path.partition("?")
            if path.startswith("/v1/admin/assets/files/"):
                self._admin_put_file(path[len("/v1/admin/assets/files/"):], gw.assets, query)
            elif path.startswith("/v1/admin/updates/files/") and query:
                self._admin_put_file(path[len("/v1/admin/updates/files/"):], None, query)
            elif self.path == "/v1/admin/assets/manifest":
                self._admin_put_assets_manifest()
            elif self.path.startswith("/v1/admin/updates/files/"):
                self._admin_put_file(self.path[len("/v1/admin/updates/files/"):])
            elif self.path == "/v1/admin/updates/manifest":
                self._admin_put_manifest()
            else:
                self._error(404, "not_found", "unknown path")

        # ---- auto-update: the app asks, the release workflow uploads ----
        def _manifest(self) -> dict | None:
            try:
                with open(os.path.join(gw.updates, "manifest.json"), encoding="utf-8") as fh:
                    data = json.load(fh)
                return data if isinstance(data, dict) else None
            except (OSError, ValueError):
                return None

        def _update_check(self, rest: str) -> None:
            # /v1/updates/<target>/<arch>/<current_version>; tauri wants 204 for "up to date", 200 + json for "newer exists"
            parts = rest.split("/")
            if len(parts) != 3:
                return self._error(404, "not_found", "expected /v1/updates/<target>/<arch>/<version>")
            platform = f"{parts[0]}-{parts[1]}"
            manifest = self._manifest()
            table = (manifest or {}).get("platforms")
            entry = table.get(platform) if isinstance(table, dict) and PLATFORM.fullmatch(platform) else None
            if not manifest or not entry or not is_newer(str(manifest.get("version", "")), parts[2]):
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            base = gw.settings.public_url or f"http://{self.headers.get('Host', '')}"
            self._send(200, {
                "version": manifest["version"], "notes": manifest.get("notes", ""), "pub_date": manifest.get("pub_date", ""),
                "url": f"{base}/v1/updates/files/{entry['file']}", "signature": entry["signature"],
            })

        def do_HEAD(self) -> None:
            # lets a checker confirm a download exists and has the right size without fetching it
            for prefix, base in (("/v1/assets/files/", gw.assets), ("/v1/updates/files/", gw.updates)):
                if self.path.startswith(prefix):
                    return self._serve_update_file(self.path[len(prefix):], base, head=True)
            self._error(404, "not_found", "unknown path")

        def _serve_update_file(self, name: str, base: str | None = None, head: bool = False) -> None:
            path = os.path.join(base or gw.updates, "files", name)
            if not FILE_NAME.fullmatch(name) or not os.path.isfile(path):
                return self._error(404, "not_found", "no such update file")
            size = os.path.getsize(path)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            if head:
                return
            with open(path, "rb") as fh:
                while chunk := fh.read(1 << 20):
                    self.wfile.write(chunk)

        def _admin_ok(self) -> bool:
            token = gw.settings.admin_token
            header = self.headers.get("Authorization", "")
            given = header[7:].strip() if header.lower().startswith("bearer ") else ""
            if not token or not hmac.compare_digest(given.encode(), token.encode()):
                self._error(403, "forbidden", "admin token missing or wrong")
                return False
            return True

        def _admin_put_chunk(self, name: str, base: str | None, query: str) -> None:
            # resumable upload for slow or flaky paths: PUT ...?offset=N&total=T with a chunk of at most 8 MB. the chunk must start
            # exactly where the file stands (else 409 and {"have": N}, the client resumes from there); the last chunk publishes it
            args = dict(p.partition("=")[::2] for p in query.split("&") if p)
            try:
                offset, total = int(args["offset"]), int(args["total"])
                length = int(self.headers.get("Content-Length", "-1"))
            except (KeyError, ValueError):
                return self._error(400, "bad_request", "need integer offset, total and Content-Length")
            if not (0 < total <= gw.settings.max_update_mb * 1_048_576 and 0 < length <= 8 * 1_048_576 and 0 <= offset <= total - length):
                return self._error(413, "too_large", "chunk outside the file or larger than 8 MB")
            folder = os.path.join(base or gw.updates, "files")
            os.makedirs(folder, exist_ok=True)
            part = os.path.join(folder, f".{name}.chunks")
            have = os.path.getsize(part) if os.path.isfile(part) else 0
            if offset == 0:
                have = 0
            if offset != have:
                return self._send(409, {"error": {"type": "offset_mismatch", "message": "resume from have"}, "have": have})
            data = self.rfile.read(length)
            if len(data) != length:
                return self._error(400, "bad_request", "body shorter than Content-Length")
            with open(part, "wb" if offset == 0 else "ab") as fh:
                fh.write(data)
            have = offset + length
            if have == total:
                os.replace(part, os.path.join(folder, name))
                log("update_file", name=name, bytes=total, chunked=True)
            self._send(200, {"ok": True, "have": have, "done": have == total})

        def _admin_put_file(self, name: str, base: str | None = None, query: str = "") -> None:
            if not self._admin_ok():
                return
            if query:
                if not FILE_NAME.fullmatch(name):
                    return self._error(400, "bad_request", "bad file name")
                return self._admin_put_chunk(name, base, query)
            if not FILE_NAME.fullmatch(name):
                return self._error(400, "bad_request", "bad file name")
            try:
                size = int(self.headers.get("Content-Length", "-1"))
            except ValueError:
                size = -1
            if size <= 0 or size > gw.settings.max_update_mb * 1_048_576:
                try:
                    if 0 < size <= 8 * 1_048_576:
                        self.rfile.read(size)
                except Exception:
                    pass
                return self._error(413, "too_large", f"Content-Length must be 1..{gw.settings.max_update_mb} MB")
            folder = os.path.join(base or gw.updates, "files")
            os.makedirs(folder, exist_ok=True)
            tmp = os.path.join(folder, f".{name}.part")
            left = size
            with open(tmp, "wb") as fh:
                while left > 0:
                    chunk = self.rfile.read(min(1 << 20, left))
                    if not chunk:
                        break
                    fh.write(chunk)
                    left -= len(chunk)
            if left:
                os.remove(tmp)
                return self._error(400, "bad_request", "body shorter than Content-Length")
            os.replace(tmp, os.path.join(folder, name))   # atomic: a download never sees half a file
            log("update_file", name=name, bytes=size)
            self._send(200, {"ok": True, "file": name, "bytes": size})

        def _admin_fetch_asset(self) -> None:
            # the gateway downloads a pinned file itself (its link to github is far faster than a push from a runner),
            # checks size and sha256 while streaming, and only then publishes it
            if not self._admin_ok():
                return
            body = self._body()
            if body is None:
                return
            url, name, want, size = body.get("url"), body.get("file"), body.get("sha256"), body.get("size")
            if not (isinstance(url, str) and url.startswith(FETCH_ALLOWED) and isinstance(name, str) and FILE_NAME.fullmatch(name)
                    and isinstance(want, str) and re.fullmatch(r"[0-9a-f]{64}", want)
                    and isinstance(size, int) and 0 < size <= gw.settings.max_update_mb * 1_048_576):
                return self._error(400, "bad_request", f"need url under {FETCH_ALLOWED[0]}, file, sha256, size")
            folder = os.path.join(gw.assets, "files")
            os.makedirs(folder, exist_ok=True)
            tmp = os.path.join(folder, f".{name}.fetch")
            digest, got = hashlib.sha256(), 0
            try:
                with httpx.stream("GET", url, follow_redirects=True, timeout=httpx.Timeout(30, read=60)) as resp, open(tmp, "wb") as fh:
                    if resp.status_code != 200:
                        raise ValueError(f"source answered http {resp.status_code}")
                    for chunk in resp.iter_bytes(1 << 20):
                        got += len(chunk)
                        if got > size:
                            raise ValueError("source is larger than the pinned size")
                        digest.update(chunk)
                        fh.write(chunk)
                if got != size or digest.hexdigest() != want:
                    raise ValueError(f"checksum mismatch: got {got} bytes, sha256 {digest.hexdigest()}")
            except (httpx.HTTPError, ValueError, OSError) as exc:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                log("asset_fetch_failed", name=name, error=str(exc)[:200])
                return self._error(502, "fetch_failed", str(exc)[:200])
            os.replace(tmp, os.path.join(folder, name))
            log("asset_fetched", name=name, bytes=got)
            self._send(200, {"ok": True, "file": name, "bytes": got})

        def _asset_info(self, rest: str) -> None:
            # /v1/assets/<tool>/<platform> -> where to download it, with the sha256 the client must verify
            parts = rest.split("/")
            try:
                with open(os.path.join(gw.assets, "manifest.json"), encoding="utf-8") as fh:
                    table = json.load(fh)
                entry = table[parts[0]][parts[1]] if len(parts) == 2 else None
                base = gw.settings.public_url or f"http://{self.headers.get('Host', '')}"
                self._send(200, {"version": entry["version"], "sha256": entry["sha256"], "size": entry["size"],
                                 "url": f"{base}/v1/assets/files/{entry['file']}"})
            except (OSError, ValueError, KeyError, TypeError):
                self._error(404, "not_found", "no such asset")

        def _admin_put_assets_manifest(self) -> None:
            if not self._admin_ok():
                return
            body = self._body()
            if body is None:
                return
            ok = bool(body) and all(
                isinstance(tool, dict) and tool and all(
                    PLATFORM.fullmatch(plat) and isinstance(e, dict) and FILE_NAME.fullmatch(str(e.get("file", "")))
                    and isinstance(e.get("version"), str) and re.fullmatch(r"[0-9a-f]{64}", str(e.get("sha256", "")))
                    and isinstance(e.get("size"), int) and os.path.isfile(os.path.join(gw.assets, "files", e["file"]))
                    for plat, e in tool.items())
                for tool in body.values()
            )
            if not ok:
                return self._error(400, "bad_manifest", "need {tool:{<os>-<arch>:{version,file,sha256,size}}} with uploaded files")
            os.makedirs(gw.assets, exist_ok=True)
            tmp = os.path.join(gw.assets, ".manifest.part")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(body, fh)
            os.replace(tmp, os.path.join(gw.assets, "manifest.json"))
            log("assets_manifest", tools=sorted(body))
            self._send(200, {"ok": True})

        def _admin_put_manifest(self) -> None:
            if not self._admin_ok():
                return
            body = self._body()
            if body is None:
                return
            platforms = body.get("platforms")
            ok = isinstance(body.get("version"), str) and isinstance(platforms, dict) and platforms and all(
                PLATFORM.fullmatch(k) and isinstance(v, dict) and FILE_NAME.fullmatch(str(v.get("file", "")))
                and isinstance(v.get("signature"), str) and v["signature"]
                and os.path.isfile(os.path.join(gw.updates, "files", v["file"]))   # manifest goes last: files must exist
                for k, v in platforms.items()
            )
            if not ok:
                return self._error(400, "bad_manifest", "need version, platforms{<os>-<arch>:{file,signature}} with uploaded files")
            os.makedirs(gw.updates, exist_ok=True)
            tmp = os.path.join(gw.updates, ".manifest.part")
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(body, fh, ensure_ascii=False)
            os.replace(tmp, os.path.join(gw.updates, "manifest.json"))
            log("update_manifest", version=body["version"], platforms=sorted(platforms))
            self._send(200, {"ok": True, "version": body["version"]})

        def do_POST(self) -> None:
            if self.path == "/v1/chat/completions":
                self._chat()
            elif self.path == "/v1/guest":
                self._signup()
            elif self.path == "/v1/admin/assets/fetch":
                self._admin_fetch_asset()
            else:
                self._error(404, "not_found", "unknown path")

        def _pool_left(self, row: sqlite3.Row) -> int | None:
            # only guest tokens share the per-ip and global daily pools; tokens issued by hand do not
            if row["kind"] != "guest":
                return None
            s = gw.settings
            return gw.store.pool_left(self._client_ip(), s.guest_ip_daily, s.global_daily)

        def _quota_view(self, row: sqlite3.Row) -> dict:
            pool = self._pool_left(row)
            lifetime = gw.store.lifetime_left(row)
            day = gw.store.day_left(row)
            left = gw.store.remaining(row)
            if pool is not None:
                left = min(left, pool)
            if lifetime <= 0:
                state = "exhausted"
            elif left <= 0:
                state = "day_exhausted" if (day == 0 or pool == 0) else "exhausted"
            else:
                state = "ok"
            return {
                "state": state, "remaining": left, "used": row["used"], "total": row["quota_total"],
                "day_remaining": day, "resets_at": _next_midnight(), "kind": row["kind"],
            }

        def _signup(self) -> None:
            s = gw.settings
            if not s.open_signup:
                return self._error(403, "signup_closed", "guest mode is switched off on this service")
            body = self._body()
            if body is None:
                return
            device_id = body.get("device_id")
            if not isinstance(device_id, str) or not DEVICE_ID.fullmatch(device_id):
                return self._error(400, "bad_request", "device_id must be 16-64 chars of [A-Za-z0-9-]")
            existing = gw.store.lookup(gw.store.guest_token(device_id))
            if existing is None:
                if not gw.store.signup_slot(self._client_ip(), s.signups_per_ip_day):
                    return self._error(429, "signup_limit", "too many new devices from this address today")
                gw.store.register_guest(device_id, s.signup_quota, s.signup_daily)
                existing = gw.store.lookup(gw.store.guest_token(device_id))
            log("guest", device=device_id[:8], ip=self._client_ip(), new=existing["used"] == 0)
            self._send(200, {"token": gw.store.guest_token(device_id), **self._quota_view(existing)})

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
            view = self._quota_view(row)
            left = view["remaining"]
            if left <= 0:
                code = "quota_day_exceeded" if view["state"] == "day_exhausted" else "quota_exceeded"
                return self._error(429, code, f"guest quota is used up (state {view['state']}), resets_at {view['resets_at']}")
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
            gw.store.charge(row["id"], model, prompt, completion, resp.status_code, ms, self._client_ip())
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
