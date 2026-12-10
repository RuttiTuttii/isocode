"""git tools: status, diff, log, commit and checkpoints, run on the host with hooks and external programs off."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from typing import Any

# same protected list as the plan-based worker: control state and secrets never enter a commit or a snapshot
from harness.sandbox.worker import _is_protected_path
from harness.stream import redact
from harness.tools.fs import _guarded
from harness.tools.registry import Param, Registry, Tool, ToolContext

# a repository can carry hooks and config that start programs (core.hooksPath, core.fsmonitor, diff.external),
# so every call switches them off instead of trusting the repo
_HARDEN = ["-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false", "-c", "core.pager=cat",
           "-c", "core.quotePath=false"]
_IDENTITY = {"GIT_AUTHOR_NAME": "isocode", "GIT_AUTHOR_EMAIL": "isocode@localhost",
             "GIT_COMMITTER_NAME": "isocode", "GIT_COMMITTER_EMAIL": "isocode@localhost"}
_REF = re.compile(r"^[\w./~^@{}-]{1,100}$")
_CKPT = re.compile(r"^cp\d+$")
CKPT_PREFIX = "refs/isocode/checkpoints/"
# what a snapshot never captures, mirrors _is_protected_path plus the harness state folder
# a literal ":(exclude).harness" names an ignored path, and git add fails on it when .gitignore lists .harness/
_SNAPSHOT_EXCLUDES = [":(exclude,glob)**/.harness/**", ":(exclude,glob)**/.env", ":(exclude,glob)**/.env.*",
                      ":(exclude,glob)**/config.yaml", ":(exclude,glob)**/config.yml", ":(exclude,glob)**/*.db",
                      ":(exclude,glob)**/*.sqlite", ":(exclude,glob)**/*.sqlite3"]
MAX_COMMIT_FILES = 200
MAX_PREVIEW_LINES = 300


def _git(ctx: ToolContext, *argv: str, env: dict[str, str] | None = None, input_text: str | None = None,
         literal: bool = True) -> str:
    # literal pathspecs: a file named *.py or :(top) is a name, never a pattern or a magic prefix
    # english messages: the model reads them, and tests on a localized machine stay stable
    full_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", "LANGUAGE": "C", **(env or {})}
    prefix = ["--literal-pathspecs"] if literal else []
    try:
        proc = subprocess.run(["git", *_HARDEN, *prefix, *argv], cwd=ctx.root, capture_output=True, text=True,
                              timeout=60, env=full_env, input=input_text)
    except FileNotFoundError as exc:
        raise ValueError("git is not installed or not on PATH") from exc
    if proc.returncode != 0:
        raise ValueError(f"git {argv[0]} failed: {(proc.stderr or proc.stdout).strip()[:500]}")
    return proc.stdout


def _skip(rel: str) -> bool:
    return _is_protected_path(rel) or rel == ".harness" or rel.startswith(".harness/")


def _shown(ctx: ToolContext, cmd: str, text: str) -> str:
    # long output goes to the store so show_user can quote it, the model gets a numbered head
    if not text.strip():
        return "(empty)"
    entry = ctx.store.put(cmd, text, exit_code=0)
    total = len(entry.lines)
    head = ctx.store.numbered(entry.id, 1, min(total, MAX_PREVIEW_LINES))
    cut = f"\n[cut at {MAX_PREVIEW_LINES} lines, read more with read_output {entry.id}]" if total > MAX_PREVIEW_LINES else ""
    return f"{entry.id} ({total} lines)\n{head}{cut}"


def _ref_arg(value: str, what: str) -> str:
    # a value that starts with a dash would be read by git as an option
    if value.startswith("-") or not _REF.match(value):
        raise ValueError(f"bad {what}: {value!r}")
    return value


def _status(ctx: ToolContext, args: dict[str, Any]) -> str:
    return _git(ctx, "status", "--short", "--branch").rstrip() or "(clean)"


def _diff(ctx: ToolContext, args: dict[str, Any]) -> str:
    argv = ["diff", "--no-ext-diff", "--no-textconv"]
    if args.get("staged"):
        argv.append("--staged")
    if "base" in args:
        argv.append(_ref_arg(args["base"], "base"))
    argv.append("--")
    if "path" in args:
        _, rel = _guarded(ctx, args["path"])
        argv.append(rel)
    return _shown(ctx, "git " + " ".join(argv), _git(ctx, *argv))


def _log(ctx: ToolContext, args: dict[str, Any]) -> str:
    limit = args.get("limit", 10)
    if not 1 <= limit <= 50:
        raise ValueError("limit must be 1..50")
    argv = ["log", "--oneline", "--decorate", f"--max-count={limit}", "--"]
    if "path" in args:
        _, rel = _guarded(ctx, args["path"])
        argv.append(rel)
    return _git(ctx, *argv).rstrip() or "(no commits)"


def _commit(ctx: ToolContext, args: dict[str, Any]) -> str:
    message = args["message"].strip()
    paths = args["paths"]
    if not message or len(message) > 500 or "\0" in message:
        raise ValueError("message must be 1..500 chars")
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
        raise ValueError("paths must be a non-empty list of file or folder paths, no commit -a")
    rels = []
    for p in paths:
        _, rel = _guarded(ctx, p)
        if rel == ".":
            raise ValueError("name the files or folders to commit, not the whole tree")
        rels.append(rel)
    # expand folders ourselves so a protected file inside one can never ride along
    listed = _git(ctx, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *rels).split("\0")
    files = sorted({f for f in listed if f and not _skip(f)})
    if not files:
        raise ValueError("nothing to commit for those paths")
    if len(files) > MAX_COMMIT_FILES:
        raise ValueError(f"{len(files)} files, commit in parts of at most {MAX_COMMIT_FILES}")
    # a file is refused by what it holds, not only by its name: keys and tokens never go into history
    leaking = [f for f in files if _holds_secret(ctx.root / f)]
    if leaking:
        raise ValueError(f"these files look like they hold a key or a token, not committed: {', '.join(leaking[:10])}; "
                         "take the secret out (an env variable) or let the person commit them")
    _git(ctx, "add", "--", *files)
    try:
        _git(ctx, "commit", "--no-verify", "-m", message, "--", *files)
    except ValueError:
        # an add without a commit must not leave staged files behind
        _git(ctx, "reset", "-q", "--", *files)
        raise
    return _git(ctx, "log", "-1", "--format=%h %s").strip() + f" ({len(files)} files)"


_PRIVATE_KEY = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----")
_TOKEN_LINE = re.compile(rb"(?im)^\s*(//[^\s]+/:)?_auth(token)?\s*=\s*\S+")


def _holds_secret(path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size > 2_000_000:
            return False
        data = path.read_bytes()
    except OSError:
        return False
    if _PRIVATE_KEY.search(data) or _TOKEN_LINE.search(data):
        return True
    text = data.decode("utf-8", errors="replace")
    return redact(text) != text


def _checkpoint_ids(ctx: ToolContext) -> list[str]:
    out = _git(ctx, "for-each-ref", "--format=%(refname)", CKPT_PREFIX)
    return sorted((r[len(CKPT_PREFIX):] for r in out.split() if r.startswith(CKPT_PREFIX)), key=lambda s: int(s[2:]))


def _snapshot(ctx: ToolContext, label: str) -> tuple[str, str]:
    # the snapshot is built in a throwaway index: the real index and the worktree are not touched
    ids = _checkpoint_ids(ctx)
    new_id = f"cp{int(ids[-1][2:]) + 1 if ids else 1}"
    try:
        head = _git(ctx, "rev-parse", "--verify", "HEAD").strip()
    except ValueError:
        head = ""
    with tempfile.TemporaryDirectory() as tmp:
        env = {"GIT_INDEX_FILE": os.path.join(tmp, "index")}
        if head:
            _git(ctx, "read-tree", "HEAD", env=env)
        # the excludes below are pathspec magic, so this one call is the only one that is not literal
        _git(ctx, "add", "-A", "--", ".", *_SNAPSHOT_EXCLUDES, env=env, literal=False)
        tree = _git(ctx, "write-tree", env=env).strip()
    parents = ["-p", head] if head else []
    commit = _git(ctx, "commit-tree", tree, *parents, "-m", f"checkpoint {new_id}: {label}", env=_IDENTITY).strip()
    _git(ctx, "update-ref", CKPT_PREFIX + new_id, commit)
    return new_id, commit


def _checkpoint(ctx: ToolContext, args: dict[str, Any]) -> str:
    label = args.get("label", "").strip()[:100] or "manual"
    new_id, commit = _snapshot(ctx, label)
    count = len([f for f in _git(ctx, "ls-tree", "-r", "--name-only", commit).splitlines() if f])
    ctx.notify("checkpoint_saved", {"checkpoint": new_id, "files": count})
    return f"saved {new_id} ({count} files), undo later with restore {new_id}"


def _restore(ctx: ToolContext, args: dict[str, Any]) -> str:
    target = args["id"].strip()
    if not _CKPT.match(target):
        raise ValueError(f"bad checkpoint id: {target!r}, expected cp<N>")
    ids = _checkpoint_ids(ctx)
    if target not in ids:
        raise ValueError(f"unknown checkpoint {target}, known: {', '.join(ids) or 'none'}")
    # restore is itself undoable: the present state is saved first
    safety, _ = _snapshot(ctx, f"before restore {target}")
    commit = _git(ctx, "rev-parse", CKPT_PREFIX + target).strip()
    wanted = [f for f in _git(ctx, "ls-tree", "-r", "--name-only", "-z", commit).split("\0") if f and not _skip(f)]
    present = {f for f in _git(ctx, "ls-files", "-z", "--cached", "--others", "--exclude-standard").split("\0") if f and not _skip(f)}
    root = ctx.root.resolve()
    removed = 0
    for rel in sorted(present - set(wanted)):
        path = (root / rel).resolve()
        if root in path.parents and path.is_file():
            path.unlink()
            removed += 1
    if wanted:
        _git(ctx, "restore", f"--source={commit}", "--worktree", "--pathspec-from-file=-", "--pathspec-file-nul",
             input_text="\0".join(wanted) + "\0")
    ctx.notify("checkpoint_restored", {"checkpoint": target, "files": len(wanted), "removed": removed, "safety": safety})
    return f"restored {target}: {len(wanted)} files written, {removed} removed, previous state saved as {safety}"


def register_git(registry: Registry) -> None:
    registry.add(Tool("git_status", "short git status with the branch", {}, _status))
    registry.add(Tool("git_diff", "git diff, numbered and quotable with show_user (kind diff)",
                      {"path": Param(str, "limit to a path", False), "staged": Param(bool, "staged changes", False),
                       "base": Param(str, "compare with a ref", False)}, _diff))
    registry.add(Tool("git_log", "recent commits, one line each",
                      {"limit": Param(int, "1..50, default 10", False), "path": Param(str, "limit to a path", False)}, _log))
    registry.add(Tool("git_commit", "commit exactly the given files or folders, never the whole tree, never secrets",
                      {"message": Param(str, "commit message"), "paths": Param(list, "files or folders to commit")}, _commit))
    registry.add(Tool("checkpoint", "save the working tree (untracked files included) so it can be restored",
                      {"label": Param(str, "short note", False)}, _checkpoint))
    registry.add(Tool("restore", "put the working tree back to a checkpoint, the current state is saved first",
                      {"id": Param(str, "cp<N> from checkpoint")}, _restore))
