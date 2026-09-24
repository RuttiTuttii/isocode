"""concurrency pool, semaphore per provider so we respect rate limits."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


class ConcurrencyPool:
    # one semaphore per key, so slow providers do not block fast ones
    def __init__(self, default_limit: int = 3):
        # validate early, a zero limit would deadlock everything
        if default_limit <= 0:
            raise ValueError("default_limit must be positive")
        self._default_limit = default_limit
        self._semaphores: dict[str, threading.Semaphore] = {}
        self._async_semaphores: dict[str, asyncio.Semaphore] = {}
        self._lock = threading.Lock()

    def _semaphore(self, key: str, limit: int | None = None) -> threading.Semaphore:
        # lazy-create semaphores, guarded by a lock for thread safety
        with self._lock:
            sem = self._semaphores.get(key)
            if sem is None:
                sem = threading.Semaphore(limit or self._default_limit)
                self._semaphores[key] = sem
            return sem

    def run(self, key: str, func: Callable[[], T], limit: int | None = None) -> T:
        # sync wrapper, blocks the thread but never exceeds the cap
        sem = self._semaphore(key, limit)
        with sem:
            return func()

    def _async_semaphore(self, key: str, limit: int | None = None) -> asyncio.Semaphore:
        # async variant needs its own semaphore type, do not mix them
        sem = self._async_semaphores.get(key)
        if sem is None:
            sem = asyncio.Semaphore(limit or self._default_limit)
            self._async_semaphores[key] = sem
        return sem

    async def arun(self, key: str, func: Callable[[], T], limit: int | None = None) -> T:
        # for asyncio callers, same idea, just await the slot
        sem = self._async_semaphore(key, limit)
        async with sem:
            if asyncio.iscoroutinefunction(func):
                return await func()  # type: ignore[no-any-return]
            return func()
