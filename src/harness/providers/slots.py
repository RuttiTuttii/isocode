"""cross-process request slots: a provider's concurrency cap holds across every harness process on the machine.

The in-process semaphore (pool.py) cannot see a second `harness` process (another task, the desktop app's
sidecar next to a worker). Slots are lock files, one per allowed request; the OS drops a lock when its owner dies,
so a crashed process never leaves a slot stuck.
"""

from __future__ import annotations

import contextlib
import os
import re
import time
from collections.abc import Iterator
from pathlib import Path

try:  # posix
    import fcntl

    def _try_lock(fd: int) -> bool:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

except ImportError:  # windows
    import msvcrt

    def _try_lock(fd: int) -> bool:
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False


class SlotTimeout(RuntimeError):
    pass


class FileSlots:
    def __init__(self, root: str | Path, poll_s: float = 0.2):
        self.root = Path(root)
        self.poll_s = poll_s

    @contextlib.contextmanager
    def hold(self, name: str, limit: int, timeout_s: float = 900.0) -> Iterator[int]:
        """Block until one of `limit` slots for `name` is free, hold it for the with-block. Yields the slot index."""
        safe = re.sub(r"[^A-Za-z0-9_.-]", "_", name) or "provider"
        folder = self.root / safe
        folder.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + timeout_s
        while True:
            for index in range(max(1, limit)):
                fd = os.open(folder / f"{index}.lock", os.O_RDWR | os.O_CREAT, 0o600)
                if _try_lock(fd):
                    try:
                        yield index
                    finally:
                        os.close(fd)  # closing the descriptor releases the lock
                    return
                os.close(fd)
            if time.monotonic() >= deadline:
                raise SlotTimeout(f"no free request slot for {name!r} (limit {limit}) after {timeout_s:.0f}s")
            time.sleep(self.poll_s)
