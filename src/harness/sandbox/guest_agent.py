"""guest-side exec agent, stdlib only, baked into the vm image and also reused by tests.

protocol: one json line in, one json line out, then the connection closes.
every request carries the token the host handed over through fw_cfg.
"""

from __future__ import annotations

import base64
import hmac
import io
import json
import os
import socketserver
import subprocess
import sys
import tarfile
import time

DEFAULT_PORT = 7070
TOKEN_PATH = "/sys/firmware/qemu_fw_cfg/by_name/opt/harness/token/raw"
MAX_OUT = 8000


def _safe_dest(root: str, rel: str) -> str:
    # tar extraction stays under root, no absolute paths and no .. escapes
    dest = os.path.realpath(os.path.join(root, rel))
    base = os.path.realpath(root)
    if dest != base and not dest.startswith(base + os.sep):
        raise ValueError(f"path escapes workspace: {rel}")
    return dest


def safe_extract(tar: tarfile.TarFile, root: str) -> None:
    # validate by hand because debian 12 ships python 3.11.2 without tar extraction filters
    os.makedirs(root, exist_ok=True)
    for member in tar.getmembers():
        _safe_dest(root, member.name)
        if member.isdev():
            raise ValueError(f"device node in archive: {member.name}")
        if member.issym() or member.islnk():
            target = member.linkname if member.islnk() else os.path.join(os.path.dirname(member.name), member.linkname)
            _safe_dest(root, target)
    if hasattr(tarfile, "data_filter"):
        tar.extractall(root, filter="data")
    else:
        tar.extractall(root)  # noqa: S202 - every member validated above


def handle(req: dict, workspace: str) -> dict:
    op = req.get("op")
    if op == "ping":
        return {"ok": True}
    if op == "exec":
        cmd = req["cmd"]
        started = time.monotonic()
        try:
            proc = subprocess.run(
                ["sh", "-c", cmd] if isinstance(cmd, str) else cmd,
                cwd=workspace,
                capture_output=True,
                text=True,
                timeout=float(req.get("timeout", 120)),
            )
            return {
                "ok": True,
                "exit_code": proc.returncode,
                "stdout": proc.stdout[-MAX_OUT:],
                "stderr": proc.stderr[-MAX_OUT:],
                "duration_ms": int((time.monotonic() - started) * 1000),
                "timed_out": False,
            }
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            err = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return {
                "ok": True, "exit_code": 124, "stdout": out[-MAX_OUT:], "stderr": err[-MAX_OUT:],
                "duration_ms": int((time.monotonic() - started) * 1000), "timed_out": True,
            }
    if op == "put_tar":
        # host pushes the project as a tar, unpack under the workspace
        data = base64.b64decode(req["data"])
        os.makedirs(workspace, exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
            safe_extract(tar, workspace)
        return {"ok": True}
    if op == "get_tar":
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            tar.add(_safe_dest(workspace, req.get("path", ".")), arcname=".")
        return {"ok": True, "data": base64.b64encode(buf.getvalue()).decode()}
    if op == "poweroff":
        subprocess.Popen(["poweroff"])
        return {"ok": True}
    return {"ok": False, "error": f"unknown op: {op}"}


def make_server(host: str, port: int, token: str, workspace: str) -> socketserver.TCPServer:
    class Handler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            try:
                req = json.loads(self.rfile.readline())
                if not hmac.compare_digest(str(req.get("token", "")), token):
                    resp: dict = {"ok": False, "error": "bad token"}
                else:
                    resp = handle(req, workspace)
            except Exception as exc:  # noqa: BLE001 - never kill the agent on a bad request
                resp = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            self.wfile.write((json.dumps(resp) + "\n").encode())

    class Server(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    return Server((host, port), Handler)


def main() -> None:
    token = open(os.environ.get("HARNESS_TOKEN_PATH", TOKEN_PATH), encoding="utf-8").read().strip()
    workspace = os.environ.get("HARNESS_WORKSPACE", "/workspace")
    make_server("0.0.0.0", int(os.environ.get("HARNESS_PORT", DEFAULT_PORT)), token, workspace).serve_forever()


if __name__ == "__main__":
    sys.exit(main())
