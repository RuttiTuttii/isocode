"""stdio mcp client: json-rpc 2.0 over a child process, one json object per line."""

from __future__ import annotations

import json
import os
import queue
import re
import signal
import subprocess
import threading
from collections import deque
from pathlib import Path
from typing import Any

from harness.mcp.types import ToolResult

# offered in initialize; whatever date-shaped version the server answers is accepted and kept
PROTOCOL_VERSION = "2025-06-18"
_VERSION = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# limits and close timings follow opencode's stdio transport
MAX_FRAME_BYTES = 16 * 1024 * 1024
STDERR_TAIL = 1000
CLOSE_GRACE_S = 2.0
FORCE_KILL_S = 2.0
# environment a server always gets, nothing else of the host leaks in, keys included
_BASE_ENV = ("PATH", "HOME", "USERPROFILE", "LANG", "LC_ALL", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR", "APPDATA", "LOCALAPPDATA")


class McpError(RuntimeError):
    # transport or protocol failure, the hub breaker counts these, a tool that ran and said no is a ToolResult
    pass


def initialize_params() -> dict[str, Any]:
    return {"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo": {"name": "isocode", "version": "0.2"}}


def negotiate_version(name: str, info: Any) -> str:
    # the server answers with the version it will speak, it may be older than the offered one
    version = info.get("protocolVersion") if isinstance(info, dict) else None
    if version is None:
        # a lax server that leaves it out is taken to speak what was offered
        return PROTOCOL_VERSION
    if not isinstance(version, str) or not _VERSION.match(version):
        raise McpError(f"mcp server {name}: initialize answered with an unusable protocolVersion")
    return version


class McpClient:
    # what the stdio and http clients share: paged tools/list and tools/call on top of request()
    name: str
    server_info: dict[str, Any]

    def ensure_started(self) -> None:
        raise NotImplementedError

    def request(self, method: str, params: dict[str, Any] | None = None, timeout_s: float | None = None) -> Any:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def list_tools(self) -> list[dict[str, Any]]:
        self.ensure_started()
        tools: list[dict[str, Any]] = []
        cursor: str | None = None
        for _ in range(50):
            result = self.request("tools/list", {"cursor": cursor} if cursor else {})
            tools.extend(t for t in result.get("tools", []) if isinstance(t, dict) and isinstance(t.get("name"), str))
            cursor = result.get("nextCursor")
            if not cursor:
                return tools
        raise McpError(f"mcp server {self.name}: tools/list paging did not end")

    def call_tool(self, tool: str, args: dict[str, Any], timeout_s: float | None = None) -> dict[str, Any]:
        self.ensure_started()
        result = self.request("tools/call", {"name": tool, "arguments": args}, timeout_s)
        if not isinstance(result, dict):
            raise McpError(f"mcp server {self.name}: tools/call returned {type(result).__name__}")
        return result


class StdioMcpClient(McpClient):
    def __init__(
        self,
        name: str,
        command: list[str],
        env: dict[str, str] | None = None,
        cwd: str | Path | None = None,
        timeout_s: float = 30.0,
    ):
        if not command:
            raise ValueError(f"mcp server {name}: empty command")
        self.name = name
        self.command = command
        self.env = env or {}
        self.cwd = str(cwd) if cwd else None
        self.timeout_s = timeout_s
        self._proc: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()
        self._next_id = 0
        self._pending: dict[int, queue.Queue] = {}
        self._stderr: deque[str] = deque(maxlen=STDERR_TAIL)
        self._error = ""
        self.server_info: dict[str, Any] = {}
        self.protocol_version = ""

    # lifecycle

    def start(self) -> None:
        if self._proc is not None:
            return
        env = {k: v for k, v in os.environ.items() if k in _BASE_ENV}
        env.update(self.env)
        try:
            self._proc = subprocess.Popen(
                self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                env=env, cwd=self.cwd, start_new_session=os.name != "nt",
            )
        except OSError as exc:
            raise McpError(f"cannot start {self.command[0]}: {exc}") from exc
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        try:
            info = self.request("initialize", initialize_params())
            self.protocol_version = negotiate_version(self.name, info)
            self.server_info = info.get("serverInfo", {}) if isinstance(info, dict) else {}
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except McpError:
            self.close()
            raise

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        # polite first, then the whole process group: servers started through npx leave children behind
        for sig, wait in ((None, CLOSE_GRACE_S), (signal.SIGTERM, FORCE_KILL_S), (getattr(signal, "SIGKILL", signal.SIGTERM), 1.0)):
            if sig is not None:
                self._signal(proc, sig)
            try:
                proc.wait(timeout=wait)
                break
            except subprocess.TimeoutExpired:
                continue
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream:
                    stream.close()
            except OSError:
                pass
        self._fail_all("server closed")

    @staticmethod
    def _signal(proc: subprocess.Popen[bytes], sig: int) -> None:
        try:
            if os.name != "nt":
                os.killpg(proc.pid, sig)
            elif sig == signal.SIGTERM:
                proc.terminate()
            else:
                proc.kill()
        except (OSError, ProcessLookupError):
            pass

    # wire

    def _send(self, message: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.poll() is not None:
            raise McpError(self._died("server is not running"))
        data = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            with self._lock:
                proc.stdin.write(data)
                proc.stdin.flush()
        except OSError as exc:
            raise McpError(self._died(f"write failed: {exc}")) from exc

    def _died(self, what: str) -> str:
        # an unexpected exit is reported with its code and the end of stderr, which usually names the cause
        code = self._proc.poll() if self._proc else None
        tail = "".join(self._stderr).strip()
        return f"mcp server {self.name}: {what}" + (f" (exit {code})" if code is not None else "") + (f", stderr: {tail}" if tail else "")

    def _read_stdout(self) -> None:
        proc = self._proc
        try:
            while proc is not None and proc.stdout is not None:
                line = proc.stdout.readline(MAX_FRAME_BYTES + 1)
                if not line:
                    break
                if len(line) > MAX_FRAME_BYTES:
                    self._error = f"frame over {MAX_FRAME_BYTES} bytes"
                    break
                try:
                    msg = json.loads(line)
                except ValueError:
                    # servers sometimes print banners on stdout, a non-json line is noise, not a protocol error
                    continue
                if isinstance(msg, dict):
                    self._handle(msg)
        except (OSError, ValueError):
            pass
        self._fail_all(self._error or "server closed the connection")

    def _handle(self, msg: dict[str, Any]) -> None:
        if "method" in msg and "id" in msg:
            # a request from the server: ping gets an answer, everything else is not supported
            reply: dict[str, Any] = {"jsonrpc": "2.0", "id": msg["id"]}
            if msg["method"] == "ping":
                reply["result"] = {}
            else:
                reply["error"] = {"code": -32601, "message": f"method not supported: {msg['method']}"}
            try:
                self._send(reply)
            except McpError:
                pass
            return
        waiter = self._pending.pop(msg["id"], None) if "id" in msg else None
        if waiter is not None:
            waiter.put(msg)

    def _read_stderr(self) -> None:
        proc = self._proc
        try:
            while proc is not None and proc.stderr is not None:
                chunk = proc.stderr.read1(512) if hasattr(proc.stderr, "read1") else proc.stderr.read(512)
                if not chunk:
                    break
                self._stderr.extend(chunk.decode("utf-8", errors="replace"))
        except (OSError, ValueError):
            pass

    def _fail_all(self, reason: str) -> None:
        for waiter in list(self._pending.values()):
            waiter.put({"error": {"code": -1, "message": reason}, "_transport": True})
        self._pending.clear()

    def request(self, method: str, params: dict[str, Any] | None = None, timeout_s: float | None = None) -> Any:
        waiter: queue.Queue = queue.Queue(maxsize=1)
        with self._lock:
            self._next_id += 1
            req_id = self._next_id
            self._pending[req_id] = waiter
        try:
            self._send({"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}})
            reply = waiter.get(timeout=timeout_s or self.timeout_s)
        except queue.Empty:
            self._pending.pop(req_id, None)
            raise McpError(f"mcp server {self.name}: {method} timed out after {timeout_s or self.timeout_s:g}s") from None
        except McpError:
            self._pending.pop(req_id, None)
            raise
        if reply.get("_transport"):
            # give the process a moment to finish dying so the exit code and stderr are in the message
            if self._proc is not None:
                try:
                    self._proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    pass
            raise McpError(self._died(reply["error"]["message"]))
        if "error" in reply:
            err = reply["error"]
            raise McpError(f"mcp server {self.name}: {method} failed: {err.get('message', err)}")
        return reply.get("result")

    # api

    def ensure_started(self) -> None:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = None
            self.start()


def result_text(result: dict[str, Any]) -> tuple[bool, str]:
    # mcp content blocks to plain text, images and other binary parts are named but never inlined
    parts: list[str] = []
    for block in result.get("content", []) or []:
        kind = block.get("type") if isinstance(block, dict) else None
        if kind == "text":
            parts.append(str(block.get("text", "")))
        elif kind in ("image", "audio"):
            parts.append(f"[{kind} omitted, {len(str(block.get('data', '')))} base64 chars]")
        elif kind == "resource":
            res = block.get("resource", {})
            parts.append(str(res.get("text") or f"[resource {res.get('uri', '')}]"))
        elif kind is not None:
            parts.append(f"[{kind} block omitted]")
    if not parts and result.get("structuredContent") is not None:
        parts.append(json.dumps(result["structuredContent"], ensure_ascii=False))
    return not result.get("isError", False), "\n".join(parts)


class McpProvider:
    # adapter so a stdio or http server plugs into the existing Hub with its breaker and fallbacks
    def __init__(self, client: McpClient):
        self.client = client
        self.name = client.name

    def ping(self) -> bool:
        try:
            self.client.ensure_started()
            self.client.request("ping", timeout_s=5.0)
            return True
        except McpError:
            return False

    def call(self, tool: str, args: dict[str, Any]) -> ToolResult:
        # transport failures raise so the breaker counts them, a tool that answered isError is a normal result
        ok, text = result_text(self.client.call_tool(tool, args))
        return ToolResult(tool=tool, ok=ok, result=text if ok else None, error="" if ok else text, tool_error=not ok)
