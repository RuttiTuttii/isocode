"""project files for the ui: @mention completion (names only) and open or reveal in the system app."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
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


# ---- open and reveal: hand a project file to the system, never anything outside the project ----

# files an opener may start as a program: opening them is refused, reveal still works
RUNNABLE_SUFFIXES = {
    ".exe", ".bat", ".cmd", ".com", ".scr", ".msi", ".msp", ".lnk", ".pif", ".ps1", ".psm1", ".vbs", ".vbe",
    ".wsf", ".wsh", ".hta", ".cpl", ".reg", ".jar", ".sh", ".bash", ".command", ".desktop", ".app", ".appimage",
    ".run", ".bin", ".workflow", ".action", ".scpt", ".terminal", ".url", ".webloc",
}
ACTIONS = ("open", "reveal")
SPAWN_WAIT_S = 2.0


class FileOpenError(ValueError):
    # the path or the platform refused, the message is shown to the person as is
    pass


def resolve_project_path(root: Path, rel: str) -> tuple[Path, str]:
    # resolve first, then compare: ".." and symlinks that leave the project both end up outside
    if not rel or "\0" in rel:
        raise FileOpenError("empty path")
    base = root.resolve()
    target = (base / rel).resolve()
    if target == base or base not in target.parents:
        raise FileOpenError(f"path outside the project: {rel}")
    if not target.exists():
        raise FileOpenError(f"no such file: {rel}")
    return target, target.relative_to(base).as_posix()


def _executable(target: Path) -> bool:
    # an executable bit without a known suffix still runs: macOS open hands such a file to Terminal
    if os.name == "nt" or not target.is_file():
        return False
    try:
        return bool(target.stat().st_mode & 0o111)
    except OSError:
        return True


def _reveal_dir(target: Path) -> Path:
    return target if target.is_dir() else target.parent


def plan_open(action: str, target: Path, platform: str | None = None) -> tuple[list[str] | None, str]:
    # (argv, opener name) for the platform; argv None means os.startfile on windows
    plat = platform or sys.platform
    if action not in ACTIONS:
        raise FileOpenError(f"unknown action: {action}")
    if action == "open" and (target.suffix.lower() in RUNNABLE_SUFFIXES or _executable(target)):
        raise FileOpenError(f"{target.name} can run as a program, it is not opened from here: use reveal and start it yourself")
    if plat.startswith("darwin"):
        return (["open", "-R", str(target)] if action == "reveal" else ["open", str(target)]), "open"
    if plat.startswith("win") or plat == "cygwin":
        if action == "reveal":
            # explorer wants the select flag and the path in one argument and exits with 1 even on success
            return ["explorer", f"/select,{target}"], "explorer"
        return None, "startfile"
    # linux and the rest: xdg-open, a folder goes through gio when it is there
    if action == "reveal":
        folder = str(_reveal_dir(target))
        if shutil.which("gio"):
            return ["gio", "open", folder], "gio"
        return ["xdg-open", folder], "xdg-open"
    return ["xdg-open", str(target)], "xdg-open"


def _spawn(argv: list[str] | None, target: Path, action: str) -> None:
    # detached, output dropped: the app the file opens in must outlive this process
    if argv is None:
        os.startfile(str(target))  # type: ignore[attr-defined]  # windows only
        return
    kwargs: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    try:
        proc = subprocess.Popen(argv, **kwargs)
    except OSError as exc:
        raise FileOpenError(f"{argv[0]} could not start: {exc}") from exc
    try:
        code = proc.wait(timeout=SPAWN_WAIT_S)
    except subprocess.TimeoutExpired:
        # still running after two seconds means a viewer took the file, that is a success
        return
    # explorer /select reports 1 on success
    if code != 0 and not (argv[0] == "explorer" and code == 1):
        raise FileOpenError(f"{argv[0]} failed with code {code}")


def open_project_file(root: Path, rel: str, action: str, platform: str | None = None) -> dict[str, Any]:
    # the whole command: resolve inside the project, plan for the platform, start it
    target, clean = resolve_project_path(root, rel)
    argv, opener = plan_open(action, target, platform)
    _spawn(argv, target, action)
    return {"action": action, "path": clean, "opener": opener}
