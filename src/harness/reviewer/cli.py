"""review cli, runs the audit pipeline and stores the verdict."""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from harness.config import HarnessConfig, default_config_path, load_config, resolve_model
from harness.db import init_db
from harness.gitbus.manager import GitBus
from harness.gitbus.store import fetch_task, record_event
from harness.jsonout import emit_ok, fail, is_json, tell
from harness.pr.manifest import build_manifest, write_manifest
from harness.pr.store import create_or_update_pr, set_verdict
from harness.providers.gateway import build_gateway
from harness.reviewer.engine import ReviewerEngine, default_hub


def cmd_review_run(args: argparse.Namespace) -> int:
    # rules plus optional llm audit, verdict lands in db and manifest
    root = Path(args.root).resolve()
    bus = GitBus(root)
    if not bus.is_repo():
        return fail(args, f"not a git repo: {root}", 2)
    config_path = Path(args.config) if args.config else default_config_path(args.root)
    # missing config means defaults, rules-only review still works
    config = load_config(config_path) if config_path.is_file() else HarnessConfig()
    db_path = Path(args.db) if args.db else root / config.database.path
    init_db(db_path)
    try:
        task = fetch_task(db_path, args.task)
    except KeyError as exc:
        return fail(args, str(exc), 2)
    branch = str(task["branch_name"])
    target = args.target or config.project.default_branch
    worktree = str(task["worktree_path"] or root)

    gateway = None
    provider_name = args.provider or ""
    if not args.offline:
        active = config.active_providers()
        if active:
            provider_name = provider_name or active[0].name
            gateway = build_gateway(config, root)
        else:
            tell(args, "no active providers, rules-only review")
            args.offline = True

    engine = ReviewerEngine(
        hub=default_hub(), gateway=gateway, provider_name=provider_name, model=resolve_model(config, provider_name, args.model)
    )
    record_event(
        db_path,
        args.task,
        "review_started",
        {"offline": bool(args.offline), "target": target},
    )
    # mcp calls of the audit land on the same timeline the chat reads
    engine.hub.observer = lambda etype, payload: record_event(db_path, args.task, etype, payload)
    review_started = time.monotonic()
    report = engine.review(args.task, root, branch, target, worktree, offline=bool(args.offline))
    for check in report.checks:
        record_event(db_path, args.task, "review_check", check.model_dump())
    # upsert first so set_verdict always has a row to update, otherwise the
    # verdict from this review is silently lost when no pr exists yet
    create_or_update_pr(db_path, args.task, branch, target, report.diff_stat)
    reviewed_sha = bus._run("rev-parse", branch, cwd=root).strip()
    set_verdict(db_path, args.task, report.verdict, report.critique, reviewed_sha)
    record_event(
        db_path,
        args.task,
        "review_completed",
        {"verdict": report.verdict, "files": report.files, "reviewed_sha": reviewed_sha,
         "critique": [note[:200] for note in report.critique[:10]]},
    )
    record_event(
        db_path,
        args.task,
        "turn_finished",
        {
            "status": "ok",
            "seconds": round(time.monotonic() - review_started, 2),
            "tokens_in": 0,
            "tokens_out": 0,
            "model": "offline" if args.offline else args.model,
        },
    )
    manifest = build_manifest(bus, root, args.task, branch, target, verdict=report.verdict, critique=report.critique)
    write_manifest(root, manifest)
    if is_json(args):
        emit_ok(report.model_dump(include={"verdict", "critique", "diff_stat"}) | {"files": report.files})
        return 0
    tell(args, f"verdict: {report.verdict} ({report.files} files)")
    for note in report.critique:
        tell(args, f"  - {note}")
    if report.verdict == "APPROVED":
        tell(args, f"ready to merge: harness pr merge --root {args.root} --task {args.task}")
    else:
        tell(args, "fix the notes, rerun worker, then review again")
    return 0


def register_review_commands(sub, json_parent=None) -> None:
    # top-level review group with a single run command for v0.1
    parents = [json_parent] if json_parent is not None else []
    review_p = sub.add_parser("review", help="audit a task branch before merge")
    review_sub = review_p.add_subparsers(dest="review_cmd", required=True)
    run_p = review_sub.add_parser("run", help="run all checks and store verdict", parents=parents)
    run_p.add_argument("--root", default=".")
    run_p.add_argument("--config", default=None)
    run_p.add_argument("--db", default=None)
    run_p.add_argument("--task", required=True)
    run_p.add_argument("--target", default="")
    run_p.add_argument("--provider", default="")
    run_p.add_argument("--model", default="default")
    run_p.add_argument("--offline", action="store_true", help="rules only, no llm")
    run_p.set_defaults(func=cmd_review_run)
