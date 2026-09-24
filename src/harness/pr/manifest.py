"""pr manifest, everything the reviewer and the human need on one screen."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from harness.gitbus.manager import GitBus


class PrManifest(BaseModel):
    # frozen snapshot of the branch at review time, stored as json on disk
    task_id: str
    source_branch: str
    target_branch: str = "main"
    files: list[str] = Field(default_factory=list)
    commits: list[str] = Field(default_factory=list)
    diff_stat: str = ""
    verdict: str = "PENDING"
    critique: list[str] = Field(default_factory=list)


def build_manifest(
    bus: GitBus,
    repo: str | Path,
    task_id: str,
    source_branch: str,
    target_branch: str = "main",
    verdict: str = "PENDING",
    critique: list[str] | None = None,
) -> PrManifest:
    # assemble from live git state, empty diff means nothing to review
    repo = Path(repo)
    return PrManifest(
        task_id=task_id,
        source_branch=source_branch,
        target_branch=target_branch,
        files=bus.diff_files(repo, target_branch, source_branch),
        commits=bus.log_subjects(repo, target_branch, source_branch),
        diff_stat=bus.diff_stat(repo, target_branch, source_branch),
        verdict=verdict,
        critique=list(critique or []),
    )


def manifest_path(root: str | Path, task_id: str) -> Path:
    # stable location, gitignored workdir keeps the repo clean
    return Path(root) / ".harness" / "pr" / f"{task_id}.json"


def write_manifest(root: str | Path, manifest: PrManifest) -> Path:
    # pretty json so humans can read it without the cli
    path = manifest_path(root, manifest.task_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(manifest.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def read_manifest(root: str | Path, task_id: str) -> PrManifest:
    # parse back what create wrote, KeyError when never created
    path = manifest_path(root, task_id)
    if not path.is_file():
        raise KeyError(f"no pr manifest for task: {task_id}")
    return PrManifest.model_validate(json.loads(path.read_text(encoding="utf-8")))
