"""values of the project's secret files, masked in everything a tool hands back to the model."""

from __future__ import annotations

import re
from pathlib import Path

MIN_LEN = 8
MASK = "[secret from {name}]"


def _looks_secret(value: str) -> bool:
    # a plain lowercase word (development, postgres) is a setting, a key has digits, case or symbols in it
    return len(value) >= MIN_LEN and not re.fullmatch(r"[a-z]+", value)


def secret_values(root: str | Path) -> dict[str, str]:
    """value -> file it came from, longest first, for .env, .env.* and .harness/secrets.env of the project."""
    root = Path(root)
    found: dict[str, str] = {}
    files = sorted(root.glob(".env")) + sorted(root.glob(".env.*")) + [root / ".harness" / "secrets.env"]
    for path in files:
        try:
            if not path.is_file() or path.stat().st_size > 200_000:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            value = line.split("=", 1)[1].strip().strip("\"'")
            if _looks_secret(value):
                found.setdefault(value, path.name)
    return dict(sorted(found.items(), key=lambda kv: -len(kv[0])))


def mask_values(text: str, values: dict[str, str]) -> str:
    for value, name in values.items():
        if value in text:
            text = text.replace(value, MASK.format(name=name))
    return text
