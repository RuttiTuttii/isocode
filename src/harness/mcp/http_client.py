"""streamable http mcp client: one POST per json-rpc message, the reply is json or a text/event-stream."""

from __future__ import annotations

import json
import threading
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from harness.mcp.client import (
    MAX_FRAME_BYTES,
    McpClient,
    McpError,
    initialize_params,
    negotiate_version,
)
from harness.stream import redact

BODY_HINT_CHARS = 200
CLOSE_TIMEOUT_S = 3.0


class _SessionExpired(Exception):
    # the server answered 404 to a request that carried our session id
    pass


def display_url(url: str) -> str:
    # scheme, host and path only: a query string may carry a token and never goes into messages
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host += f":{parts.port}"
    return f"{parts.scheme}://{host}{parts.path}" + ("?..." if parts.query else "")


class HttpMcpClient(McpClient):
    def __init__(self, name: str, url: str, headers: dict[str, str] | None = None, timeout_s: float = 30.0):
        if not url.startswith(("http://", "https://")):
            raise ValueError(f"mcp server {name}: url must start with http:// or https://")
        self.name = name
        self.url = url
        self.headers = dict(headers or {})
        self.timeout_s = timeout_s
        self.server_info: dict[str, Any] = {}
        self.protocol_version = ""
        self.session_id = ""
        self._http: httpx.Client | None = None
        self._ready = False
        self._lock = threading.Lock()
        self._next_id = 0

    # lifecycle

    def start(self) -> None:
        if self._ready:
            return
        if self._http is None:
            # redirects are not followed: the auth headers must not travel to another host
            self._http = httpx.Client(follow_redirects=False)
        try:
            self._handshake()
        except McpError:
            self.close()
            raise
        self._ready = True

    def ensure_started(self) -> None:
        if not self._ready:
            self.start()

    def _handshake(self) -> None:
        self.session_id = ""
        self.protocol_version = ""
        info = self._rpc("initialize", initialize_params(), self.timeout_s, init=True)
        self.protocol_version = negotiate_version(self.name, info)
        self.server_info = info.get("serverInfo", {}) if isinstance(info, dict) else {}
        self._notify({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def close(self) -> None:
        http, self._http = self._http, None
        self._ready = False
        if http is None:
            return
        if self.session_id:
            # polite end of the session, servers may answer 405 and that is fine
            try:
                http.delete(self.url, headers=self._headers(), timeout=CLOSE_TIMEOUT_S)
            except httpx.HTTPError:
                pass
        http.close()
        self.session_id = ""

    # wire

    def _headers(self, init: bool = False) -> dict[str, str]:
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json", **self.headers}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self.protocol_version and not init:
            headers["MCP-Protocol-Version"] = self.protocol_version
        return headers

    def _fail(self, method: str, exc: Exception) -> McpError:
        # only the exception class and the url without query: httpx messages may carry more than we want to print
        # windows answers a closed local port with silence, so a connect timeout is a failed connect too
        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
            return McpError(f"mcp server {self.name}: cannot connect to {display_url(self.url)}")
        if isinstance(exc, httpx.TimeoutException):
            return McpError(f"mcp server {self.name}: {method} timed out")
        return McpError(f"mcp server {self.name}: {method} failed: {type(exc).__name__}")

    def _status_error(self, method: str, resp: httpx.Response) -> McpError:
        try:
            hint = redact(resp.read()[:BODY_HINT_CHARS].decode("utf-8", errors="replace")).strip()
        except httpx.HTTPError:
            hint = ""
        extra = " (check the headers or token)" if resp.status_code in (401, 403) else ""
        return McpError(f"mcp server {self.name}: {method} failed, http {resp.status_code}{extra}" + (f": {hint}" if hint else ""))

    def _notify(self, message: dict[str, Any]) -> None:
        # notifications and answers to the server are answered with 202, a failure here is not fatal for answers
        assert self._http is not None
        try:
            resp = self._http.post(self.url, json=message, headers=self._headers(), timeout=self.timeout_s)
        except httpx.HTTPError as exc:
            raise self._fail(str(message.get("method", "notification")), exc) from exc
        if resp.status_code >= 400:
            raise self._status_error(str(message.get("method", "notification")), resp)

    def request(self, method: str, params: dict[str, Any] | None = None, timeout_s: float | None = None) -> Any:
        self.ensure_started()
        timeout = timeout_s or self.timeout_s
        try:
            return self._rpc(method, params, timeout)
        except _SessionExpired:
            # the server forgot the session (restart, expiry): handshake again and retry once
            self._handshake()
            try:
                return self._rpc(method, params, timeout, retry=True)
            except _SessionExpired:
                raise McpError(f"mcp server {self.name}: {method} failed, the session expired again") from None

    def _rpc(self, method: str, params: dict[str, Any] | None, timeout: float, init: bool = False, retry: bool = False) -> Any:
        if self._http is None:
            raise McpError(f"mcp server {self.name}: client is closed")
        with self._lock:
            self._next_id += 1
            req_id = self._next_id
        message = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        deadline = time.monotonic() + timeout
        try:
            with self._http.stream("POST", self.url, json=message, headers=self._headers(init), timeout=timeout) as resp:
                if resp.status_code == 404 and self.session_id and not init and not retry:
                    raise _SessionExpired
                if resp.status_code >= 400 or resp.status_code in (202, 204):
                    if resp.status_code < 400:
                        raise McpError(f"mcp server {self.name}: {method} got http {resp.status_code} without a reply")
                    raise self._status_error(method, resp)
                if init:
                    self.session_id = resp.headers.get("mcp-session-id", self.session_id) or ""
                ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                if ctype == "text/event-stream":
                    reply = self._read_sse(resp, req_id, method, deadline)
                else:
                    reply = self._read_json(resp, req_id, method)
        except httpx.HTTPError as exc:
            raise self._fail(method, exc) from exc
        if "error" in reply:
            err = reply["error"]
            raise McpError(f"mcp server {self.name}: {method} failed: {err.get('message', err) if isinstance(err, dict) else err}")
        return reply.get("result")

    def _read_json(self, resp: httpx.Response, req_id: int, method: str) -> dict[str, Any]:
        chunks: list[bytes] = []
        size = 0
        for chunk in resp.iter_bytes():
            size += len(chunk)
            if size > MAX_FRAME_BYTES:
                raise McpError(f"mcp server {self.name}: {method} reply over {MAX_FRAME_BYTES} bytes")
            chunks.append(chunk)
        try:
            data = json.loads(b"".join(chunks))
        except ValueError:
            raise McpError(f"mcp server {self.name}: {method} reply is not json") from None
        # a batch reply is a list, the answer is the item with our id
        for item in data if isinstance(data, list) else [data]:
            if isinstance(item, dict) and item.get("id") == req_id and ("result" in item or "error" in item):
                return item
        raise McpError(f"mcp server {self.name}: {method} reply has no answer for request {req_id}")

    def _read_sse(self, resp: httpx.Response, req_id: int, method: str, deadline: float) -> dict[str, Any]:
        size = 0
        data_lines: list[str] = []
        for line in resp.iter_lines():
            size += len(line) + 1
            if size > MAX_FRAME_BYTES:
                raise McpError(f"mcp server {self.name}: {method} stream over {MAX_FRAME_BYTES} bytes")
            if time.monotonic() > deadline:
                raise McpError(f"mcp server {self.name}: {method} timed out")
            if line.startswith("data:"):
                data_lines.append(line[5:].removeprefix(" "))
                continue
            if line.strip():
                # event:, id:, retry: and comments carry nothing we use
                continue
            payload, data_lines = "\n".join(data_lines), []
            if not payload:
                continue
            try:
                msg = json.loads(payload)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if "method" in msg:
                self._answer_server(msg)
            elif msg.get("id") == req_id and ("result" in msg or "error" in msg):
                return msg
        raise McpError(f"mcp server {self.name}: {method} stream ended without a reply")

    def _answer_server(self, msg: dict[str, Any]) -> None:
        # requests from the server inside a stream: ping is answered, the rest is not supported, notifications are dropped
        if "id" not in msg:
            return
        reply: dict[str, Any] = {"jsonrpc": "2.0", "id": msg["id"]}
        if msg["method"] == "ping":
            reply["result"] = {}
        else:
            reply["error"] = {"code": -32601, "message": f"method not supported: {msg['method']}"}
        try:
            self._notify(reply)
        except McpError:
            pass
