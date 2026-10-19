"""git subprocess wrapper, no pygit2 so tests run anywhere git exists."""

from __future__ import annotations

import subprocess
from pathlib import Path


class GitError(RuntimeError):
    # typed git failure with the failing argv attached
    def __init__(self, message: str, argv: list[str] | None = None):
        super().__init__(message)
        self.argv = argv or []


def _git_hash(path: Path) -> str:
    # blob hash of a working file, matches rev-parse <branch>:<path> when identical
    import hashlib

    header = f"blob {path.stat().st_size}\0".encode()
    return hashlib.sha1(header + path.read_bytes()).hexdigest()


class GitBus:
    # thin wrapper over the git cli, one method per bus operation
    def __init__(self, root: str | Path):
        # root must be inside a git repo, we never init one implicitly
        self.root = Path(root).resolve()

    def _run(self, *argv: str, cwd: str | Path | None = None) -> str:
        # single choke point for subprocess, raises GitError with stderr
        completed = subprocess.run(
            ["git", *argv],
            cwd=str(cwd or self.root),
            capture_output=True,
            text=True,
            timeout=60,
        )
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout).strip()[:800]
            raise GitError(f"git {' '.join(argv)} failed: {detail}", list(argv))
        return completed.stdout

    def is_repo(self) -> bool:
        # cheap check used by cli to fail early with a hint
        try:
            self._run("rev-parse", "--git-dir")
            return True
        except GitError:
            return False

    def branch_exists(self, name: str) -> bool:
        # verify-ref is quieter than parsing branch --list output
        try:
            self._run("show-ref", "--verify", "--quiet", f"refs/heads/{name}")
            return True
        except GitError:
            return False

    def current_branch(self) -> str:
        # abbreviated ref, works on normal branches, errors on detached head
        return self._run("rev-parse", "--abbrev-ref", "HEAD").strip()

    def create_branch(self, name: str, base: str = "HEAD") -> str:
        # idempotent create, existing branch is fine, we just reuse it
        if self.branch_exists(name):
            return name
        self._run("branch", name, base)
        return name

    def worktree_list(self) -> list[dict[str, str]]:
        # parse porcelain output into small dicts, tolerant of git version skew
        out = self._run("worktree", "list", "--porcelain")
        entries: list[dict[str, str]] = []
        current: dict[str, str] = {}
        for line in out.splitlines():
            if not line.strip():
                if current:
                    entries.append(current)
                    current = {}
                continue
            key, _, value = line.partition(" ")
            current[key] = value.strip()
        if current:
            entries.append(current)
        return entries

    def worktree_add(self, path: str | Path, branch: str) -> Path:
        # attach existing branch or create it, detached worktrees are banned here
        target = Path(path).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        if self.branch_exists(branch):
            self._run("worktree", "add", str(target), branch)
        else:
            self._run("worktree", "add", "-b", branch, str(target))
        return target

    def worktree_remove(self, path: str | Path, force: bool = False) -> None:
        # remove worktree entry, force drops dirty trees when the user insists
        argv = ["worktree", "remove", str(path)]
        if force:
            argv.append("--force")
        self._run(*argv)
        # prune stale metadata so list stays truthful
        try:
            self._run("worktree", "prune")
        except GitError:
            pass

    def is_dirty(self, path: str | Path) -> bool:
        # tracked modifications only, untracked scratch never blocks a merge
        for line in self.status_short(path).splitlines():
            if not line.startswith("??"):
                return True
        return False

    def clear_identical_untracked(self, path: str | Path, branch: str) -> list[str]:
        # untracked files identical to the branch version are safe to drop,
        # otherwise checkout/merge would refuse to overwrite them
        root = Path(path)
        removed: list[str] = []
        for line in self.status_short(path).splitlines():
            if not line.startswith("??"):
                continue
            rel = line[3:].strip().strip('"')
            # directories listed with a trailing slash are never safe-dropped
            if rel.endswith("/") or not (root / rel).is_file():
                continue
            try:
                blob = self._run("rev-parse", f"{branch}:{rel}", cwd=path).strip()
            except GitError:
                continue
            if _git_hash(root / rel) == blob:
                (root / rel).unlink()
                removed.append(rel)
        return removed

    def status_short(self, path: str | Path) -> str:
        # porcelain v1, empty string means clean tree; only the tail is stripped, the first line
        # may start with a space (" M file") and callers slice fixed columns
        return self._run("status", "--short", cwd=path).rstrip()

    def reset_worktree(self, path: str | Path, keep: tuple[str, ...] = (".harness",)) -> None:
        # drop uncommitted edits and untracked files back to HEAD, harness state under `keep` is left alone
        excludes = [f":(exclude){k}" for k in keep]
        self._run("reset", "-q", "HEAD", "--", ".", *excludes, cwd=path)
        self._run("checkout", "HEAD", "--", ".", *excludes, cwd=path)
        self._run("clean", "-fdq", *[a for k in keep for a in ("-e", k)], cwd=path)

    def add_all(self, path: str | Path) -> None:
        # stage everything including deletions, worker owns the whole tree
        self._run("add", "-A", cwd=path)

    def commit(self, path: str | Path, message: str) -> str:
        # commit staged changes, returns the new sha
        self._run("commit", "-m", message, cwd=path)
        return self._run("rev-parse", "HEAD", cwd=path).strip()

    def log_subjects(self, path: str | Path, base: str, head: str, limit: int = 20) -> list[str]:
        # one-line subjects for pr summaries, newest first
        out = self._run("log", f"--format=%s", f"{base}..{head}", f"--max-count={limit}", cwd=path)
        return [line for line in (s.strip() for s in out.splitlines()) if line]

    def diff_stat(self, path: str | Path, base: str, head: str) -> str:
        # shortstat for the pr manifest, empty when branches are identical
        out = self._run("diff", "--shortstat", f"{base}...{head}", cwd=path)
        return out.strip()

    def diff_files(self, path: str | Path, base: str, head: str) -> list[str]:
        # changed file list for the manifest and the secrets scan
        out = self._run("diff", "--name-only", f"{base}...{head}", cwd=path)
        return [line for line in (s.strip() for s in out.splitlines()) if line]

    def diff_full(self, path: str | Path, base: str, head: str, max_bytes: int = 200000) -> str:
        # full unified diff, truncated so giant blobs never flood the reviewer
        out = self._run("diff", f"{base}...{head}", "--", cwd=path)
        return out[:max_bytes]
