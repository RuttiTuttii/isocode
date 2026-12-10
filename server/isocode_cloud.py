"""isocode cloud: guest quota gateway in front of one upstream llm, openai-compatible.

one file, stdlib server + sqlite + httpx (already a core dependency), so the 1 vcpu / 2 GB vps
needs no new packages. the desktop app sees it as a normal `openai` provider, nothing in the core changes.

    python server/isocode_cloud.py issue --label demo --quota 2000000
    python server/isocode_cloud.py serve
    python server/isocode_cloud.py usage
    python server/isocode_cloud.py create-admin --login root_ops < password.txt
"""

from __future__ import annotations

import argparse
import base64
import functools
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
import unicodedata
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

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
CREATE TABLE IF NOT EXISTS users (
    id          TEXT PRIMARY KEY,           -- uuid4 hex
    login       TEXT UNIQUE NOT NULL,       -- normalised: nfkc, lower case, stripped
    pw_hash     TEXT NOT NULL,              -- scrypt$n$r$p$salt$hash, see hash_password
    role        TEXT NOT NULL CHECK (role IN ('user','admin')),
    disabled    INTEGER NOT NULL DEFAULT 0,
    must_change INTEGER NOT NULL DEFAULT 0, -- set by an admin reset, cleared by the user's own password change
    created_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id          TEXT PRIMARY KEY,           -- sha256 of the session token
    user_id     TEXT NOT NULL REFERENCES users(id),
    created_at  INTEGER NOT NULL,
    expires_at  INTEGER NOT NULL,
    last_ip     TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS login_attempts (ip TEXT NOT NULL, login TEXT NOT NULL, ts INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tickets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL CHECK (kind IN ('bug','password_reset','question')),
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','in_progress','closed')),
    user_id     TEXT NOT NULL DEFAULT '',   -- account id, empty for an anonymous reset that matched no account
    login       TEXT NOT NULL DEFAULT '',   -- normalised login the person typed, or the account's login
    title       TEXT NOT NULL,
    body        TEXT NOT NULL,
    contact     TEXT NOT NULL DEFAULT '',
    meta        TEXT NOT NULL DEFAULT '{}', -- json object as text
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL,
    closed_by   TEXT NOT NULL DEFAULT ''    -- admin id that closed it, cleared on reopen
);
CREATE TABLE IF NOT EXISTS ticket_comments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id   INTEGER NOT NULL REFERENCES tickets(id),
    author      TEXT NOT NULL,              -- user id of the writer, an admin or the owner
    is_admin    INTEGER NOT NULL,
    body        TEXT NOT NULL,
    created_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS ticket_hits (ip TEXT NOT NULL, ts INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS tickets_user ON tickets(user_id);
CREATE INDEX IF NOT EXISTS ticket_comments_ticket ON ticket_comments(ticket_id);
"""

# columns added after the first release; ALTER keeps the live database working
MIGRATIONS = (
    "ALTER TABLE tokens ADD COLUMN kind TEXT NOT NULL DEFAULT 'issued'",   # 'guest' tokens share the ip and global pools
    "ALTER TABLE tokens ADD COLUMN user_id TEXT NOT NULL DEFAULT ''",      # the account a 'user' gateway token belongs to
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
    user_quota: int = 2_000_000         # lifetime budget of a registered user's gateway token
    user_daily: int = 500_000           # its daily cap; admins have no limit
    model_multipliers: str = ""         # "model=0.1,other=0.5": overrides what the upstream catalog says about cost
    catalog_ttl: int = 600              # seconds the upstream model catalog is trusted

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
            model_multipliers=env("ISOCODE_MODEL_MULTIPLIERS", ""),
            catalog_ttl=int(env("ISOCODE_CATALOG_TTL", cls.catalog_ttl)),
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
            user_quota=int(env("ISOCODE_USER_QUOTA", cls.user_quota)),
            user_daily=int(env("ISOCODE_USER_DAILY", cls.user_daily)),
        )


DEVICE_ID = re.compile(r"[A-Za-z0-9-]{16,64}")
FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")

# the admin page: three static files next to this script (server/web/admin), served only under these names.
# the policy forbids inline scripts and styles, so a stored or injected string cannot run code in an admin session
ADMIN_PAGE_FILES = {
    "index.html": "text/html; charset=utf-8",
    "admin.css": "text/css; charset=utf-8",
    "admin.js": "application/javascript; charset=utf-8",
}
ADMIN_PAGE_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; "
                  "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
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


ROLES = ("user", "admin")
ADMIN_QUOTA = 10**15                 # "no limit": a budget no run reaches, with no daily cap
SESSION_TTL = 30 * 86400
LOGIN_WINDOW = 15 * 60
LOGIN_PAIR_MAX = 5                   # failed logins per (login, ip) in the window
LOGIN_IP_MAX = 30                    # failed logins per ip in the window, whatever the login
AUTH_BODY_MAX = 4096                 # bytes for /v1/auth/*; the admin account calls are small too
LOGIN_NAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,31}")
RESERVED_LOGINS = frozenset({"admin", "root", "support", "system", "isocode"})   # not registrable over http
COMMON_PASSWORDS = frozenset({
    "1234567890", "0123456789", "0987654321", "1111111111", "aaaaaaaaaa", "password12",
    "password123", "password1234", "qwertyuiop", "qwerty1234", "iloveyou12", "letmein123", "administrator",
})
ERROR_STATUS = {
    "bad_request": 400, "bad_login": 400, "weak_password": 400, "invalid_credentials": 401,
    "unauthorized": 401, "forbidden": 403, "must_change_password": 403, "not_found": 404,
    "login_taken": 409, "conflict": 409, "too_large": 413, "locked": 429, "rate_limited": 429,
}
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 3
HASH_SLOTS = threading.BoundedSemaphore(2)   # two scrypt runs at once, each holds about 32 MB
TICKET_KINDS = ("bug", "password_reset", "question")
TICKET_STATUSES = ("open", "in_progress", "closed")
TICKET_WINDOW = 60 * 60              # the ip budget is counted over an hour
TICKET_IP_MAX = 5                    # anonymous tickets per ip per window; signed-in posts are not counted here
TICKET_OPEN_MAX = 20                 # not closed tickets per signed-in user
TICKET_BODY_MAX = 64 * 1024          # raw post size; the field limits are checked after the parse
TICKET_ID = re.compile(r"[0-9]{1,18}")


class AccountError(ValueError):
    # a ValueError that also carries the api code, so the handler maps it without parsing the text
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def normalize_login(raw: str) -> str:
    # nfkc first, so fullwidth lookalikes fold into the ascii name
    return unicodedata.normalize("NFKC", raw).strip().lower()


def check_login(raw: str) -> str:
    login = normalize_login(raw)
    if not LOGIN_NAME.fullmatch(login):
        raise AccountError("bad_login", "login is 3 to 32 chars of a-z, 0-9, _ . - and starts with a letter or digit")
    return login


def check_password(password: str, login: str) -> None:
    if not 10 <= len(password) <= 128:
        raise AccountError("weak_password", "password must be 10 to 128 characters")
    if password.lower() == login or password.lower() in COMMON_PASSWORDS:
        raise AccountError("weak_password", "password is too common or equals the login")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    # surrogatepass keeps a lone surrogate from json from crashing the hash; maxmem is set above the 32 MB default
    with HASH_SLOTS:
        return hashlib.scrypt(password.encode("utf-8", "surrogatepass"), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=64 << 20)


def hash_password(password: str) -> str:
    # the params travel with the hash, so they can be raised later without breaking old accounts
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        alg, n, r, p, salt, want = stored.split("$")
        if alg != "scrypt":
            return False
        digest = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
        return hmac.compare_digest(digest, base64.b64decode(want))
    except ValueError:
        return False


@functools.cache
def _dummy_hash() -> str:
    # an unknown login is checked against this, so it costs as much as a real account
    return hash_password(secrets.token_urlsafe(24))


class Store:
    # a connection per operation, wal mode, BEGIN IMMEDIATE around every write so threads cannot race the counters
    def __init__(self, path: str, settings: Settings | None = None):
        self.path = path
        # role quotas come from the same env the server reads, unless the caller hands in its own settings
        self.settings = settings or Settings.from_env()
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

    def _derive(self, message: str) -> str:
        # gateway token from a server secret and a message: the same message gives the same token,
        # and the database still stores only its hash
        with self._conn() as c:
            secret = c.execute("SELECT v FROM meta WHERE k='secret'").fetchone()["v"]
        mac = hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest()
        return "isc_" + base64.urlsafe_b64encode(mac)[:32].decode()

    def guest_token(self, device_id: str) -> str:
        # registering again returns the same token
        return self._derive(device_id)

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

    def charge(
        self, token_id: str, model: str, prompt: int, completion: int, status: int, ms: int, ip: str = "", weight: float = 1.0,
    ) -> None:
        # the budget pays for tokens times the model's multiplier (rounded up, at least 1 for a real answer);
        # usage_log keeps the raw counts
        total = max(math.ceil((prompt + completion) * weight), 1) if prompt + completion else 0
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

    # ---- accounts ----
    def role_quota(self, role: str) -> tuple[int, int]:
        # (lifetime budget, daily cap): admin is unlimited, same shape as any other token
        if role == "admin":
            return ADMIN_QUOTA, 0
        return self.settings.user_quota, self.settings.user_daily

    def user_token(self, user_id: str) -> str:
        # the gateway token of an account; derived from the id, so it survives logins and resets
        return self._derive("user:" + user_id)

    def create_user(self, login: str, password: str, role: str = "user") -> str:
        # same rules as register; the account and its gateway token row go in one transaction
        if role not in ROLES:
            raise AccountError("bad_request", f"unknown role {role!r}")
        login = check_login(login)
        check_password(password, login)
        uid = uuid.uuid4().hex
        token = self.user_token(uid)
        pw_hash = hash_password(password)           # slow, so it runs before the write lock is taken
        quota, daily = self.role_quota(role)
        now = int(time.time())
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            # a raise below leaves the transaction open; closing the connection rolls it back
            if c.execute("SELECT 1 FROM users WHERE login=?", (login,)).fetchone():
                raise AccountError("login_taken", "login is already registered")
            c.execute("INSERT INTO users (id, login, pw_hash, role, created_at) VALUES (?,?,?,?,?)",
                      (uid, login, pw_hash, role, now))
            c.execute(
                "INSERT INTO tokens (id, label, quota_total, daily_limit, created_at, kind, user_id) "
                "VALUES (?,?,?,?,?,'user',?)",
                (_hash(token), "user:" + uid[:8], quota, daily, now, uid),
            )
            c.execute("COMMIT")
        return uid

    def ensure_admin(self, login: str, password: str) -> str:
        # cli only: a new login becomes an admin; an existing one gets the password and the role, and is unblocked
        login = check_login(login)
        row = self.user_by_login(login)
        if row is None:
            return self.create_user(login, password, "admin")
        self.set_password(row["id"], password)
        self.set_role(row["id"], "admin")
        self.set_user_disabled(row["id"], False)
        return row["id"]

    def user_by_login(self, login: str) -> sqlite3.Row | None:
        with self._conn() as c:
            return c.execute("SELECT * FROM users WHERE login=?", (login,)).fetchone()

    def user_token_row(self, user_id: str) -> sqlite3.Row | None:
        with self._conn() as c:
            return c.execute("SELECT * FROM tokens WHERE user_id=? AND kind='user'", (user_id,)).fetchone()

    def new_session(self, user_id: str, ip: str) -> str:
        # isu_ token; only its sha256 is stored, and the expiry is fixed at issue
        token = "isu_" + secrets.token_urlsafe(32)
        now = int(time.time())
        with self._conn() as c:
            c.execute("INSERT INTO sessions (id, user_id, created_at, expires_at, last_ip) VALUES (?,?,?,?,?)",
                      (_hash(token), user_id, now, now + SESSION_TTL, ip))
        return token

    def session(self, token: str, ip: str) -> sqlite3.Row | None:
        # the role and the block flags are read on every request, so a change takes effect at once
        now = int(time.time())
        with self._conn() as c:
            c.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
            row = c.execute(
                "SELECT s.id AS sid, s.user_id, u.login, u.pw_hash, u.role, u.disabled, u.must_change "
                "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.id=?",
                (_hash(token),),
            ).fetchone()
            if row:
                c.execute("UPDATE sessions SET last_ip=? WHERE id=?", (ip, row["sid"]))
        return row

    def end_session(self, sid: str) -> None:
        with self._conn() as c:
            c.execute("DELETE FROM sessions WHERE id=?", (sid,))

    def login_attempt(self, ip: str, login: str) -> tuple[str, int] | None:
        # counts the try before the password is checked, inside one write transaction, so parallel tries cannot
        # slip past the limit; returns (code, retry_after) when refused, and then nothing is recorded
        now = int(time.time())
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("DELETE FROM login_attempts WHERE ts<=?", (now - LOGIN_WINDOW,))
            pair = c.execute("SELECT COUNT(*) AS n, MAX(ts) AS last FROM login_attempts WHERE ip=? AND login=?",
                             (ip, login)).fetchone()
            whole = c.execute("SELECT COUNT(*) AS n, MAX(ts) AS last FROM login_attempts WHERE ip=?", (ip,)).fetchone()
            refused = None
            if pair["n"] >= LOGIN_PAIR_MAX:
                refused = ("locked", pair["last"] + LOGIN_WINDOW - now)
            elif whole["n"] >= LOGIN_IP_MAX:
                refused = ("rate_limited", whole["last"] + LOGIN_WINDOW - now)
            else:
                c.execute("INSERT INTO login_attempts VALUES (?,?,?)", (ip, login, now))
            c.execute("COMMIT")
        return refused

    def login_clear(self, ip: str, login: str) -> None:
        # a good login wipes the counter of its pair
        with self._conn() as c:
            c.execute("DELETE FROM login_attempts WHERE ip=? AND login=?", (ip, login))

    def set_password(self, user_id: str, password: str, keep: str | None = None) -> None:
        # a password change clears must_change and ends the other sessions; keep is the one that made the change
        with self._conn() as c:
            row = c.execute("SELECT login FROM users WHERE id=?", (user_id,)).fetchone()
        if row is None:
            raise AccountError("not_found", "no such user")
        check_password(password, row["login"])
        pw_hash = hash_password(password)
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            c.execute("UPDATE users SET pw_hash=?, must_change=0 WHERE id=?", (pw_hash, user_id))
            c.execute("DELETE FROM sessions WHERE user_id=? AND id<>?", (user_id, keep or ""))
            c.execute("COMMIT")

    def reset_password(self, user_id: str) -> str:
        # one-time temp password, 16 url-safe chars (12 random bytes); shown to the admin once, must change at next use
        temp = secrets.token_urlsafe(12)
        pw_hash = hash_password(temp)
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("UPDATE users SET pw_hash=?, must_change=1 WHERE id=?", (pw_hash, user_id)).rowcount != 1:
                raise AccountError("not_found", "no such user")
            c.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            c.execute("COMMIT")
        return temp

    def set_role(self, user_id: str, role: str) -> None:
        if role not in ROLES:
            raise AccountError("bad_request", f"unknown role {role!r}")
        quota, daily = self.role_quota(role)
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT role FROM users WHERE id=?", (user_id,)).fetchone()
            if row is None:
                raise AccountError("not_found", "no such user")
            if row["role"] == "admin" and role == "user":
                # count and update share the write lock, so two demotions cannot leave no admin
                if c.execute("SELECT COUNT(*) FROM users WHERE role='admin'").fetchone()[0] <= 1:
                    raise AccountError("forbidden", "the last admin cannot be demoted")
                c.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            c.execute("UPDATE users SET role=? WHERE id=?", (role, user_id))
            c.execute("UPDATE tokens SET quota_total=?, daily_limit=? WHERE user_id=? AND kind='user'",
                      (quota, daily, user_id))
            c.execute("COMMIT")

    def set_user_disabled(self, user_id: str, disabled: bool) -> None:
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("UPDATE users SET disabled=? WHERE id=?", (int(disabled), user_id)).rowcount != 1:
                raise AccountError("not_found", "no such user")
            c.execute("UPDATE tokens SET disabled=? WHERE user_id=? AND kind='user'", (int(disabled), user_id))
            if disabled:
                c.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            c.execute("COMMIT")

    def users(self) -> list[dict]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT id, login, role, disabled, must_change, created_at FROM users ORDER BY created_at"
            ).fetchall()
        return [{"id": r["id"], "login": r["login"], "role": r["role"], "disabled": bool(r["disabled"]),
                 "must_change": bool(r["must_change"]), "created_at": r["created_at"]} for r in rows]

    # ---- tickets ----
    @staticmethod
    def _insert_ticket(c: sqlite3.Connection, fields: dict, now: int) -> int:
        # caller owns the transaction
        return c.execute(
            "INSERT INTO tickets (kind, status, user_id, login, title, body, contact, meta, created_at, updated_at) "
            "VALUES (:kind,'open',:user_id,:login,:title,:body,:contact,:meta,:now,:now)",
            {**fields, "now": now},
        ).lastrowid

    def create_anonymous_ticket(self, ip: str, fields: dict | None) -> int | None:
        # the ip hour budget and the insert in one write transaction, so parallel posts cannot slip past it.
        # fields None is a malformed login that stores nothing; it still uses the budget, so a 429 never depends on the login
        now = int(time.time())
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            # a raise below rolls back on close, so a refused post does not use up the budget
            c.execute("DELETE FROM ticket_hits WHERE ts<=?", (now - TICKET_WINDOW,))
            if c.execute("SELECT COUNT(*) FROM ticket_hits WHERE ip=?", (ip,)).fetchone()[0] >= TICKET_IP_MAX:
                raise AccountError("rate_limited", "too many tickets from this address, try again later")
            c.execute("INSERT INTO ticket_hits VALUES (?,?)", (ip, now))
            ticket_id = None if fields is None else self._insert_ticket(c, fields, now)
            c.execute("COMMIT")
            return ticket_id

    def create_user_ticket(self, user_id: str, fields: dict) -> int:
        # signed-in posts: only the open cap, the ip budget and ticket_hits are not touched
        now = int(time.time())
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            if c.execute(
                "SELECT COUNT(*) FROM tickets WHERE user_id=? AND status<>'closed'", (user_id,)
            ).fetchone()[0] >= TICKET_OPEN_MAX:
                raise AccountError("rate_limited", "too many open tickets, wait for an answer first")
            ticket_id = self._insert_ticket(c, fields, now)
            c.execute("COMMIT")
            return ticket_id

    def ticket(self, ticket_id: int, owner: str | None = None) -> sqlite3.Row | None:
        # owner None is the admin view; for a user a foreign id matches nothing, the same as a missing one
        with self._conn() as c:
            if owner is None:
                return c.execute("SELECT * FROM tickets WHERE id=?", (ticket_id,)).fetchone()
            return c.execute("SELECT * FROM tickets WHERE id=? AND user_id=?", (ticket_id, owner)).fetchone()

    def tickets_of(self, owner: str) -> list[sqlite3.Row]:
        with self._conn() as c:
            return c.execute("SELECT * FROM tickets WHERE user_id=? ORDER BY id DESC", (owner,)).fetchall()

    def ticket_page(self, status: str | None, kind: str | None, limit: int, offset: int) -> list[sqlite3.Row]:
        # the handler allow-lists the filters, the values still go in as parameters
        where, args = [], []
        if status is not None:
            where.append("status=?")
            args.append(status)
        if kind is not None:
            where.append("kind=?")
            args.append(kind)
        sql = "SELECT * FROM tickets" + (" WHERE " + " AND ".join(where) if where else "")
        with self._conn() as c:
            return c.execute(sql + " ORDER BY id DESC LIMIT ? OFFSET ?", (*args, limit, offset)).fetchall()

    def ticket_counts(self) -> dict[str, int]:
        # counted over the whole table, so the numbers do not follow the list filters
        counts = dict.fromkeys(TICKET_STATUSES, 0)
        with self._conn() as c:
            for row in c.execute("SELECT status, COUNT(*) AS n FROM tickets GROUP BY status"):
                counts[row["status"]] = row["n"]
        return counts

    def ticket_comments(self, ticket_id: int) -> list[sqlite3.Row]:
        with self._conn() as c:
            return c.execute("SELECT * FROM ticket_comments WHERE ticket_id=? ORDER BY id", (ticket_id,)).fetchall()

    def add_comment(self, ticket_id: int, author: str, body: str, owner: str | None = None) -> sqlite3.Row:
        # owner None is an admin reply, allowed on any ticket; a user needs an own ticket that is not closed
        now = int(time.time())
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT status, user_id FROM tickets WHERE id=?", (ticket_id,)).fetchone()
            if row is None or (owner is not None and row["user_id"] != owner):
                raise AccountError("not_found", "no such ticket")
            if owner is not None and row["status"] == "closed":
                raise AccountError("conflict", "the ticket is closed")
            cid = c.execute(
                "INSERT INTO ticket_comments (ticket_id, author, is_admin, body, created_at) VALUES (?,?,?,?,?)",
                (ticket_id, author, int(owner is None), body, now),
            ).lastrowid
            c.execute("UPDATE tickets SET updated_at=? WHERE id=?", (now, ticket_id))
            comment = c.execute("SELECT * FROM ticket_comments WHERE id=?", (cid,)).fetchone()
            c.execute("COMMIT")
            return comment

    def set_ticket_status(self, ticket_id: int, status: str, actor: str) -> None:
        # closing records the admin who did it, reopening clears that; every change moves updated_at
        now = int(time.time())
        with self._conn() as c:
            c.execute("BEGIN IMMEDIATE")
            changed = c.execute(
                "UPDATE tickets SET status=?, closed_by=?, updated_at=? WHERE id=?",
                (status, actor if status == "closed" else "", now, ticket_id),
            ).rowcount
            if changed != 1:
                raise AccountError("not_found", "no such ticket")
            c.execute("COMMIT")


def _ticket_json(row: sqlite3.Row, admin: bool, comments: list[sqlite3.Row] | None = None) -> dict:
    # user views leave out closed_by, the id of the admin who closed the ticket
    out = {
        "id": row["id"], "kind": row["kind"], "status": row["status"], "login": row["login"],
        "user_id": row["user_id"], "title": row["title"], "body": row["body"], "contact": row["contact"],
        "meta": json.loads(row["meta"]), "created_at": row["created_at"], "updated_at": row["updated_at"],
    }
    if admin:
        out["closed_by"] = row["closed_by"]
    if comments is not None:
        out["comments"] = [_comment_json(c, admin) for c in comments]
    return out


def _comment_json(row: sqlite3.Row, admin: bool) -> dict:
    # an admin reply reads as "support" to the owner, so the admin's account id stays inside the panel
    author = row["author"] if admin or not row["is_admin"] else "support"
    return {"id": row["id"], "author": author, "is_admin": bool(row["is_admin"]),
            "body": row["body"], "created_at": row["created_at"]}


def _comment_body(raw: object) -> str | None:
    # comments keep their text as written; only an empty or oversized one is refused
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 2000:
        return None
    return raw


def log(event: str, **fields: object) -> None:
    # one json line per event, grep-able on the vps and parseable later
    print(json.dumps({"ts": int(time.time()), "event": event, **fields}, ensure_ascii=False), file=sys.stderr, flush=True)


def _positive_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def parse_multipliers(text: str) -> dict[str, float]:
    # "a=0.1,b=0.5" -> {"a": 0.1, "b": 0.5}; malformed pieces are skipped, a bad number never reaches the budget
    out: dict[str, float] = {}
    for piece in text.split(","):
        name, _, raw = piece.partition("=")
        try:
            value = float(raw)
        except ValueError:
            continue
        if name.strip() and math.isfinite(value) and 0 < value <= 100:
            out[name.strip()] = value
    return out


class ModelCatalog:
    """what the upstream says about its models: context window, cost multiplier, reasoning levels.

    asked lazily and cached for `catalog_ttl` seconds; when the upstream does not answer, the last good copy keeps
    serving and the next try waits a minute. no catalog at all means multiplier 1 and no window, the old behaviour."""

    RETRY_S = 60

    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = threading.Lock()
        self._items: dict[str, dict] = {}
        self._fresh_until = 0.0

    def _fetch(self) -> dict[str, dict] | None:
        s = self.settings
        if not s.upstream_url:
            return None
        headers = {"Authorization": f"Bearer {s.upstream_key}"} if s.upstream_key else {}
        try:
            resp = httpx.get(f"{s.upstream_url}/v1/models", headers=headers, timeout=5)
            data = resp.json()
        except (httpx.HTTPError, ValueError):
            return None
        if resp.status_code >= 400 or not isinstance(data, dict):
            return None
        levels: dict[str, list[str]] = {}
        for item in data.get("models") if isinstance(data.get("models"), list) else []:
            # some catalogs list the supported reasoning levels per slug next to the openai-style list
            if isinstance(item, dict) and isinstance(item.get("slug"), str) and isinstance(item.get("supported_reasoning_levels"), list):
                levels[item["slug"]] = [
                    x["effort"] for x in item["supported_reasoning_levels"]
                    if isinstance(x, dict) and isinstance(x.get("effort"), str)
                ]
        out: dict[str, dict] = {}
        for item in data.get("data") if isinstance(data.get("data"), list) else []:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                continue
            mult = item.get("multiplier")
            if mult is None:
                mult = item.get("cost_multiplier")
            out[item["id"]] = {
                "context_length": next(
                    (v for v in map(_positive_int, (item.get("context_window"), item.get("context_length"), item.get("max_input_tokens"))) if v),
                    None,
                ),
                "max_output_tokens": _positive_int(item.get("max_output_tokens")),
                "multiplier": float(mult) if isinstance(mult, (int, float)) and not isinstance(mult, bool) and math.isfinite(mult) and mult > 0 else None,
                "supports_reasoning": item.get("supports_reasoning") is True,
                "reasoning_efforts": levels.get(item["id"], []),
            }
        return out

    def _items_now(self) -> dict[str, dict]:
        now = time.monotonic()
        with self._lock:
            if now < self._fresh_until:
                return self._items
            fetched = self._fetch()
            if fetched is not None:
                self._items = fetched
                self._fresh_until = now + self.settings.catalog_ttl
            else:
                self._fresh_until = now + self.RETRY_S
            return self._items

    def info(self, model: str) -> dict:
        # exact id first, then a catalog id that starts with "<model>-" (the gateway says deepseek-v4.1-flash, the catalog
        # says deepseek-v4.1-flash-1017); the owner's override wins over the catalog's multiplier
        items = self._items_now()
        meta = items.get(model)
        if meta is None:
            near = sorted(k for k in items if k.startswith(model + "-"))
            meta = items.get(near[0]) if near else None
        meta = dict(meta or {})
        override = parse_multipliers(self.settings.model_multipliers).get(model)
        meta["multiplier"] = override or meta.get("multiplier") or 1.0
        return meta

    def multiplier(self, model: str) -> float:
        return self.info(model)["multiplier"]


class Gateway:
    def __init__(self, settings: Settings, store: Store):
        self.settings = settings
        self.store = store
        store.settings = settings   # role quotas must come from the settings this gateway serves with
        self.slots = threading.BoundedSemaphore(settings.concurrency)
        self.catalog = ModelCatalog(settings)
        base = settings.updates_dir or os.path.join(os.path.dirname(os.path.abspath(settings.db_path)), "updates")
        self.updates = base
        self.assets = os.path.join(os.path.dirname(base), "assets")   # static downloads for the app, e.g. portable git
        self.web_admin = os.environ.get("ISOCODE_WEB_ADMIN") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "web", "admin")

    def resolve_model(self, requested: str) -> str | None:
        allowed = self.settings.models
        if not allowed:
            return requested or "default"
        if requested in ("", "default"):
            return allowed[0]
        # a model the owner removed from the list falls back to the default one: clients that saved the old
        # name keep working instead of getting 400 after every change of ISOCODE_MODELS
        return requested if requested in allowed else allowed[0]


CHAT_ROLES = ("system", "user", "assistant", "tool")
MAX_TOOLS = 64
MAX_TOOLS_BYTES = 200_000


def _message_size(m: dict) -> int:
    # characters a message costs: its text plus the tool calls it carries
    return len(m.get("content") or "") + (len(json.dumps(m["tool_calls"])) if m.get("tool_calls") else 0)


def _clean_messages(messages: object) -> list[dict] | None:
    """Keep only what the core sends: text, assistant tool calls, tool results by id. None means a bad body."""
    if not isinstance(messages, list) or not messages:
        return None
    out: list[dict] = []
    for m in messages:
        if not isinstance(m, dict) or m.get("role") not in CHAT_ROLES:
            return None
        role, content = m["role"], m.get("content")
        if role == "assistant" and m.get("tool_calls"):
            calls = m["tool_calls"]
            if not isinstance(calls, list) or not all(isinstance(c, dict) for c in calls):
                return None
            if content is not None and not isinstance(content, str):
                return None
            out.append({"role": role, "content": content, "tool_calls": calls})
        elif role == "tool":
            if not isinstance(content, str) or not isinstance(m.get("tool_call_id"), str):
                return None
            out.append({"role": role, "tool_call_id": m["tool_call_id"], "content": content})
        else:
            if not isinstance(content, str):
                return None
            out.append({"role": role, "content": content})
    return out


def _clean_tools(tools: object) -> list[dict] | None:
    """Function schemas for native tool calls. Absent or empty is fine and means a plain chat, None is a bad body."""
    if tools in (None, []):
        return []
    if not isinstance(tools, list) or len(tools) > MAX_TOOLS or len(json.dumps(tools)) > MAX_TOOLS_BYTES:
        return None
    for t in tools:
        fn = t.get("function") if isinstance(t, dict) else None
        if not (isinstance(t, dict) and t.get("type") == "function" and isinstance(fn, dict) and isinstance(fn.get("name"), str)):
            return None
    return tools


def make_handler(gw: Gateway) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "isocode-cloud"
        # a client that goes silent (a dropped relay hop) must not hold a thread and a half-written upload forever
        timeout = 120

        def log_message(self, *_args: object) -> None:  # replaced by structured log()
            pass

        # ---- helpers ----
        def _send(self, status: int, body: dict | list, headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            if self._unread_body():
                # an answer sent before the body was read (401, 404) would leave the body in the socket, and the
                # next request on this keep-alive connection would be parsed from it: close the connection instead
                self.send_header("Connection", "close")
                self.close_connection = True
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _unread_body(self) -> bool:
            if self.command not in ("POST", "PUT", "PATCH", "DELETE") or getattr(self, "_consumed", False):
                return False
            try:
                return int(self.headers.get("Content-Length", "0")) > 0
            except ValueError:
                return True

        def _error(self, status: int, code: str, message: str) -> None:
            if 400 <= status < 500 and status != 404:
                # refusals were invisible in the journal; path and code only, never the body or the token
                log("rejected", path=self.path.split("?")[0][:80], status=status, code=code, ip=self._client_ip())
            self._send(status, {"error": {"type": code, "message": message}})

        def _fail(self, code: str, message: str, **extra: object) -> None:
            # account routes: {"ok": false, "error", "code"}, the status comes from the code
            self._send(ERROR_STATUS[code], {"ok": False, "error": message, "code": code, **extra})

        def _client_ip(self) -> str:
            if gw.settings.trust_proxy:
                fwd = self.headers.get("X-Forwarded-For", "")
                if fwd:
                    # the proxy appends the address it saw: the last value is the one it vouches for, the first
                    # one is whatever the client wrote and would let anyone rotate past the per-ip limits
                    return fwd.split(",")[-1].strip()
            return self.client_address[0]

        def _body(self, limit: int = 1_000_000, optional: bool = False, flat: bool = False) -> dict | None:
            # flat=True answers with the account envelope, the older routes keep {"error": {...}}
            def reject(code: str, message: str) -> None:
                if flat:
                    return self._fail(code, message)
                self._error(ERROR_STATUS[code], code, message)

            try:
                size = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                size = -1
            if size > limit:
                # read what was sent first, else a tcp reset can eat the 413 on the client side
                if size <= 1_000_000:
                    self.rfile.read(size)
                self.close_connection = True
                reject("too_large", f"body is larger than {limit} bytes")
                return None
            if size <= 0:
                if optional:
                    return {}
                reject("bad_request", "body missing")
                return None
            self._consumed = True
            try:
                data = json.loads(self.rfile.read(size))
            except ValueError:
                reject("bad_request", "body is not valid json")
                return None
            if not isinstance(data, dict):
                reject("bad_request", "body must be a json object")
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
            if self._serve_admin_page():
                return
            if self.path == "/healthz":
                self._send(200, {"ok": True, "upstream_configured": bool(gw.settings.upstream_url)})
            elif self.path == "/v1/models":
                names = gw.settings.models or ("default",)
                self._send(200, {"object": "list", "data": [self._model_view(m) for m in names]})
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
            elif self.path == "/v1/auth/me":
                self._me()
            elif self.path == "/v1/admin/users":
                self._admin_users()
            elif self.path.partition("?")[0] == "/v1/tickets":
                self._ticket_list()
            elif self.path.startswith("/v1/tickets/"):
                self._ticket_get(self.path[len("/v1/tickets/"):])
            elif self.path.partition("?")[0] == "/v1/admin/tickets":
                self._admin_tickets(self.path.partition("?")[2])
            elif self.path.startswith("/v1/admin/tickets/"):
                self._admin_ticket_get(self.path[len("/v1/admin/tickets/"):])
            else:
                self._error(404, "not_found", "unknown path")

        def do_PUT(self) -> None:
            self._consumed = False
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

        def _serve_admin_page(self, head: bool = False) -> bool:
            # /admin and /admin/ lead to the page, /admin/<file> to its two assets. returns False for every other path
            path = self.path.partition("?")[0]
            if path == "/admin":
                # a relative redirect, so a proxy that adds a prefix in front of this service keeps working
                self.send_response(308)
                self.send_header("Location", "admin/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return True
            if not path.startswith("/admin/"):
                return False
            name = path[len("/admin/"):] or "index.html"
            kind = ADMIN_PAGE_FILES.get(name)
            file = os.path.join(gw.web_admin, name)
            if kind is None or not os.path.isfile(file):
                self._error(404, "not_found", "the admin page is not installed on this server" if kind else "unknown path")
                return True
            with open(file, "rb") as fh:
                raw = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Content-Security-Policy", ADMIN_PAGE_CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            # the page changes with releases, a browser must not keep an old copy of an admin tool
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if not head:
                self.wfile.write(raw)
            return True

        def do_HEAD(self) -> None:
            # lets a checker confirm a download exists and has the right size without fetching it
            if self._serve_admin_page(head=True):
                return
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
            # one handler object serves every request of a keep-alive connection
            self._consumed = False
            try:
                self._post()
            except Exception as exc:  # a bug must answer json and close, not drop the connection mid-request
                log("internal_error", path=self.path.partition("?")[0], error=f"{type(exc).__name__}: {exc}"[:300])
                try:
                    self.close_connection = True
                    self._error(500, "internal_error", "the gateway failed on this request")
                except OSError:
                    pass

        def _post(self) -> None:
            if self.path == "/v1/chat/completions":
                self._chat()
            elif self.path == "/v1/guest":
                self._signup()
            elif self.path == "/v1/admin/assets/fetch":
                self._admin_fetch_asset()
            elif self.path == "/v1/auth/register":
                self._register()
            elif self.path == "/v1/auth/login":
                self._login()
            elif self.path == "/v1/auth/logout":
                self._logout()
            elif self.path == "/v1/auth/password":
                self._password()
            elif self.path.startswith("/v1/admin/users/"):
                self._admin_user(self.path[len("/v1/admin/users/"):])
            elif self.path == "/v1/tickets":
                self._ticket_create()
            elif self.path.startswith("/v1/tickets/"):
                self._ticket_comment(self.path[len("/v1/tickets/"):])
            elif self.path.startswith("/v1/admin/tickets/"):
                self._admin_ticket_post(self.path[len("/v1/admin/tickets/"):])
            else:
                self._error(404, "not_found", "unknown path")

        def _pool_left(self, row: sqlite3.Row) -> int | None:
            # only guest tokens share the per-ip and global daily pools; tokens issued by hand do not
            if row["kind"] != "guest":
                return None
            s = gw.settings
            return gw.store.pool_left(self._client_ip(), s.guest_ip_daily, s.global_daily)

        def _model_view(self, model: str) -> dict:
            # id plus what the app needs to show a real window, reasoning levels and the cost of a token
            meta = gw.catalog.info(model)
            view: dict = {"id": model, "object": "model", "cost_multiplier": meta["multiplier"]}
            if meta.get("context_length"):
                view["context_length"] = meta["context_length"]
            if meta.get("max_output_tokens"):
                view["max_output_tokens"] = meta["max_output_tokens"]
            view["supports_reasoning"] = bool(meta.get("supports_reasoning"))
            if meta.get("reasoning_efforts"):
                view["reasoning_efforts"] = meta["reasoning_efforts"]
            return view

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

        # ---- accounts: sessions, login, roles ----
        def _session(self, admin: bool = False, pending_ok: bool = False) -> sqlite3.Row | None:
            # bearer isu_ token only: a gateway token is refused here, and a session never opens /v1/chat/completions
            header = self.headers.get("Authorization", "")
            token = header[7:].strip() if header.lower().startswith("bearer ") else ""
            row = gw.store.session(token, self._client_ip()) if token.startswith("isu_") else None
            if row is None or row["disabled"]:
                self._fail("unauthorized", "session missing, expired or unknown")
                return None
            if admin and row["role"] != "admin":
                self._fail("forbidden", "admin role required")
                return None
            # with a temporary password the session can only read itself, change the password or log out
            if row["must_change"] and not pending_ok:
                self._fail("must_change_password", "change the password first")
                return None
            return row

        def _throttled(self, ip: str, login: str) -> bool:
            # answers and returns True when the (login, ip) pair or the whole ip is over the failed-login limit
            refused = gw.store.login_attempt(ip, login)
            if refused is not None:
                self._fail(refused[0], "too many failed logins, try again later", retry_after=refused[1])
            return refused is not None

        def _session_reply(self, status: int, user_id: str, role: str, login: str, must_change: int) -> None:
            # register and login hand back the session and the gateway token the core stores as its provider
            self._send(status, {
                "ok": True, "session": gw.store.new_session(user_id, self._client_ip()),
                "gateway_token": gw.store.user_token(user_id), "role": role, "login": login,
                "must_change_password": bool(must_change),
            })

        def _register(self) -> None:
            body = self._body(AUTH_BODY_MAX, flat=True)
            if body is None:
                return
            raw_login, password = body.get("login"), body.get("password")
            if not isinstance(raw_login, str) or not isinstance(password, str):
                return self._fail("bad_request", "login and password must be strings")
            try:
                login = check_login(raw_login)
            except AccountError as exc:
                return self._fail(exc.code, str(exc))
            if login in RESERVED_LOGINS:
                return self._fail("bad_login", "this login is reserved")
            # the same per-ip daily budget as guest devices, checked before the slow hash
            if not gw.store.signup_slot(self._client_ip(), gw.settings.signups_per_ip_day):
                return self._fail("rate_limited", "too many sign-ups from this address today")
            try:
                user_id = gw.store.create_user(login, password)
            except AccountError as exc:
                return self._fail(exc.code, str(exc))
            log("account_created", user=user_id)
            self._session_reply(201, user_id, "user", login, 0)

        def _login(self) -> None:
            body = self._body(AUTH_BODY_MAX, flat=True)
            if body is None:
                return
            raw_login, password = body.get("login"), body.get("password")
            if not isinstance(raw_login, str) or not isinstance(password, str):
                return self._fail("bad_request", "login and password must be strings")
            ip, login = self._client_ip(), normalize_login(raw_login)
            if not LOGIN_NAME.fullmatch(login):
                login = ""                  # a malformed login still counts, in one bucket per ip
            if self._throttled(ip, login):
                return
            user = gw.store.user_by_login(login) if login else None
            # an unknown login is checked against a dummy hash, so the reply takes as long as a wrong password
            matched = verify_password(password, user["pw_hash"] if user else _dummy_hash())
            if user is None or not matched or user["disabled"]:
                log("login_failed", ip=ip)
                return self._fail("invalid_credentials", "login or password is wrong")
            gw.store.login_clear(ip, login)
            log("login", user=user["id"])
            self._session_reply(200, user["id"], user["role"], login, user["must_change"])

        def _logout(self) -> None:
            if self._body(AUTH_BODY_MAX, optional=True, flat=True) is None:
                return
            row = self._session(pending_ok=True)
            if row is None:
                return
            gw.store.end_session(row["sid"])
            log("logout", user=row["user_id"])
            self._send(200, {"ok": True})

        def _me(self) -> None:
            row = self._session(pending_ok=True)
            if row is None:
                return
            self._send(200, {
                "ok": True, "login": row["login"], "role": row["role"],
                "must_change_password": bool(row["must_change"]),
                "quota": self._quota_view(gw.store.user_token_row(row["user_id"])),
            })

        def _password(self) -> None:
            body = self._body(AUTH_BODY_MAX, flat=True)
            if body is None:
                return
            old, new = body.get("old"), body.get("new")
            if not isinstance(old, str) or not isinstance(new, str):
                return self._fail("bad_request", "old and new must be strings")
            row = self._session(pending_ok=True)
            if row is None:
                return
            ip = self._client_ip()
            # a wrong old password counts like a failed login, so a stolen session cannot guess it for free
            if self._throttled(ip, row["login"]):
                return
            if not verify_password(old, row["pw_hash"]):
                return self._fail("invalid_credentials", "old password is wrong")
            gw.store.login_clear(ip, row["login"])
            try:
                gw.store.set_password(row["user_id"], new, keep=row["sid"])
            except AccountError as exc:
                return self._fail(exc.code, str(exc))
            log("password_changed", user=row["user_id"])
            self._send(200, {"ok": True})

        def _admin_users(self) -> None:
            if self._session(admin=True) is None:
                return
            self._send(200, gw.store.users())

        def _admin_user(self, rest: str) -> None:
            # POST /v1/admin/users/<id>/role, /disable or /reset-password; the reset takes no body
            body = self._body(AUTH_BODY_MAX, optional=True, flat=True)
            if body is None:
                return
            target, _, action = rest.partition("/")
            if action not in ("role", "disable", "reset-password"):
                return self._fail("not_found", "unknown admin action")
            me = self._session(admin=True)
            if me is None:
                return
            try:
                if action == "role":
                    if body.get("role") not in ROLES:
                        return self._fail("bad_request", "role must be user or admin")
                    gw.store.set_role(target, body["role"])
                elif action == "disable":
                    disabled = body.get("disabled")
                    if not isinstance(disabled, bool):
                        return self._fail("bad_request", "disabled must be true or false")
                    if disabled and target == me["user_id"]:
                        return self._fail("forbidden", "an admin cannot block themselves")
                    gw.store.set_user_disabled(target, disabled)
                else:
                    temp = gw.store.reset_password(target)
                    log("password_reset", actor=me["user_id"], target=target)
                    return self._send(200, {"ok": True, "temp_password": temp})
            except AccountError as exc:
                return self._fail(exc.code, str(exc))
            log("account_admin", actor=me["user_id"], target=target, action=action)
            self._send(200, {"ok": True})

        # ---- tickets: bug reports, questions, password-reset requests ----
        def _ticket_create(self) -> None:
            # body first, so a refused post does not leave bytes behind on a keep-alive connection
            body = self._body(TICKET_BODY_MAX, flat=True)
            if body is None:
                return
            # no authorization header is an anonymous post, which may only be a password reset
            bearer = self.headers.get("Authorization", "").strip()
            me = self._session() if bearer else None
            if bearer and me is None:
                return
            kind = body.get("kind")
            if kind not in TICKET_KINDS:
                return self._fail("bad_request", "kind must be bug, question or password_reset")
            if me is None and kind != "password_reset":
                return self._fail("unauthorized", "sign in to send a bug report or a question")
            title, text, contact = body.get("title"), body.get("body"), body.get("contact")
            if contact is None:
                contact = ""
            if not isinstance(title, str) or not isinstance(text, str) or not isinstance(contact, str):
                return self._fail("bad_request", "title, body and contact must be strings")
            title, contact = title.strip(), contact.strip()
            if not 0 < len(title) <= 120 or not text.strip() or len(text) > 4000:
                return self._fail("bad_request", "title is 1 to 120 chars, body is 1 to 4000 chars")
            if len(contact) > 200 or (kind == "password_reset" and not contact):
                return self._fail("bad_request", "contact is up to 200 chars, and required for a password reset")
            meta = body.get("meta")
            if meta is None:
                meta = {}
            try:
                meta_text = json.dumps(meta, ensure_ascii=False, allow_nan=False) if isinstance(meta, dict) else None
            except ValueError:
                meta_text = None
            if meta_text is None or len(meta_text.encode()) > 1000:
                return self._fail("bad_request", "meta must be a json object of up to 1000 bytes")
            base = {"kind": kind, "title": title, "body": text, "contact": contact, "meta": meta_text}
            if me is not None:
                fields = {**base, "user_id": me["user_id"], "login": me["login"]}
            else:
                # a malformed or unknown login gets the same 202 as a stored one; only a known account gets linked
                raw = body.get("login")
                try:
                    login = check_login(raw) if isinstance(raw, str) else ""
                except AccountError:
                    login = ""
                owner = gw.store.user_by_login(login) if login else None
                fields = {**base, "user_id": owner["id"] if owner else "", "login": login} if login else None
            try:
                # signed-in posts are limited by the open cap only; the ip budget is for anonymous posts
                if me is None:
                    ticket_id = gw.store.create_anonymous_ticket(self._client_ip(), fields)
                else:
                    ticket_id = gw.store.create_user_ticket(me["user_id"], fields)
            except AccountError as exc:
                return self._fail(exc.code, str(exc))
            if me is None:
                if ticket_id is not None:
                    log("ticket_created", ticket=ticket_id, kind=kind, user=fields["user_id"] or None)
                return self._send(202, {"ok": True})
            log("ticket_created", ticket=ticket_id, kind=kind, user=me["user_id"])
            self._send(201, {"ok": True, "ticket": _ticket_json(gw.store.ticket(ticket_id), admin=False)})

        def _ticket_list(self) -> None:
            me = self._session()
            if me is None:
                return
            self._send(200, {"ok": True, "tickets": [_ticket_json(r, admin=False) for r in gw.store.tickets_of(me["user_id"])]})

        def _ticket_get(self, rest: str) -> None:
            me = self._session()
            if me is None:
                return
            # a foreign or missing id gives the same 404, so ids cannot be probed
            row = gw.store.ticket(int(rest), owner=me["user_id"]) if TICKET_ID.fullmatch(rest) else None
            if row is None:
                return self._fail("not_found", "no such ticket")
            self._send(200, {"ok": True, "ticket": _ticket_json(row, False, gw.store.ticket_comments(row["id"]))})

        def _ticket_comment(self, rest: str) -> None:
            # POST /v1/tickets/<id>/comments, owner only; a closed ticket takes no more comments from the owner
            body = self._body(TICKET_BODY_MAX, flat=True)
            if body is None:
                return
            tid, _, action = rest.partition("/")
            if action != "comments":
                return self._fail("not_found", "unknown ticket action")
            me = self._session()
            if me is None:
                return
            if not TICKET_ID.fullmatch(tid):
                return self._fail("not_found", "no such ticket")
            text = _comment_body(body.get("body"))
            if text is None:
                return self._fail("bad_request", "comment body is 1 to 2000 chars")
            try:
                row = gw.store.add_comment(int(tid), me["user_id"], text, owner=me["user_id"])
            except AccountError as exc:
                return self._fail(exc.code, str(exc))
            log("ticket_comment", ticket=int(tid), author=me["user_id"], admin=False)
            self._send(201, {"ok": True, "comment": _comment_json(row, admin=False)})

        def _admin_tickets(self, query: str) -> None:
            if self._session(admin=True) is None:
                return
            args = parse_qs(query)     # blank values are dropped, so an empty filter means no filter
            status, kind = args.get("status", [None])[0], args.get("kind", [None])[0]
            if status is not None and status not in TICKET_STATUSES:
                return self._fail("bad_request", "status must be open, in_progress or closed")
            if kind is not None and kind not in TICKET_KINDS:
                return self._fail("bad_request", "kind must be bug, password_reset or question")
            try:
                limit, offset = int(args.get("limit", ["50"])[0]), int(args.get("offset", ["0"])[0])
            except ValueError:
                return self._fail("bad_request", "limit and offset must be integers")
            if not 1 <= limit <= 200 or not 0 <= offset <= 10**9:
                return self._fail("bad_request", "limit is 1 to 200, offset is 0 or more")
            rows = gw.store.ticket_page(status, kind, limit, offset)
            self._send(200, {"ok": True, "tickets": [_ticket_json(r, admin=True) for r in rows],
                             "counts": gw.store.ticket_counts()})

        def _admin_ticket_get(self, rest: str) -> None:
            if self._session(admin=True) is None:
                return
            row = gw.store.ticket(int(rest)) if TICKET_ID.fullmatch(rest) else None
            if row is None:
                return self._fail("not_found", "no such ticket")
            self._send(200, {"ok": True, "ticket": _ticket_json(row, True, gw.store.ticket_comments(row["id"]))})

        def _admin_ticket_post(self, rest: str) -> None:
            # POST /v1/admin/tickets/<id>/comments (any ticket, closed too) or /status
            body = self._body(TICKET_BODY_MAX, flat=True)
            if body is None:
                return
            tid, _, action = rest.partition("/")
            if action not in ("comments", "status"):
                return self._fail("not_found", "unknown admin action")
            me = self._session(admin=True)
            if me is None:
                return
            if not TICKET_ID.fullmatch(tid):
                return self._fail("not_found", "no such ticket")
            try:
                if action == "comments":
                    text = _comment_body(body.get("body"))
                    if text is None:
                        return self._fail("bad_request", "comment body is 1 to 2000 chars")
                    row = gw.store.add_comment(int(tid), me["user_id"], text)
                    log("ticket_comment", ticket=int(tid), author=me["user_id"], admin=True)
                    return self._send(201, {"ok": True, "comment": _comment_json(row, admin=True)})
                status = body.get("status")
                if status not in TICKET_STATUSES:
                    return self._fail("bad_request", "status must be open, in_progress or closed")
                gw.store.set_ticket_status(int(tid), status, me["user_id"])
            except AccountError as exc:
                return self._fail(exc.code, str(exc))
            log("ticket_status", ticket=int(tid), actor=me["user_id"], status=status)
            self._send(200, {"ok": True})

        def _chat(self) -> None:
            s = gw.settings
            row = self._auth()
            if row is None:
                return
            body = self._body()
            if body is None:
                return
            messages = _clean_messages(body.get("messages"))
            if messages is None:
                return self._error(400, "bad_request", "messages must be a non-empty list of {role, content}, tool calls and results allowed")
            tools = _clean_tools(body.get("tools"))
            if tools is None:
                return self._error(400, "bad_request", "tools must be a list of at most 64 function schemas under 200 kB")
            if sum(_message_size(m) for m in messages) + len(json.dumps(tools)) > 400_000:
                return self._error(413, "too_large", "prompt is too long")
            model = gw.resolve_model(str(body.get("model", "")))
            if model is None:
                return self._error(400, "unknown_model", f"allowed models: {list(s.models)}")
            weight = gw.catalog.multiplier(model)
            view = self._quota_view(row)
            left = view["remaining"]
            if left <= 0:
                code = "quota_day_exceeded" if view["state"] == "day_exhausted" else "quota_exceeded"
                return self._error(429, code, f"guest quota is used up (state {view['state']}), resets_at {view['resets_at']}")
            if not s.upstream_url:
                return self._error(503, "no_upstream", "upstream is not configured")

            try:
                requested = int(body.get("max_tokens") or 1024)
            except (TypeError, ValueError, OverflowError):
                requested = 1024
            payload = {
                "model": model,
                "messages": messages,
                "max_tokens": max(1, min(requested, s.max_tokens_cap, int(left / weight))),
                "temperature": body.get("temperature", 0.2),
                "stream": False,
            }
            if tools:
                # native tool calls: schemas go up as they are, the model's calls come back in the answer
                payload["tools"] = tools
                choice = body.get("tool_choice")
                if choice in ("auto", "none", "required") or isinstance(choice, dict):
                    payload["tool_choice"] = choice
            effort = body.get("reasoning_effort")
            if effort in ("none", "minimal", "low", "medium", "high", "max", "xhigh"):
                # reasoning level from the app; anything else is dropped, the upstream keeps its default
                payload["reasoning_effort"] = effort
            if not gw.slots.acquire(timeout=30):
                return self._error(503, "busy", "gateway is busy, retry in a few seconds")
            started = time.monotonic()
            try:
                upstream_headers = {"Authorization": f"Bearer {s.upstream_key}"} if s.upstream_key else {}
                resp = httpx.post(f"{s.upstream_url}/v1/chat/completions", json=payload, headers=upstream_headers, timeout=120)
                if resp.status_code == 400 and "reasoning_effort" in payload:
                    # a model without reasoning levels refuses the field: ask again without it, the level is a wish
                    log("upstream_effort_refused", token=row["label"], model=model, effort=payload.pop("reasoning_effort"))
                    resp = httpx.post(f"{s.upstream_url}/v1/chat/completions", json=payload, headers=upstream_headers, timeout=120)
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
                answer = data["choices"][0]["message"]
                # a tool-call answer has content null, that is fine as long as the calls are there
                if not isinstance(answer, dict) or not (isinstance(answer.get("content"), str) or answer.get("tool_calls")):
                    raise ValueError("no content and no tool calls")
            except (ValueError, KeyError, IndexError, TypeError):
                return self._error(502, "upstream_bad_shape", "model provider returned an unexpected answer")
            usage = data.get("usage") or {}
            prompt = int(usage.get("prompt_tokens") or (sum(_message_size(m) for m in messages) + len(json.dumps(tools))) // 4)
            completion = int(usage.get("completion_tokens") or _message_size(answer) // 4)
            gw.store.charge(row["id"], model, prompt, completion, resp.status_code, ms, self._client_ip(), weight)
            log("chat", token=row["label"], model=model, prompt=prompt, completion=completion, weight=weight, ms=ms)
            self._send(200, data, {"X-Isocode-Remaining": str(max(left - math.ceil((prompt + completion) * weight), 0))})

    return Handler


def serve(settings: Settings) -> None:
    store = Store(settings.db_path, settings)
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
    admin = sub.add_parser("create-admin", help="create or promote an admin, password read from stdin")
    admin.add_argument("--login", required=True)
    for name in ("disable", "enable"):
        sub.add_parser(name).add_argument("--label", required=True)
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    if args.cmd == "serve":
        serve(settings)
        return 0
    store = Store(settings.db_path, settings)
    if args.cmd == "issue":
        print(store.issue(args.label, args.quota, args.daily))
    elif args.cmd == "create-admin":
        # the password comes from stdin, so it never reaches argv or shell history
        password = sys.stdin.readline().rstrip("\r\n")
        try:
            print(store.ensure_admin(args.login, password))
        except AccountError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    elif args.cmd == "usage":
        for r in store.report():
            print(f"{r['label']:<20} {r['used']:>10} / {r['quota_total']:<10} daily={r['daily_limit']} {'DISABLED' if r['disabled'] else ''}")
    else:
        print(store.set_disabled(args.label, args.cmd == "disable"), "token(s) updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
