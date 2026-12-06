"""what the person types: /skill:name, /command args and @file mentions turn into the text the model gets."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from harness.skills import SkillManager
from harness.tools.fs import _guarded, _list_dir, _read_file
from harness.tools.registry import ToolContext

_COMMAND = re.compile(r"^/([a-z][a-z0-9:_-]*)(?:\s+(.*))?$", re.DOTALL)
_MENTION = re.compile(r"(?<![\w@])@([\w./\\-]{1,200})")
_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,40}$")
MAX_MENTIONS = 5
MENTION_LINES = 300
MAX_COMMAND_BYTES = 50_000


class InputError(ValueError):
    # the person's input cannot be used: shown to them, never sent to the model
    pass


def parse_command_file(path: Path) -> tuple[str, str]:
    # a command file is markdown with an optional frontmatter description
    text = path.read_text(encoding="utf-8", errors="replace")
    description, body = "", text
    if text.startswith("---\n") and "\n---" in text[4:]:
        head, _, rest = text[4:].partition("\n---")
        try:
            meta = yaml.safe_load(head)
        except yaml.YAMLError:
            meta = None
        if isinstance(meta, dict):
            description, body = str(meta.get("description", "")), rest.lstrip("-").lstrip("\n")
    return description, body.strip()


def load_commands(dirs: list[Path]) -> dict[str, tuple[str, str]]:
    # a command is a markdown file, the later folder (project) overrides the earlier one (user)
    commands: dict[str, tuple[str, str]] = {}
    for folder in dirs:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.md")):
            if not _NAME.match(path.stem) or path.stat().st_size > MAX_COMMAND_BYTES:
                continue
            commands[path.stem] = parse_command_file(path)
    return commands


def _attach(ctx: ToolContext, text: str) -> tuple[str, list[str]]:
    # @path: the file is read through the same tool the model uses, so it also counts as read for edits
    notes: list[str] = []
    blocks: list[str] = []
    seen: list[str] = []
    for match in _MENTION.finditer(text):
        raw = match.group(1).replace("\\", "/").rstrip(".,;:)")
        if raw and raw not in seen:
            seen.append(raw)
    for raw in seen[:MAX_MENTIONS]:
        try:
            target, rel = _guarded(ctx, raw)
        except ValueError as exc:
            notes.append(f"@{raw} not attached: {exc}")
            continue
        if target.is_file():
            body = _read_file(ctx, {"path": rel, "lines": f"1-{MENTION_LINES}"})
            total = re.search(r"\((\d+) lines\)", body.splitlines()[0])
            if total and int(total.group(1)) > MENTION_LINES:
                body += f"\n[first {MENTION_LINES} lines, read_file for the rest]"
            blocks.append(f"[attached @{rel}]\n{body}")
            notes.append(f"attached {rel}")
        elif target.is_dir():
            blocks.append(f"[attached @{rel}/]\n{_list_dir(ctx, {'path': rel})}")
            notes.append(f"attached {rel}/")
        # a mention of something that does not exist is plain text, an email or a name, not an error
    if len(seen) > MAX_MENTIONS:
        notes.append(f"only the first {MAX_MENTIONS} @mentions were attached")
    return ("\n\n".join([text, *blocks]) if blocks else text), notes


def expand_input(
    text: str, ctx: ToolContext, skills: SkillManager | None = None, commands: dict[str, tuple[str, str]] | None = None
) -> tuple[str, list[str]]:
    # returns the text for the model and short notes for the person; raises InputError for an unusable command
    commands = commands or {}
    notes: list[str] = []
    match = _COMMAND.match(text.strip())
    if match:
        name, args = match.group(1), (match.group(2) or "").strip()
        if name.startswith("skill:"):
            if skills is None:
                raise InputError("no skills are configured")
            skill_name = name.removeprefix("skill:")
            try:
                body = skills.load(skill_name, by_person=True)
            except (KeyError, ValueError) as exc:
                raise InputError(str(exc.args[0])) from exc
            notes.append(f"skill {skill_name} loaded")
            text = f"{body}\n\nrequest: {args}" if args else body
        elif name in commands:
            body = commands[name][1]
            text = body.replace("$ARGUMENTS", args) if "$ARGUMENTS" in body else (f"{body}\n\n{args}" if args else body)
            notes.append(f"command /{name}")
        elif not Path(text.split()[0]).exists():
            # a pasted path like /etc/hosts is plain text, anything else that looks like a command is a typo
            known = ", ".join(f"/{c}" for c in sorted(commands)) or "none"
            raise InputError(f"unknown command /{name}, commands: {known}, skills: /skill:<name>")
    expanded, attach_notes = _attach(ctx, text)
    return expanded, notes + attach_notes