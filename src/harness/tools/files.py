"""project file names for @mention completion: a ranked, capped list, never file contents."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from harness.sandbox.worker import _is_protected_path
from harness.tools.fs import SKIP_DIRS

MAX_VISITED = 8000
MAX_RESULTS = 20


def complete_files(root: Path, query: str, limit: int = MAX_RESULTS) -> list[dict[str, Any]]:
    # folders end with /, protected files and vendored folders are never offered, the walk stops at a fixed size
    root = root.resolve()
    needle = query.strip().lower().lstrip("@")
    found: list[tuple[int, int, str, str, int]] = []
    visited = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        rel_dir = Path(dirpath).relative_to(root).as_posix()
        names = [(d + "/", "dir") for d in dirnames] + [(f, "file") for f in sorted(filenames)]
        for name, kind in names:
            visited += 1
            if visited > MAX_VISITED:
                break
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            if _is_protected_path(rel.rstrip("/")):
                continue
            low = rel.lower()
            base = name.lower().rstrip("/")
            if needle and needle not in low:
                continue
            # a name that starts with the query beats one that only contains it, and shallow paths beat deep ones
            rank = 0 if not needle else 0 if base.startswith(needle) else 1 if needle in base else 2
            size = 0
            if kind == "file":
                try:
                    size = (Path(dirpath) / name).stat().st_size
                except OSError:
                    pass
            found.append((rank, rel.count("/"), rel, kind, size))
        if visited > MAX_VISITED:
            break
    found.sort(key=lambda r: (r[0], r[1], r[2]))
    return [{"path": rel, "kind": kind, "bytes": size} for _, _, rel, kind, size in found[:limit]]
