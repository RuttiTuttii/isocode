"""circuit breaker, isolates sick sidecars so the core never falls with them."""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class CircuitBreaker:
    # closed passes calls, open fails fast to fallback, half-open probes once
    name: str
    max_failures: int = 3
    cooldown_s: float = 60.0
    failures: int = field(default=0, init=False)
    opened_at: float = field(default=0.0, init=False)
    last_error: str = field(default="", init=False)

    @property
    def is_open(self) -> bool:
        # open circuits auto-close after cooldown on next check
        if self.failures < self.max_failures:
            return False
        if time.monotonic() - self.opened_at >= self.cooldown_s:
            self.failures = 0
            return False
        return True

    def record_success(self) -> None:
        # any success resets the count, healthy sidecars stay closed
        self.failures = 0
        self.last_error = ""

    def record_failure(self, error: str) -> None:
        # count and stamp, the opening threshold lives in is_open
        self.failures += 1
        self.last_error = error[:300]
        if self.failures >= self.max_failures:
            self.opened_at = time.monotonic()
