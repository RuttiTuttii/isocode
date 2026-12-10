"""control files of a project that sandboxed code must not change: they decide how the next run is isolated.

config.yaml says which sandbox runs and whether it has a network; a script inside the sandbox that rewrites it would
switch isolation off for the next chat. the wasm sandbox maps the whole project read-write, so the guard reads these
files before a command and puts back whatever the command changed, created or deleted.
"""

from __future__ import annotations

import os
from pathlib import Path

# relative to the project root; hooks run on the host at the person's next git commit
CONTROL_FILES = ("config.yaml", "config.yml", ".harness/secrets.env", ".git/config")
CONTROL_DIRS = (".git/hooks",)


def _snapshot(root: Path) -> dict[str, bytes | None]:
    state: dict[str, bytes | None] = {}
    for rel in CONTROL_FILES:
        path = root / rel
        state[rel] = path.read_bytes() if path.is_file() and not path.is_symlink() else None
    for rel_dir in CONTROL_DIRS:
        folder = root / rel_dir
        if folder.is_dir():
            for path in folder.iterdir():
                if path.is_file() and not path.is_symlink():
                    state[f"{rel_dir}/{path.name}"] = path.read_bytes()
    return state


class ControlGuard:
    """snapshot before a sandboxed command, restore after it; returns the names it had to put back."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.before: dict[str, bytes | None] = {}

    def __enter__(self) -> ControlGuard:
        self.before = _snapshot(self.root)
        self.reverted: list[str] = []
        return self

    def __exit__(self, *_exc: object) -> None:
        self.reverted = self.restore()

    def restore(self) -> list[str]:
        after = _snapshot(self.root)
        changed: list[str] = []
        for rel in sorted(set(self.before) | set(after)):
            old, new = self.before.get(rel), after.get(rel)
            path = self.root / rel
            # a symlink planted in place of a control file counts as a change too
            if old == new and not (old is None and path.is_symlink()):
                continue
            changed.append(rel)
            try:
                if path.is_symlink() or (old is None and path.exists()):
                    path.unlink()
                if old is not None:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_name(path.name + ".isocode-restore")
                    tmp.write_bytes(old)
                    os.replace(tmp, path)
            except OSError:
                pass
        return changed

    def note(self) -> str:
        if not self.reverted:
            return ""
        return f"\n[sandbox: changes to protected files were reverted: {', '.join(self.reverted)}]\n"
