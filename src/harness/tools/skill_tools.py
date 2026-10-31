"""skill_load: the model asks for a skill's full instructions or one of its bundled files."""

from __future__ import annotations

from typing import Any

from harness.skills import SkillManager
from harness.tools.registry import Param, Registry, Tool, ToolContext


def register_skills(registry: Registry, manager: SkillManager) -> None:
    def skill_load(ctx: ToolContext, args: dict[str, Any]) -> str:
        text = manager.load(args["name"], args.get("file", ""))
        if not args.get("file"):
            ctx.notify("skill_loaded", {"name": args["name"]})
        return text

    registry.add(Tool("skill_load", "load a skill's instructions by name, or one of its files with file=<path inside the skill>",
                      {"name": Param(str, "skill name from the skills list"), "file": Param(str, "bundled file path", False)},
                      skill_load))
