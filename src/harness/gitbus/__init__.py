"""git-bus package, git as the coordination bus between agents."""

from harness.gitbus.commits import build_commit_message, parse_trailers
from harness.gitbus.manager import GitBus, GitError

__all__ = ["GitBus", "GitError", "build_commit_message", "parse_trailers"]
