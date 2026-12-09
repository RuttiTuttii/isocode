"""files the person attaches to a message: checked, saved under .harness/uploads, turned into what the model gets."""

from __future__ import annotations

import base64
import binascii
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness.providers.base import ImagePart
from harness.tools.inputs import InputError

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 25 * 1024 * 1024
MAX_FILES = 10
# a text file bigger than this is treated like a binary one: the model reads it with tools
MAX_TEXT_BYTES = 200 * 1024
UPLOADS = ".harness/uploads"
MAX_NAME_CHARS = 100
_UNSAFE = re.compile(r"[^\w.\- ()\[\]]", re.UNICODE)


@dataclass
class Prepared:
    # what one message with attachments turns into
    extra_text: str = ""
    images: list[ImagePart] = field(default_factory=list)
    saved: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def sanitize_name(raw: str) -> str:
    # no folders, no control characters, no leading dots; an empty result gets a neutral name
    name = raw.replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = _UNSAFE.sub("_", name).strip(" .")
    if len(name) > MAX_NAME_CHARS:
        stem, dot, ext = name.rpartition(".")
        name = (stem[: MAX_NAME_CHARS - len(ext) - 1] + "." + ext) if dot and len(ext) < 16 else name[:MAX_NAME_CHARS]
    return name or "file"


def sniff_image(data: bytes) -> str:
    # the mime comes from the bytes, a wrong label from the browser cannot make a text file an image
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def decode_text(data: bytes) -> str | None:
    # utf-8 without NUL bytes and not too big, anything else is a binary file for the model
    if len(data) > MAX_TEXT_BYTES or b"\0" in data:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def human_size(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n} B"


def parse_attachments(raw: Any) -> list[tuple[str, str, bytes]]:
    # (name, declared mime, bytes) from the command field; any limit hit rejects the whole message
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise InputError("attachments must be a list")
    if len(raw) > MAX_FILES:
        raise InputError(f"too many attachments: {len(raw)}, at most {MAX_FILES}")
    out: list[tuple[str, str, bytes]] = []
    total = 0
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict) or not isinstance(item.get("data"), str):
            raise InputError(f"attachment {i} needs name, mime and base64 data")
        name = str(item.get("name") or f"file{i}")
        try:
            data = base64.b64decode(item["data"], validate=True)
        except (binascii.Error, ValueError) as exc:
            raise InputError(f"attachment {name}: data is not valid base64") from exc
        if len(data) > MAX_FILE_BYTES:
            raise InputError(f"attachment {name} is {human_size(len(data))}, the limit is {human_size(MAX_FILE_BYTES)} per file")
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise InputError(f"attachments are over {human_size(MAX_TOTAL_BYTES)} together")
        out.append((name, str(item.get("mime") or ""), data))
    return out


def uploads_dir(root: Path, chat: str) -> Path:
    # chat ids look like chat:1a2b3c4d, a colon is not welcome in a folder name on every system
    folder = re.sub(r"[^\w.-]", "-", chat) if chat else f"session-{uuid.uuid4().hex[:8]}"
    return Path(root).resolve() / UPLOADS / folder


def _save(folder: Path, root: Path, name: str, data: bytes) -> Path:
    # a name taken by an earlier upload gets a numeric suffix; exclusive create so nothing is overwritten
    folder.mkdir(parents=True, exist_ok=True)
    if Path(root).resolve() not in folder.resolve().parents:
        # a symlinked .harness or uploads folder must not lead out of the project
        raise InputError("uploads folder resolves outside the project")
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    for n in range(1, 1000):
        candidate = name if n == 1 else f"{stem}-{n}{'.' + ext if ext else ''}"
        path = folder / candidate
        try:
            with path.open("xb") as handle:
                handle.write(data)
            return path
        except FileExistsError:
            continue
    raise InputError(f"cannot find a free name for {name}")


def prepare(root: Path, chat: str, raw: Any) -> Prepared:
    # validates, saves every file and builds the text and pictures for the model
    files = parse_attachments(raw)
    result = Prepared()
    if not files:
        return result
    folder = uploads_dir(root, chat)
    blocks: list[str] = []
    for name, declared, data in files:
        path = _save(folder, root, sanitize_name(name), data)
        rel = path.relative_to(Path(root).resolve()).as_posix()
        size = human_size(len(data))
        mime = sniff_image(data)
        text = None if mime else decode_text(data)
        if mime:
            result.images.append(ImagePart(mime=mime, data=_b64(data), name=path.name))
            blocks.append(f"[attached image {path.name}, {mime}, {size}, saved to {rel}]")
            kind = "image"
        elif text is not None:
            blocks.append(f"[attached file {path.name}, saved to {rel}]\n{text}")
            kind = "text"
        else:
            blocks.append(f"[attached file {path.name}, {size}, saved to {rel}; binary, inspect it with shell commands]")
            kind = "binary"
        result.saved.append({"name": path.name, "path": rel, "size": len(data), "kind": kind, "mime": mime or declared})
        result.notes.append(f"saved {rel}")
    result.extra_text = "\n\n".join(blocks)
    return result


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")
