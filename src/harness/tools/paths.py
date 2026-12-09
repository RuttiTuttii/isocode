"""move_path and delete_path: rename or remove inside the project, control state and secrets stay out of reach."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from harness.sandbox.worker import _is_protected_path
from harness.tools.registry import Param, Registry, Tool, ToolContext

_CONTROL = {".git", ".harness"}


def _protected(rel: str) -> bool:
    parts = rel.split("/")
    return _is_protected_path(rel) or any(p in _CONTROL for p in parts)


def _entry(ctx: ToolContext, arg: str) -> tuple[Path, str]:
    # the entry itself, not what a symlink points to: moving or deleting a link must never touch its target.
    # only the folder that holds the entry is resolved, and that one has to stay inside the project
    if not arg or "\0" in arg:
        raise ValueError("empty path")
    root = ctx.root.resolve()
    lexical = Path(os.path.normpath(root / arg))
    if lexical == root:
        raise ValueError("the project root itself cannot be moved or deleted")
    parent = lexical.parent.resolve()
    if parent != root and root not in parent.parents:
        raise ValueError(f"path outside the worktree: {arg}")
    target = parent / lexical.name
    rel = target.relative_to(root).as_posix()
    if _protected(rel):
        raise ValueError(f"protected path: {rel}")
    return target, rel


def _forget(ctx: ToolContext, rel: str) -> None:
    for key in [k for k in ctx.reads if k == rel or k.startswith(rel + "/")]:
        del ctx.reads[key]


def _move_path(ctx: ToolContext, args: dict[str, Any]) -> str:
    src, src_rel = _entry(ctx, args["src"])
    dst, dst_rel = _entry(ctx, args["dst"])
    if not os.path.lexists(src):
        raise ValueError(f"source does not exist: {src_rel}")
    if os.path.lexists(dst):
        raise ValueError(f"destination already exists: {dst_rel}, delete it first or pick another name")
    if dst_rel == src_rel or dst_rel.startswith(src_rel + "/"):
        raise ValueError(f"cannot move {src_rel} into itself")
    if dst.parent.exists() and not dst.parent.is_dir():
        raise ValueError(f"not a directory: {dst.parent.relative_to(ctx.root.resolve()).as_posix()}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dst))
    # a file moved after reading stays editable at its new path: the content did not change
    for key in [k for k in ctx.reads if k == src_rel or k.startswith(src_rel + "/")]:
        ctx.reads[dst_rel + key[len(src_rel):]] = ctx.reads.pop(key)
    return f"moved {src_rel} to {dst_rel}"


def _delete_path(ctx: ToolContext, args: dict[str, Any]) -> str:
    target, rel = _entry(ctx, args["path"])
    recursive = args.get("recursive", False)
    if not os.path.lexists(target):
        raise ValueError(f"path does not exist: {rel}")
    if target.is_symlink() or not target.is_dir():
        target.unlink()
        _forget(ctx, rel)
        return f"deleted {rel}"
    if not recursive:
        raise ValueError(f"{rel} is a directory: pass recursive=true to delete it with everything inside")
    count = 0
    root = ctx.root.resolve()
    for dirpath, dirnames, filenames in os.walk(target):
        for name in dirnames + filenames:
            inner = (Path(dirpath) / name).relative_to(root).as_posix()
            if _protected(inner):
                raise ValueError(f"{rel} contains a protected path ({inner}), nothing was deleted")
        count += len(filenames)
    shutil.rmtree(target)
    _forget(ctx, rel)
    return f"deleted directory {rel} ({count} files)"


def register_paths(registry: Registry) -> None:
    registry.add(Tool("move_path", "move or rename a file or folder inside the project, the destination must not exist",
                      {"src": Param(str, "relative path"), "dst": Param(str, "new relative path")}, _move_path))
    registry.add(Tool("delete_path", "delete a file, or a folder with recursive=true. cannot be undone, checkpoint first if unsure",
                      {"path": Param(str, "relative path"), "recursive": Param(bool, "required for folders", False)}, _delete_path))
