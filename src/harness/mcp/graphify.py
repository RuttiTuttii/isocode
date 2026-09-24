"""native import graph, builtin fallback when the graphify sidecar is down."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from harness.mcp.types import ToolResult


def build_import_graph(root: str | Path) -> dict[str, list[str]]:
    # walk py files, parse imports with ast, never execute project code
    root = Path(root)
    graph: dict[str, list[str]] = {}
    for path in sorted(root.glob("**/*.py")):
        # skip our own dirt so analysis reflects user code, not harness state
        if ".venv" in path.parts or "__pycache__" in path.parts or ".harness" in path.parts:
            continue
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
        deps: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                deps.extend(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                deps.append(node.module.split(".")[0])
        try:
            rel = str(path.relative_to(root))
        except ValueError:
            continue
        graph[rel] = sorted(set(deps))
    return graph


def find_cycles(graph: dict[str, list[str]]) -> list[list[str]]:
    # depth-first search over internal edges only, stdlib deps ignored
    internal = {node for node in graph}
    # map top-level module names to files for edge resolution
    by_module = {Path(node).stem: node for node in graph}
    cycles: list[list[str]] = []

    def _visit(node: str, stack: list[str]) -> None:
        for dep in graph.get(node, []):
            target = by_module.get(dep)
            if target is None:
                continue
            if target in stack:
                cycles.append([*stack, target])
                continue
            if target not in stack:
                _visit(target, [*stack, target])

    for node in graph:
        _visit(node, [node])
    # dedupe rotations of the same loop
    seen: set[str] = set()
    unique: list[list[str]] = []
    for cycle in cycles:
        key = "|".join(sorted(set(cycle)))
        if key not in seen:
            seen.add(key)
            unique.append(cycle)
    return unique


class NativeGraphProvider:
    # in-process analyzer, doubles as the graphify fallback
    name = "graphify"

    def ping(self) -> bool:
        # always alive, we are just ast, nothing to crash
        return True

    def call(self, tool: str, args: dict[str, Any]) -> ToolResult:
        # only one tool for v0.1, unknown tools fail loudly
        if tool != "analyze":
            return ToolResult(tool=tool, ok=False, error=f"unknown tool: {tool}")
        root = str(args.get("path", "."))
        graph = build_import_graph(root)
        cycles = find_cycles(graph)
        return ToolResult(
            tool=tool,
            ok=True,
            result={"files": len(graph), "edges": sum(len(v) for v in graph.values()), "cycles": cycles},
        )
