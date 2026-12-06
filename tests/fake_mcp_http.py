"""fake streamable http mcp server for tests: threaded http.server on an ephemeral localhost port.

modes: json (plain application/json replies) or sse (text/event-stream replies with a ping request in front).
records every request so tests can assert on session id, protocol version and auth headers.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

TOOLS = [
    {"name": "echo", "description": "repeat the text back", "inputSchema": {
        "type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "fail", "description": "always reports an error", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "big", "description": "returns a very long text", "inputSchema": {"type": "object", "properties": {}}},
]


class FakeHttpMcp:
    def __init__(self, mode: str = "json", page: bool = False, token: str = "", version: str = "2025-03-26"):
        self.mode, self.page, self.token, self.version = mode, page, token, version
        self.requests: list[dict[str, Any]] = []
        self.sessions: set[str] = set()
        self.deleted: list[str] = []
        self.inits = 0
        self.status_override = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return None

            def _send(self, code: int, body: bytes = b"", ctype: str = "application/json", extra: dict[str, str] | None = None) -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for key, value in (extra or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

            def do_DELETE(self) -> None:
                outer.deleted.append(self.headers.get("Mcp-Session-Id", ""))
                self._send(200)

            def do_POST(self) -> None:
                msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                sid = self.headers.get("Mcp-Session-Id", "")
                outer.requests.append({"method": msg.get("method"), "session": sid, "version": self.headers.get("MCP-Protocol-Version", ""),
                                       "auth": self.headers.get("Authorization", ""), "accept": self.headers.get("Accept", "")})
                if outer.token and self.headers.get("Authorization") != f"Bearer {outer.token}":
                    return self._send(401, b'{"error":"nope"}')
                if outer.status_override:
                    return self._send(outer.status_override, b"upstream broke")
                method, mid, params = msg.get("method"), msg.get("id"), msg.get("params", {})
                if method == "initialize":
                    outer.inits += 1
                    new = f"sess-{outer.inits}"
                    outer.sessions.add(new)
                    return outer._reply(self, mid, {"protocolVersion": outer.version, "capabilities": {"tools": {}},
                                                    "serverInfo": {"name": "fakehttp", "version": "1"}}, {"Mcp-Session-Id": new})
                if sid not in outer.sessions:
                    return self._send(404, b'{"error":"unknown session"}')
                if mid is None:
                    return self._send(202)
                if method == "tools/list":
                    if outer.page:
                        first = not params.get("cursor")
                        result: dict[str, Any] = {"tools": TOOLS[:1] if first else TOOLS[1:], **({"nextCursor": "p2"} if first else {})}
                    else:
                        result = {"tools": TOOLS}
                    return outer._reply(self, mid, result)
                if method == "tools/call":
                    name, args = params["name"], params.get("arguments", {})
                    if name == "echo":
                        return outer._reply(self, mid, {"content": [{"type": "text", "text": args["text"]}]})
                    if name == "fail":
                        return outer._reply(self, mid, {"isError": True, "content": [{"type": "text", "text": "it broke"}]})
                    return outer._reply(self, mid, {"content": [{"type": "text", "text": "x" * 9000}]})
                if method == "ping":
                    return outer._reply(self, mid, {})
                outer._reply(self, mid, None, error={"code": -32601, "message": f"no method {method}"})

        class Server(ThreadingHTTPServer):
            daemon_threads = True

            def handle_error(self, request: object, client_address: object) -> None:
                return None

        self.server = Server(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def _reply(self, handler: BaseHTTPRequestHandler, mid: Any, result: Any, extra: dict[str, str] | None = None, error: Any = None) -> None:
        body: dict[str, Any] = {"jsonrpc": "2.0", "id": mid}
        body.update({"error": error} if error else {"result": result})
        if self.mode == "sse":
            # a server ping and a progress notification come first, then the answer, as real servers do
            ping = {"jsonrpc": "2.0", "id": "srv-1", "method": "ping"}
            note = {"jsonrpc": "2.0", "method": "notifications/message", "params": {"level": "info", "data": "hi"}}
            text = "".join(f"event: message\ndata: {json.dumps(m)}\n\n" for m in (ping, note, body))
            handler._send(200, text.encode(), "text/event-stream", extra)  # type: ignore[attr-defined]
        else:
            handler._send(200, json.dumps(body).encode(), "application/json", extra)  # type: ignore[attr-defined]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}/mcp"

    def expire_sessions(self) -> None:
        self.sessions.clear()

    def __enter__(self) -> FakeHttpMcp:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
