"""spec files, render markdown and task graph to disk."""

from __future__ import annotations

import json
from pathlib import Path

from harness.clarifier.types import SpecResult


def task_tree_to_json(spec: SpecResult) -> str:
    # stable pretty json so diffs stay readable in git
    payload = {
        "title": spec.title,
        "tasks": [node.model_dump() for node in spec.task_tree],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def write_spec_files(out_dir: str | Path, spec: SpecResult) -> tuple[Path, Path]:
    # writes SPEC.md + task_tree.json, returns both paths for the cli
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    spec_path = out / "SPEC.md"
    tree_path = out / "task_tree.json"
    spec_path.write_text(spec.spec_markdown.rstrip() + "\n", encoding="utf-8")
    tree_path.write_text(task_tree_to_json(spec), encoding="utf-8")
    return spec_path, tree_path
