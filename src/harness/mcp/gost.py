"""gost report builder, markdown for v0.1, docx comes with the diplom treadmill."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from harness.mcp.types import ToolResult


def render_gost_report(
    title: str,
    spec_markdown: str,
    commits: list[str],
    diff_stat: str,
    verdict: str,
) -> str:
    # fixed section order per ESKD habits, keeps the diplom supervisor calm
    lines = [
        f"# Отчет о разработке: {title}",
        "",
        "## 1. Постановка задачи",
        spec_markdown.strip() or "спецификация отсутствует",
        "",
        "## 2. Состав изменений",
        diff_stat or "изменений нет",
        "",
        "## 3. Перечень коммитов",
    ]
    lines += [f"- {c}" for c in commits] or ["- коммиты отсутствуют"]
    lines += ["", "## 4. Результаты рецензирования", f"вердикт: {verdict}", ""]
    return "\n".join(lines)


class GostProvider:
    # file-writing provider, works fully offline
    name = "gost-standardizer"

    def ping(self) -> bool:
        # stateless renderer, nothing to probe
        return True

    def call(self, tool: str, args: dict[str, Any]) -> ToolResult:
        # render writes markdown next to the task, docx export is a later week
        if tool != "render":
            return ToolResult(tool=tool, ok=False, error=f"unknown tool: {tool}")
        out = Path(str(args.get("out", ".harness/report.md")))
        out.parent.mkdir(parents=True, exist_ok=True)
        text = render_gost_report(
            str(args.get("title", "untitled")),
            str(args.get("spec", "")),
            list(args.get("commits", [])),
            str(args.get("diff_stat", "")),
            str(args.get("verdict", "PENDING")),
        )
        out.write_text(text + "\n", encoding="utf-8")
        return ToolResult(tool=tool, ok=True, result={"path": str(out)})
