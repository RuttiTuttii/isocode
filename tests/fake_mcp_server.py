"""tiny mcp server for tests: json-rpc over stdio, behaviour picked by tool name.

run as `python fake_mcp_server.py [flags]`, flags: banner (non-json line first), crash_on_init, page (two-page tools/list).
"""

from __future__ import annotations

import json
import sys
import time

TOOLS = [
    {"name": "echo", "description": "repeat the text back", "inputSchema": {
        "type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "fail", "description": "always reports an error", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "die", "description": "kills the server mid-call", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "sleep", "description": "waits a long time", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "big", "description": "returns a very long text", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "image", "description": "returns an image block", "inputSchema": {"type": "object", "properties": {}}},
]


def send(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main(flags: set[str]) -> None:
    if "banner" in flags:
        sys.stdout.write("fake server v1 starting up\n")
        sys.stdout.flush()
    for line in sys.stdin:
        msg = json.loads(line)
        method, mid, params = msg.get("method"), msg.get("id"), msg.get("params", {})
        if method == "initialize":
            if "crash_on_init" in flags:
                sys.stderr.write("boom: cannot load plugin x\n")
                sys.stderr.flush()
                sys.exit(3)
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake", "version": "1"}}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif method == "tools/list":
            if "page" in flags:
                first = not params.get("cursor")
                send({"jsonrpc": "2.0", "id": mid, "result": {
                    "tools": TOOLS[:3] if first else TOOLS[3:], **({"nextCursor": "p2"} if first else {})}})
            else:
                send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            name, args = params["name"], params.get("arguments", {})
            if name == "echo":
                send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": args["text"]}]}})
            elif name == "fail":
                send({"jsonrpc": "2.0", "id": mid, "result": {"isError": True, "content": [{"type": "text", "text": "it broke"}]}})
            elif name == "die":
                sys.stderr.write("fatal: lost the database\n")
                sys.stderr.flush()
                sys.exit(7)
            elif name == "sleep":
                time.sleep(30)
            elif name == "big":
                send({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": "x" * 9000}]}})
            elif name == "image":
                send({"jsonrpc": "2.0", "id": mid, "result": {"content": [
                    {"type": "text", "text": "chart"}, {"type": "image", "data": "A" * 40, "mimeType": "image/png"}]}})
            else:
                send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"unknown tool {name}"}})
        elif mid is not None:
            send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"no method {method}"}})


if __name__ == "__main__":
    main(set(sys.argv[1:]))
