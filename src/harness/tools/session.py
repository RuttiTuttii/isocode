"""everything one running chat owns, so the terminal chat and the event stream can share one assembly."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from harness.skills import SkillManager
from harness.tools.chats import ChatStore
from harness.tools.jobs import JobManager
from harness.tools.loop import ChatLoop
from harness.tools.registry import Registry


@dataclass
class ChatSession:
    loop: ChatLoop
    registry: Registry
    runner: Any
    jobs: JobManager
    manager: Any
    skills: SkillManager
    commands: dict[str, tuple[str, str]]
    chats: ChatStore | None
    session_id: str
    provider: str
    mode: str

    def close(self) -> None:
        # background jobs first, they run inside the runner that is stopped last
        self.jobs.close()
        self.manager.close()
        try:
            self.runner.stop()
        except Exception:
            pass
