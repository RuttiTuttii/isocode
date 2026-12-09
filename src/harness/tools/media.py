"""read_file for pictures and pdf: a picture goes to the model as an image part, a pdf as text when pypdf is installed."""

from __future__ import annotations

import base64
import struct
from pathlib import Path

from harness.providers.base import ImagePart
from harness.tools.registry import ToolContext

# anthropic refuses pictures over 5 MB, the others are not more generous
MAX_IMAGE_BYTES = 5 * 1024 * 1024
# pictures that can ride along in one step, more would blow the context for little gain
MAX_STEP_IMAGES = 4
MAX_PDF_BYTES = 30 * 1024 * 1024
MAX_PDF_PAGES = 200


def human_size(n: int) -> str:
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n} B"


def image_size(data: bytes, mime: str) -> str:
    # width x height from the header, empty when the header is not understood: it is only a hint for the model
    try:
        if mime == "image/png" and len(data) >= 24:
            w, h = struct.unpack(">II", data[16:24])
            return f"{w}x{h}"
        if mime == "image/gif" and len(data) >= 10:
            w, h = struct.unpack("<HH", data[6:10])
            return f"{w}x{h}"
        if mime == "image/jpeg":
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                    i += 2
                    continue
                length = struct.unpack(">H", data[i + 2:i + 4])[0]
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return f"{w}x{h}"
                i += 2 + length
        if mime == "image/webp" and len(data) >= 30:
            kind = data[12:16]
            if kind == b"VP8X":
                return f"{int.from_bytes(data[24:27], 'little') + 1}x{int.from_bytes(data[27:30], 'little') + 1}"
            if kind == b"VP8 ":
                w, h = struct.unpack("<HH", data[26:30])
                return f"{w & 0x3FFF}x{h & 0x3FFF}"
            if kind == b"VP8L":
                bits = int.from_bytes(data[21:25], "little")
                return f"{(bits & 0x3FFF) + 1}x{((bits >> 14) & 0x3FFF) + 1}"
    except (struct.error, IndexError):
        pass
    return ""


def read_image(ctx: ToolContext, target: Path, rel: str, mime: str) -> str:
    size = target.stat().st_size
    if size > MAX_IMAGE_BYTES:
        raise ValueError(
            f"image {rel} is {human_size(size)}, over the {human_size(MAX_IMAGE_BYTES)} limit for pictures: "
            "downscale it first (for example with run and an image tool) and read the smaller copy"
        )
    if len(ctx.images) >= MAX_STEP_IMAGES:
        raise ValueError(f"at most {MAX_STEP_IMAGES} pictures per step, read the others in your next step")
    data = target.read_bytes()
    ctx.images.append(ImagePart(mime=mime, data=base64.b64encode(data).decode("ascii"), name=rel))
    dims = image_size(data, mime)
    detail = ", ".join(x for x in (mime, dims, human_size(len(data))) if x)
    return f"{rel}: picture ({detail}). it is attached to the next message, look at it there"


def pdf_lines(target: Path, rel: str) -> tuple[str, list[str]]:
    # text of a pdf, one page marker line before each page; pypdf is optional so the core stays light
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError(
            f"cannot read pdf {rel}: the optional package pypdf is not installed (pip install pypdf). "
            "ask the person to install it, or convert the file with a command line tool through run"
        ) from exc
    if target.stat().st_size > MAX_PDF_BYTES:
        raise ValueError(f"pdf {rel} is over {human_size(MAX_PDF_BYTES)}, too big to read as text")
    try:
        reader = PdfReader(str(target))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError(f"pdf {rel} is encrypted with a password")
        pages = list(reader.pages)
        lines: list[str] = []
        for number, page in enumerate(pages[:MAX_PDF_PAGES], 1):
            lines.append(f"[page {number}]")
            lines.extend((page.extract_text() or "").splitlines())
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"cannot read pdf {rel}: {type(exc).__name__}: {str(exc)[:200]}") from exc
    if not any(line.strip() and not line.startswith("[page ") for line in lines):
        raise ValueError(f"pdf {rel} has no text layer (a scan?), it cannot be read as text")
    note = f", first {MAX_PDF_PAGES} read" if len(pages) > MAX_PDF_PAGES else ""
    return f"{rel} (pdf, {len(pages)} pages{note}, {len(lines)} lines of text)", lines
