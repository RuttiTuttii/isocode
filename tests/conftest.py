"""keep tests away from the real Claude Code, Codex and agents folders of whoever runs them."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolated_skill_homes(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    base = tmp_path_factory.mktemp("nohome")
    monkeypatch.setenv("HARNESS_CLAUDE_HOME", str(base / "claude"))
    monkeypatch.setenv("HARNESS_AGENTS_HOME", str(base / "agents"))
    monkeypatch.setenv("CODEX_HOME", str(base / "codex"))
