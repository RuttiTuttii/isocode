"""pr cli handlers, thin glue over manifest, store and git."""

from __future__ import annotations

import argparse
from pathlib import Path

from harness.config import HarnessConfig, default_config_path, load_config
from harness.db import init_db
from harness.gitbus.manager import GitBus, GitError
from harness.gitbus.store import fetch_task, record_event
from harness.jsonout import emit_ok, fail, is_json, tell
from harness.mcp.gost import GostProvider
from harness.mcp.hub import Hub
from harness.pr.manifest import build_manifest, read_manifest, write_manifest
from harness.pr.store import create_or_update_pr, fetch_pr, mark_merged


def _ctx(args: argparse.Namespace):
    # shared loading, returns (root, bus, config, db_path)
    root = Path(args.root).resolve()
    bus = GitBus(root)
    if not bus.is_repo():
        fail(args, f"not a git repo: {root}", 2)
        return None
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    # missing config means defaults, tmp repos in tests have none
    config = load_config(config_path) if config_path.is_file() else HarnessConfig()
    db_path = Path(args.db) if args.db else root / config.database.path
    init_db(db_path)
    return root, bus, config, db_path


def cmd_pr_create(args: argparse.Namespace) -> int:
    # snapshot the branch into a manifest plus a db row
    loaded = _ctx(args)
    if loaded is None:
        return 2
    root, bus, config, db_path = loaded
    try:
        task = fetch_task(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc), 2)
    branch = str(task["branch_name"])
    target = args.target or config.project.default_branch
    try:
        verdict = fetch_pr(db_path, args.task).get("reviewer_verdict", "PENDING")
    except KeyError:
        verdict = "PENDING"
    try:
        manifest = build_manifest(bus, root, args.task, branch, target, verdict=verdict)
    except GitError as exc:
        return fail(args, str(exc), 1)
    if not manifest.files:
        return fail(args, "empty diff, nothing to review", 1)
    path = write_manifest(root, manifest)
    create_or_update_pr(db_path, args.task, branch, target, manifest.diff_stat)
    tell(args, f"pr manifest: {path} ({len(manifest.files)} files, {len(manifest.commits)} commits)")
    if is_json(args):
        emit_ok({"manifest": str(path), "files": len(manifest.files), "commits": len(manifest.commits)})
    return 0


def cmd_pr_show(args: argparse.Namespace) -> int:
    # terminal review screen, manifest plus a truncated inline diff
    loaded = _ctx(args)
    if loaded is None:
        return 2
    root, bus, _, _ = loaded
    try:
        manifest = read_manifest(root, args.task)
    except KeyError as exc:
        return fail(args, str(exc), 2)
    if is_json(args):
        # full manifest object, diff text stays out of the sidecar payload
        emit_ok(manifest.model_dump())
        return 0
    tell(args, f"task: {manifest.task_id}  {manifest.source_branch} -> {manifest.target_branch}")
    tell(args, f"verdict: {manifest.verdict}")
    for note in manifest.critique:
        tell(args, f"  - {note}")
    tell(args, f"stat: {manifest.diff_stat or '(empty)'}")
    tell(args, "files:")
    for name in manifest.files[:50]:
        tell(args, f"  {name}")
    if not args.no_diff:
        try:
            diff = bus.diff_full(root, manifest.target_branch, manifest.source_branch)
        except GitError as exc:
            tell(args, str(exc))
            return 1
        tell(args, "--- diff (truncated) ---")
        tell(args, diff[:8000])
    return 0


def cmd_pr_merge(args: argparse.Namespace) -> int:
    # human-owned merge, approved only unless --force says otherwise
    loaded = _ctx(args)
    if loaded is None:
        return 2
    root, bus, config, db_path = loaded
    try:
        task = fetch_task(db_path, args.task)
        pr = fetch_pr(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc), 2)
    verdict = pr.get("reviewer_verdict", "PENDING")
    if verdict != "APPROVED" and not args.force:
        return fail(args, f"verdict is {verdict}, run review first or pass --force", 1)
    branch = str(task["branch_name"])
    target = str(pr.get("target_branch", config.project.default_branch))
    try:
        reviewed_sha = str(pr.get("reviewed_commit_sha") or "")
        current_sha = bus._run("rev-parse", branch, cwd=root).strip()
        if verdict == "APPROVED" and reviewed_sha and current_sha != reviewed_sha and not args.force:
            return fail(args, "branch changed after review, run review again or pass --force", 1)
        if bus.is_dirty(root):
            return fail(args, "repo dirty, commit or stash first", 1)
        for rel in bus.clear_identical_untracked(root, branch):
            tell(args, f"dropped identical untracked {rel} blocking checkout")
        record_event(
            db_path,
            args.task,
            "merge_started",
            {"source": branch, "target": target, "squash": bool(args.squash)},
        )
        bus._run("checkout", target)
        if args.squash:
            bus._run("merge", "--squash", branch)
            bus._run("commit", "-m", f"feat({args.task}): squash {branch}")
        else:
            bus._run("merge", "--ff-only", branch)
        sha = bus._run("rev-parse", "HEAD").strip()
    except GitError as exc:
        return fail(args, str(exc), 1)
    mark_merged(db_path, args.task)
    record_event(db_path, args.task, "merge_completed", {"sha": sha, "target": target})
    # drop the worktree now that the branch is merged
    if task["worktree_path"]:
        try:
            bus.worktree_remove(str(task["worktree_path"]))
        except GitError as exc:
            tell(args, f"merged {sha[:8]} but worktree stuck: {exc}")
            if is_json(args):
                emit_ok({"sha": sha, "target": target})
            return 0
    tell(args, f"merged {sha[:8]} into {target}")
    if is_json(args):
        emit_ok({"sha": sha, "target": target})
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    # gost markdown assembled from spec, commits and verdict
    loaded = _ctx(args)
    if loaded is None:
        return 2
    root, bus, config, db_path = loaded
    try:
        task = fetch_task(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc), 2)
    from harness.db import connect

    with connect(db_path) as conn:
        row = conn.execute("SELECT spec_markdown FROM tasks WHERE id=?", (args.task,)).fetchone()
    spec = str((row["spec_markdown"] if row else "") or "")
    branch = str(task["branch_name"])
    target = config.project.default_branch
    try:
        commits = bus.log_subjects(root, target, branch)
        stat = bus.diff_stat(root, target, branch)
    except GitError:
        commits, stat = [], ""
    try:
        verdict = fetch_pr(db_path, args.task).get("reviewer_verdict", "PENDING")
    except KeyError:
        verdict = "PENDING"
    hub = Hub()
    hub.register(GostProvider())
    out = Path(args.out) if args.out else root / ".harness" / "tasks" / args.task / "REPORT.md"
    result = hub.call(
        "gost-standardizer", "render",
        {"title": str(task["title"]), "spec": spec, "commits": commits, "diff_stat": stat, "verdict": verdict, "out": str(out)},
    )
    if not result.ok:
        return fail(args, f"report failed: {result.error}", 1)
    tell(args, f"report: {result.result['path']}")
    if is_json(args):
        emit_ok({"path": str(result.result["path"])})
    return 0


def register_pr_commands(sub, json_parent=None) -> None:
    # pr group plus the standalone gost report command
    parents = [json_parent] if json_parent is not None else []
    pr_p = sub.add_parser("pr", help="local pull request lifecycle")
    pr_sub = pr_p.add_subparsers(dest="pr_cmd", required=True)

    create_p = pr_sub.add_parser("create", help="snapshot branch into a manifest", parents=parents)
    create_p.add_argument("--root", default=".")
    create_p.add_argument("--config", default=None)
    create_p.add_argument("--db", default=None)
    create_p.add_argument("--task", required=True)
    create_p.add_argument("--target", default="")
    create_p.set_defaults(func=cmd_pr_create)

    show_p = pr_sub.add_parser("show", help="terminal review screen", parents=parents)
    show_p.add_argument("--root", default=".")
    show_p.add_argument("--config", default=None)
    show_p.add_argument("--db", default=None)
    show_p.add_argument("--task", required=True)
    show_p.add_argument("--no-diff", action="store_true")
    show_p.set_defaults(func=cmd_pr_show)

    merge_p = pr_sub.add_parser("merge", help="merge approved branch (human gate)", parents=parents)
    merge_p.add_argument("--root", default=".")
    merge_p.add_argument("--config", default=None)
    merge_p.add_argument("--db", default=None)
    merge_p.add_argument("--task", required=True)
    merge_p.add_argument("--squash", action="store_true")
    merge_p.add_argument("--force", action="store_true", help="merge without APPROVED verdict")
    merge_p.set_defaults(func=cmd_pr_merge)

    report_p = sub.add_parser("report", help="gost markdown for a task", parents=parents)
    report_p.add_argument("--root", default=".")
    report_p.add_argument("--config", default=None)
    report_p.add_argument("--db", default=None)
    report_p.add_argument("--task", required=True)
    report_p.add_argument("--out", default="")
    report_p.set_defaults(func=cmd_report)
