"""send_file: hand a project file to the person as a card in the chat, with a small preview."""

from __future__ import annotations

import base64
import hashlib
import mimetypes
from pathlib import Path
from typing import Any

from harness.stream import redact
from harness.tools.fs import _guarded
from harness.tools.registry import Param, Registry, Tool, ToolContext

# svg is not previewed on purpose: it can carry scripts, the person opens it with the system viewer
IMAGE_MIMES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
MAX_IMAGE_BYTES = 2 * 1024 * 1024
PREVIEW_LINES = 20
PREVIEW_LINE_CHARS = 300
TEXT_PROBE_BYTES = 65536
MAX_NOTE_CHARS = 300
# types the stdlib table lacks or answers differently on some platforms
_EXTRA_MIMES = {".md": "text/markdown", ".log": "text/plain", ".toml": "application/toml", ".yaml": "application/yaml",
                ".yml": "application/yaml", ".json": "application/json", ".csv": "text/csv"}
# the built-in table only: mimetypes.guess_type also reads the windows registry, where zip is x-zip-compressed
_STDLIB_MIMES = mimetypes.MimeTypes()
_MAGIC = {
    "image/png": lambda h: h.startswith(b"\x89PNG\r\n\x1a\n"),
    "image/jpeg": lambda h: h.startswith(b"\xff\xd8\xff"),
    "image/gif": lambda h: h[:6] in (b"GIF87a", b"GIF89a"),
    "image/webp": lambda h: h[:4] == b"RIFF" and h[8:12] == b"WEBP",
}


def guess_mime(path: Path) -> str:
    suffix = path.suffix.lower()
    return IMAGE_MIMES.get(suffix) or _EXTRA_MIMES.get(suffix) or _STDLIB_MIMES.guess_type(path.name)[0] or "application/octet-stream"


def _digest(path: Path) -> str:
    # streamed, a big archive is never read into memory whole
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


def make_preview(path: Path, mime: str, size: int) -> dict[str, Any] | None:
    # image data url up to 2 MB, first lines of a text file, nothing for the rest
    with path.open("rb") as fh:
        head = fh.read(TEXT_PROBE_BYTES)
    if mime in _MAGIC:
        if size > MAX_IMAGE_BYTES or not _MAGIC[mime](head):
            return None
        return {"kind": "image", "url": f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"}
    if b"\0" in head[:8192] or mime.startswith(("image/", "audio/", "video/")) or mime in ("application/zip", "application/pdf"):
        return None
    try:
        text = head.decode("utf-8") if size <= TEXT_PROBE_BYTES else head.decode("utf-8", errors="ignore")
    except UnicodeDecodeError:
        return None
    lines = text.splitlines()
    cut = size > TEXT_PROBE_BYTES or len(lines) > PREVIEW_LINES
    # secrets are scrubbed like in show_user, long lines are cut
    shown = [redact(line[:PREVIEW_LINE_CHARS]) for line in lines[:PREVIEW_LINES]]
    return {"kind": "text", "lines": shown, "truncated": cut}


def _human(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / 1024 / 1024:.1f} MB"


def _send_file(ctx: ToolContext, args: dict[str, Any]) -> str:
    # read=True: a file the person attached (.harness/uploads) may be handed back to them
    target, rel = _guarded(ctx, args["path"], read=True)
    if not target.exists():
        hint = ""
        if hasattr(ctx.runner, "pull_workspace"):
            # the vm guest keeps its own copy of the tree, nothing is synced back to the project folder
            hint = " (the vm backend does not sync guest files back to the project, write the file with write_file instead)"
        raise ValueError(f"no such file: {rel}{hint}")
    if not target.is_file():
        raise ValueError(f"not a file: {rel}")
    note = str(args.get("note", "")).strip()[:MAX_NOTE_CHARS]
    size = target.stat().st_size
    mime = guess_mime(target)
    payload = {
        "path": rel, "name": target.name, "bytes": size, "mime": mime, "sha256": _digest(target),
        "note": redact(note), "preview": make_preview(target, mime, size),
    }
    ctx.notify("file_shared", payload)
    return f"shared with the person: {rel} ({_human(size)}, {mime}). do not paste its contents again"


def register_share(registry: Registry) -> None:
    registry.add(Tool(
        "send_file", "give the person a file from the project as a card they can open (a report, an image, an archive)",
        {"path": Param(str, "relative file path"), "note": Param(str, "one line about the file", False)}, _send_file))
