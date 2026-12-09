"""send_file: the file_shared event, previews, refusals."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path

import pytest

from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.share import MAX_IMAGE_BYTES, PREVIEW_LINES, register_share
from harness.tools.store import OutputStore

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


class _Env:
    def __init__(self, root: Path):
        self.root = root
        self.events: list[tuple[str, dict]] = []
        self.reg = Registry(ToolContext(root=root, store=OutputStore(), emit=lambda t, p: self.events.append((t, p))))
        register_share(self.reg)

    def call(self, **args):
        return self.reg.call(ToolCall("send_file", args))


@pytest.fixture()
def env(tmp_path: Path) -> _Env:
    root = tmp_path / "proj"
    root.mkdir()
    return _Env(root)


def test_image_gets_a_data_url_preview(env: _Env) -> None:
    (env.root / "chart.png").write_bytes(PNG)
    res = env.call(path="chart.png", note="  the chart  ")
    assert res.ok and "chart.png" in res.result
    kind, p = env.events[0]
    assert kind == "file_shared" and p["path"] == "chart.png" and p["name"] == "chart.png"
    assert p["bytes"] == len(PNG) and p["mime"] == "image/png" and p["note"] == "the chart"
    assert p["sha256"] == hashlib.sha256(PNG).hexdigest()[:12]
    assert p["preview"] == {"kind": "image", "url": "data:image/png;base64," + base64.b64encode(PNG).decode()}


def test_big_fake_and_svg_images_get_no_preview(env: _Env) -> None:
    (env.root / "big.png").write_bytes(PNG + b"\0" * MAX_IMAGE_BYTES)
    (env.root / "fake.png").write_bytes(b"not a png at all")
    (env.root / "logo.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    for name in ("big.png", "fake.png", "logo.svg"):
        assert env.call(path=name).ok
    assert [e[1]["preview"] for e in env.events] == [None, None, None]
    assert env.events[2][1]["mime"] == "image/svg+xml"


def test_text_preview_is_the_first_lines_and_scrubbed(env: _Env) -> None:
    body = "\n".join(f"line {i}" for i in range(50)) + "\n"
    (env.root / "notes.md").write_text(body.replace("line 1\n", "token=abcd1234efgh5678\n", 1))
    assert env.call(path="notes.md").ok
    p = env.events[0][1]
    assert p["mime"] == "text/markdown"
    assert p["preview"]["kind"] == "text" and len(p["preview"]["lines"]) == PREVIEW_LINES and p["preview"]["truncated"] is True
    assert "abcd1234efgh5678" not in "\n".join(p["preview"]["lines"])
    (env.root / "short.txt").write_text("a\nb\n")
    env.call(path="short.txt")
    assert env.events[1][1]["preview"] == {"kind": "text", "lines": ["a", "b"], "truncated": False}


def test_binary_and_archive_have_no_preview(env: _Env) -> None:
    (env.root / "a.zip").write_bytes(b"PK\x03\x04" + b"\0" * 100)
    (env.root / "blob.bin").write_bytes(b"\x00\x01\x02")
    for name in ("a.zip", "blob.bin"):
        assert env.call(path=name).ok
    assert [e[1]["preview"] for e in env.events] == [None, None]
    assert env.events[0][1]["mime"] == "application/zip"


def test_refusals(env: _Env, tmp_path: Path) -> None:
    (env.root / "sub").mkdir()
    (env.root / ".env").write_text("KEY=1")
    (tmp_path / "out.txt").write_text("x")
    (env.root / "link.txt").symlink_to(tmp_path / "out.txt")
    for path in ("nope.txt", "sub", "../out.txt", "link.txt", ".env", ".harness/x", "/etc/hostname"):
        res = env.call(path=path)
        assert not res.ok, path
    assert env.events == []
    assert "no such file" in env.call(path="nope.txt").error and "not a file" in env.call(path="sub").error
    assert not env.reg.call(ToolCall("send_file", {})).ok


def test_vm_backend_hint_on_a_missing_file(env: _Env) -> None:
    class _Vm:
        def pull_workspace(self, dest) -> None: ...

    env.reg.ctx.runner = _Vm()  # type: ignore[assignment]
    assert "vm backend" in env.call(path="made-in-guest.txt").error


def test_note_is_optional_and_capped(env: _Env) -> None:
    (env.root / "a.txt").write_text("x")
    env.call(path="a.txt")
    env.call(path="a.txt", note="n" * 1000)
    assert env.events[0][1]["note"] == "" and len(env.events[1][1]["note"]) == 300
