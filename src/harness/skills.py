"""skills: folders with a SKILL.md, advertised by name and description, loaded in full only on demand."""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

# the Agent Skills format: a folder with SKILL.md, frontmatter name and description
_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
MAX_NAME = 64
MAX_DESCRIPTION = 1024
MAX_SKILL_BYTES = 100_000
MAX_FILE_BYTES = 50_000
MAX_DEPTH = 3
MAX_LISTED_FILES = 30
SKIP_DIRS = {"node_modules", "__pycache__", ".git", ".venv", "venv"}


class SkillError(ValueError):
    pass


@dataclass
class Skill:
    name: str
    description: str
    path: Path
    source: str  # user or project
    # on, off (switched off by the person), invalid (see error), shadowed (another skill took the name)
    status: str = "on"
    error: str = ""
    # the model may pick it by itself; false keeps it for explicit /skill:name only
    auto: bool = True
    listing_tokens: int = 0
    body_tokens: int = 0

    @property
    def dir(self) -> Path:
        return self.path.parent

    def listing(self) -> str:
        return f"- {self.name}: {' '.join(self.description.split())}"


def estimate_tokens(text: str) -> int:
    # characters over four, the same rough rule the context meter will use: an estimate, not a tokenizer
    return math.ceil(len(text) / 4)


def parse_skill_md(path: Path) -> tuple[dict[str, Any], str]:
    if path.stat().st_size > MAX_SKILL_BYTES:
        raise SkillError(f"SKILL.md is over {MAX_SKILL_BYTES} bytes")
    text = path.read_text(encoding="utf-8", errors="replace")
    match = _FRONTMATTER.match(text)
    if match is None:
        raise SkillError("missing frontmatter (--- block with name and description)")
    try:
        meta = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        raise SkillError(f"frontmatter is not valid yaml: {exc}") from exc
    if not isinstance(meta, dict):
        raise SkillError("frontmatter must be a mapping")
    return meta, text[match.end():].strip()


def _validate(meta: dict[str, Any], folder: str) -> tuple[str, str]:
    name = str(meta.get("name") or folder)
    if len(name) > MAX_NAME or not _NAME.match(name):
        raise SkillError(f"bad name {name!r}: lowercase letters, digits and single hyphens, at most {MAX_NAME}")
    description = str(meta.get("description") or "").strip()
    if not description:
        raise SkillError("description is required: it is what decides when the skill is used")
    if len(description) > MAX_DESCRIPTION:
        raise SkillError(f"description is over {MAX_DESCRIPTION} characters")
    return name, description


def _find(root: Path) -> list[Path]:
    # SKILL.md files up to a few levels down, hidden and vendored folders skipped
    found: list[Path] = []
    if not root.is_dir():
        return found
    base_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        depth = len(Path(dirpath).parts) - base_depth
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")) if depth < MAX_DEPTH else []
        if "SKILL.md" in filenames:
            found.append(Path(dirpath) / "SKILL.md")
    return sorted(found)


def discover(roots: list[tuple[Path, str]], disabled: set[str]) -> list[Skill]:
    # roots go from the least specific to the most specific: a project skill beats a user skill of the same name
    skills: list[Skill] = []
    for root, source in roots:
        for path in _find(root):
            folder = path.parent.name
            try:
                meta, body = parse_skill_md(path)
                name, description = _validate(meta, folder)
            except (SkillError, OSError) as exc:
                skills.append(Skill(folder, "", path, source, "invalid", str(exc)))
                continue
            skill = Skill(name, description, path, source, auto=meta.get("disable-model-invocation") is not True)
            skill.listing_tokens = estimate_tokens(skill.listing()) if skill.auto else 0
            skill.body_tokens = estimate_tokens(body)
            skills.append(skill)
    winners: dict[str, Skill] = {}

    def shadow(loser: Skill, winner: Skill) -> None:
        loser.status, loser.error = "shadowed", f"shadowed by the skill in {winner.path}"

    for skill in skills:
        if skill.status != "on":
            continue
        previous = winners.get(skill.name)
        if previous is None:
            winners[skill.name] = skill
        elif skill.source == "project" and previous.source == "user":
            shadow(previous, skill)
            winners[skill.name] = skill
        else:
            # same source: the first one found stays, a user skill never replaces a project one
            shadow(skill, previous)
    for skill in skills:
        if skill.status == "on" and skill.name in disabled:
            skill.status = "off"
    return skills


def skills_block(skills: list[Skill], budget: int = 3000) -> str:
    # the only part of the skills that rides in every request: one line each, under a character budget
    lines: list[str] = []
    used = 0
    visible = [s for s in skills if s.status == "on" and s.auto]
    for i, skill in enumerate(visible):
        line = skill.listing()
        if used + len(line) > budget:
            lines.append(f"- [{len(visible) - i} more skills not shown, name one in skill_load to see if it exists]")
            break
        lines.append(line)
        used += len(line) + 1
    if not lines:
        return ""
    head = ("skills available. before you start, check this list: if a description matches the task or the kind of "
            "answer you are about to write, call skill_load with its name first and follow it. load only what you need:\n")
    return head + "\n".join(lines)


class SkillManager:
    def __init__(self, user_dir: Path, project_dir: Path | None, state_path: Path):
        self.user_dir = user_dir
        self.project_dir = project_dir
        self.state_path = state_path
        self.skills: list[Skill] = []
        self.reload()

    def _disabled(self) -> set[str]:
        try:
            return set(json.loads(self.state_path.read_text(encoding="utf-8")).get("disabled", []))
        except (OSError, ValueError, AttributeError):
            return set()

    def reload(self) -> None:
        roots = [(self.user_dir, "user")] + ([(self.project_dir, "project")] if self.project_dir else [])
        self.skills = discover(roots, self._disabled())

    def get(self, name: str) -> Skill:
        for skill in self.skills:
            if skill.name == name and skill.status in ("on", "off"):
                return skill
        known = ", ".join(s.name for s in self.skills if s.status == "on") or "none"
        raise KeyError(f"unknown skill {name}, known: {known}")

    def set_enabled(self, name: str, enabled: bool) -> None:
        self.get(name)
        disabled = self._disabled()
        if enabled:
            disabled.discard(name)
        else:
            disabled.add(name)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps({"disabled": sorted(disabled)}, indent=1), encoding="utf-8")
        self.reload()

    def block(self, budget: int = 3000) -> str:
        return skills_block(self.skills, budget)

    def load(self, name: str, file: str = "", by_person: bool = False) -> str:
        # by_person: an explicit /skill:name may use a skill the model is not allowed to pick by itself
        skill = self.get(name)
        if skill.status == "off":
            raise ValueError(f"skill {name} is switched off by the person")
        if not skill.auto and not by_person:
            raise ValueError(f"skill {name} is only for the person to start with /skill:{name}")
        if file:
            return self._read_bundled(skill, file)
        _, body = parse_skill_md(skill.path)
        others = sorted(p.relative_to(skill.dir).as_posix() for p in skill.dir.rglob("*") if p.is_file() and p.name != "SKILL.md")
        tail = ""
        if others:
            shown = others[:MAX_LISTED_FILES] + ([f"... {len(others) - MAX_LISTED_FILES} more"] if len(others) > MAX_LISTED_FILES else [])
            tail = f"\n\n[bundled files, read one with skill_load {name} file=<path>: {', '.join(shown)}]"
        return f"[skill {name} from {skill.source}]\n{body}{tail}"

    @staticmethod
    def _read_bundled(skill: Skill, rel: str) -> str:
        root = skill.dir.resolve()
        target = (root / rel).resolve()
        if root not in target.parents or not target.is_file():
            raise ValueError(f"{rel} is not a file inside the skill folder")
        if target.stat().st_size > MAX_FILE_BYTES:
            raise ValueError(f"{rel} is over {MAX_FILE_BYTES} bytes")
        data = target.read_bytes()
        if b"\0" in data[:8192]:
            raise ValueError(f"{rel} is a binary file")
        return data.decode("utf-8", errors="replace")
