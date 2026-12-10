"""skills: folders with a SKILL.md, advertised by name and description, loaded in full only on demand."""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# the Agent Skills format: a folder with SKILL.md, frontmatter name and description
_NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
MAX_NAME = 64
# the prompt block cuts long descriptions (Claude Code skills often run to a page); json keeps the full text
MAX_LISTING_DESCRIPTION = 400
MAX_SKILL_BYTES = 100_000
MAX_FILE_BYTES = 50_000
MAX_DEPTH = 3
MAX_LISTED_FILES = 30
SKIP_DIRS = {"node_modules", "__pycache__", ".git", ".venv", "venv"}


class SkillError(ValueError):
    pass


# precedence between levels: a project skill beats a user skill beats a plugin skill
_RANK = {"plugin": 0, "user": 1, "project": 2}


@dataclass
class SkillRoot:
    # one folder skills are searched in; id is what "skill roots on|off" takes
    path: Path
    source: str  # user, project or plugin
    id: str = ""
    plugin: str = ""  # plugin name for plugin roots, skills get the "plugin:" prefix
    plugin_dir: Path | None = None

    def __post_init__(self) -> None:
        self.id = self.id or self.source


def _env_dir(var: str, fallback: Path) -> Path:
    override = os.environ.get(var, "").strip()
    return Path(override) if override else fallback


def claude_home() -> Path:
    # Claude Code keeps skills and plugins here
    return _env_dir("HARNESS_CLAUDE_HOME", Path.home() / ".claude")


def agents_home() -> Path:
    return _env_dir("HARNESS_AGENTS_HOME", Path.home() / ".agents")


def codex_home() -> Path:
    return _env_dir("CODEX_HOME", Path.home() / ".codex")


def standard_roots(harness_home: Path, project: Path | None, plugin_roots: list[SkillRoot] | None = None) -> list[SkillRoot]:
    # the places people keep skills: harness first inside a level, then the Claude Code and Codex folders
    roots = [
        SkillRoot(harness_home / "skills", "user", "harness"),
        SkillRoot(claude_home() / "skills", "user", "claude"),
        SkillRoot(agents_home() / "skills", "user", "agents"),
        SkillRoot(codex_home() / "skills", "user", "codex"),
    ]
    if project is not None:
        roots += [
            SkillRoot(project / ".harness" / "skills", "project", "project-harness"),
            SkillRoot(project / ".claude" / "skills", "project", "project-claude"),
            SkillRoot(project / ".agents" / "skills", "project", "project-agents"),
        ]
    # skills of enabled plugins; without any, a placeholder keeps the "plugins" switch listed
    return roots + (list(plugin_roots) if plugin_roots else [SkillRoot(harness_home / "plugins" / "skills", "plugin", "plugins")])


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
    root: str = ""
    plugin: str = ""
    plugin_dir: Path | None = None
    # false: only the model may use it (Claude Code user-invocable: false)
    user_invocable: bool = True
    # Claude Code fields kept for json and otherwise ignored: allowed-tools, model, argument-hint
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def dir(self) -> Path:
        return self.path.parent

    def listing(self) -> str:
        text = " ".join(self.description.split())
        if len(text) > MAX_LISTING_DESCRIPTION:
            text = text[: MAX_LISTING_DESCRIPTION - 3].rstrip() + "..."
        return f"- {self.name}: {text}"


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
        # Claude Code skills often have an unquoted colon in the description: fall back to flat key: value lines
        meta = _flat_frontmatter(match.group(1))
        if meta is None:
            raise SkillError(f"frontmatter is not valid yaml: {exc}") from exc
    if not isinstance(meta, dict):
        raise SkillError("frontmatter must be a mapping")
    return meta, text[match.end():].strip()


def _flat_frontmatter(text: str) -> dict[str, Any] | None:
    # only top-level "key: value" lines, a line that does not fit means the block is really broken
    meta: dict[str, Any] = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        key, sep, value = line.partition(":")
        if not sep or line[:1].isspace() or not re.match(r"^[A-Za-z][\w-]*$", key):
            return None
        value = value.strip()
        if value.lower() in ("true", "false"):
            meta[key] = value.lower() == "true"
        else:
            meta[key] = value.strip("\"'")
    # a broken block with no description is still broken, so it keeps the yaml error
    return meta if "description" in meta else None


def _validate(meta: dict[str, Any], folder: str) -> tuple[str, str]:
    if meta.get("name"):
        name = str(meta["name"])
    else:
        # no name: the folder name stands in, like Claude Code does, tidied into a valid one
        name = re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9]+", "-", folder.lower())).strip("-")
    if len(name) > MAX_NAME or not _NAME.match(name):
        raise SkillError(f"bad name {name!r}: lowercase letters, digits and single hyphens, at most {MAX_NAME}")
    description = str(meta.get("description") or "").strip()
    if not description:
        raise SkillError("description is required: it is what decides when the skill is used")
    return name, description


def _find(root: Path) -> list[Path]:
    # SKILL.md files up to a few levels down, hidden and vendored folders skipped
    found: list[Path] = []
    if not root.is_dir():
        return found
    base_depth = len(root.parts)
    seen: set[str] = set()
    # symlinked skill folders are how people share one skills folder between tools, so links are followed
    for dirpath, dirnames, filenames in os.walk(root, followlinks=True):
        real = os.path.realpath(dirpath)
        if real in seen:
            dirnames[:] = []
            continue
        seen.add(real)
        depth = len(Path(dirpath).parts) - base_depth
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")) if depth < MAX_DEPTH else []
        if "SKILL.md" in filenames:
            found.append(Path(dirpath) / "SKILL.md")
    return sorted(found)


def _truthy(value: Any) -> bool:
    return value is True or str(value).strip().lower() == "true"


def discover(roots: list[SkillRoot | tuple[Path, str]], disabled: set[str]) -> list[Skill]:
    # a root is a SkillRoot or a (path, source) pair; precedence is project over user over plugin,
    # and inside one level the root listed first wins
    skills: list[Skill] = []
    for item in roots:
        root = item if isinstance(item, SkillRoot) else SkillRoot(item[0], item[1])
        for path in _find(root.path):
            folder = path.parent.name
            prefix = f"{root.plugin}:" if root.plugin else ""
            try:
                meta, body = parse_skill_md(path)
                name, description = _validate(meta, folder)
            except (SkillError, OSError) as exc:
                skills.append(Skill(prefix + folder, "", path, root.source, "invalid", str(exc), root=root.id,
                                    plugin=root.plugin, plugin_dir=root.plugin_dir))
                continue
            skill = Skill(prefix + name, description, path, root.source, root=root.id, plugin=root.plugin,
                          plugin_dir=root.plugin_dir, auto=not _truthy(meta.get("disable-model-invocation")),
                          user_invocable=str(meta.get("user-invocable", True)).strip().lower() != "false",
                          extra={k: meta[k] for k in ("allowed-tools", "model", "argument-hint") if k in meta})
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
        elif _RANK.get(skill.source, 1) > _RANK.get(previous.source, 1):
            shadow(previous, skill)
            winners[skill.name] = skill
        else:
            # same level: the first one found stays, a lower level never replaces a higher one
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
    def __init__(self, user_dir: Path, project_dir: Path | None, state_path: Path, roots: list[SkillRoot] | None = None):
        self.user_dir = user_dir
        self.project_dir = project_dir
        self.state_path = state_path
        # without explicit roots only the two harness folders are searched
        self.roots = roots if roots is not None else (
            [SkillRoot(user_dir, "user", "harness")] + ([SkillRoot(project_dir, "project", "project-harness")] if project_dir else []))
        self.skills: list[Skill] = []
        self.reload()

    def _state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _disabled(self) -> set[str]:
        disabled = self._state().get("disabled", [])
        return set(disabled) if isinstance(disabled, list) else set()

    def _root_off(self) -> set[str]:
        roots = self._state().get("roots", {})
        return {k for k, v in roots.items() if v is False} if isinstance(roots, dict) else set()

    def _save(self, state: dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, indent=1), encoding="utf-8")

    def reload(self) -> None:
        off = self._root_off()
        self.skills = discover([r for r in self.roots if r.id not in off], self._disabled())

    def root_rows(self) -> list[dict[str, Any]]:
        # one row per root id (all plugin folders share the id "plugins"), with how many SKILL.md files lie in it
        off = self._root_off()
        rows: dict[str, dict[str, Any]] = {}
        for root in self.roots:
            row = rows.setdefault(root.id, {"id": root.id, "path": str(root.path), "source": root.source,
                                            "enabled": root.id not in off, "exists": False, "skills": 0})
            row["exists"] = row["exists"] or root.path.is_dir()
            row["skills"] += len(_find(root.path))
        return list(rows.values())

    def set_root_enabled(self, root_id: str, enabled: bool) -> None:
        if root_id not in {r.id for r in self.roots}:
            raise KeyError(f"unknown skill root {root_id}, known: {', '.join(dict.fromkeys(r.id for r in self.roots))}")
        state = self._state()
        roots = state.get("roots") if isinstance(state.get("roots"), dict) else {}
        roots[root_id] = enabled
        state["roots"] = roots
        self._save(state)
        self.reload()

    def get(self, name: str) -> Skill:
        for skill in self.skills:
            if skill.name == name and skill.status in ("on", "off"):
                return skill
        known = ", ".join(s.name for s in self.skills if s.status in ("on", "off")) or "none"
        raise KeyError(f"unknown skill {name}, known: {known}")

    def set_enabled(self, name: str, enabled: bool) -> None:
        self.get(name)
        disabled = self._disabled()
        if enabled:
            disabled.discard(name)
        else:
            disabled.add(name)
        state = self._state()
        state["disabled"] = sorted(disabled)
        self._save(state)
        self.reload()

    def block(self, budget: int = 3000) -> str:
        return skills_block(self.skills, budget)

    def load(self, name: str, file: str = "", by_person: bool = False) -> str:
        # by_person: an explicit /skill:name may use a skill the model is not allowed to pick by itself
        skill = self.get(name)
        if skill.status == "off":
            raise ValueError(f"skill {name} is switched off by the person")
        if by_person and not skill.user_invocable:
            raise ValueError(f"skill {name} is for the model only (user-invocable: false)")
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
        body = body.replace("${CLAUDE_SKILL_DIR}", str(skill.dir))
        if skill.plugin_dir is not None:
            body = body.replace("${CLAUDE_PLUGIN_ROOT}", str(skill.plugin_dir)).replace("${PLUGIN_ROOT}", str(skill.plugin_dir))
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