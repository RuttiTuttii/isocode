"""input expansion: /skill:name, /command args and @file mentions."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.skills import SkillManager
from harness.tools.inputs import InputError, expand_input, load_commands
from harness.tools.registry import ToolContext
from harness.tools.store import OutputStore


@pytest.fixture()
def ctx(tmp_path: Path) -> ToolContext:
    root = tmp_path / "proj"
    root.mkdir()
    return ToolContext(root=root, store=OutputStore())


def _skills(tmp_path: Path, **extra) -> SkillManager:
    folder = tmp_path / "user" / "review"
    folder.mkdir(parents=True, exist_ok=True)
    meta = "\n".join(f"{k}: {v}" for k, v in {"name": "review", "description": "review a change", **extra}.items())
    (folder / "SKILL.md").write_text(f"---\n{meta}\n---\nread the diff, list risks")
    return SkillManager(tmp_path / "user", None, tmp_path / "state.json")


def test_plain_text_is_unchanged(ctx: ToolContext) -> None:
    assert expand_input("just a question about email@example.com", ctx) == ("just a question about email@example.com", [])


def test_skill_command_loads_the_body_and_appends_the_request(ctx: ToolContext, tmp_path: Path) -> None:
    text, notes = expand_input("/skill:review the last commit", ctx, _skills(tmp_path))
    assert text.startswith("[skill review from user]\nread the diff") and text.endswith("request: the last commit")
    assert notes == ["skill review loaded"]
    bare, _ = expand_input("/skill:review", ctx, _skills(tmp_path))
    assert "request:" not in bare


def test_manual_only_skill_works_for_the_person(ctx: ToolContext, tmp_path: Path) -> None:
    text, _ = expand_input("/skill:review go", ctx, _skills(tmp_path, **{"disable-model-invocation": "true"}))
    assert "read the diff" in text


def test_unknown_or_switched_off_skill_is_an_input_error_not_a_model_message(ctx: ToolContext, tmp_path: Path) -> None:
    mgr = _skills(tmp_path)
    with pytest.raises(InputError, match="unknown skill nope"):
        expand_input("/skill:nope x", ctx, mgr)
    mgr.set_enabled("review", False)
    with pytest.raises(InputError, match="switched off"):
        expand_input("/skill:review x", ctx, mgr)
    with pytest.raises(InputError, match="no skills"):
        expand_input("/skill:review x", ctx, None)


def test_commands_from_markdown_files_with_arguments_and_descriptions(ctx: ToolContext, tmp_path: Path) -> None:
    user, proj = tmp_path / "u", tmp_path / "p"
    user.mkdir()
    proj.mkdir()
    (user / "fix.md").write_text("---\ndescription: fix a bug\n---\nFind and fix: $ARGUMENTS. Add a test.")
    (user / "plain.md").write_text("Summarize the repo.")
    (proj / "plain.md").write_text("Project summary only.")
    (user / "Bad Name.md").write_text("ignored")
    commands = load_commands([user, tmp_path / "missing", proj])
    assert sorted(commands) == ["fix", "plain"] and commands["fix"][0] == "fix a bug"
    assert expand_input("/fix the login crash", ctx, None, commands)[0] == "Find and fix: the login crash. Add a test."
    assert expand_input("/plain and be brief", ctx, None, commands)[0] == "Project summary only.\n\nand be brief"
    assert expand_input("/plain", ctx, None, commands)[0] == "Project summary only."


def test_unknown_command_is_an_error_but_a_pasted_path_is_text(ctx: ToolContext) -> None:
    with pytest.raises(InputError, match="unknown command /helpme"):
        expand_input("/helpme please", ctx)
    assert expand_input("/etc/hosts what is this", ctx)[0] == "/etc/hosts what is this"


def test_file_mention_attaches_numbered_lines_and_counts_as_read(ctx: ToolContext) -> None:
    (ctx.root / "app.py").write_text("one\ntwo\n")
    text, notes = expand_input("why does @app.py fail?", ctx)
    assert text.startswith("why does @app.py fail?\n\n[attached @app.py]\napp.py (2 lines)\n1:") and notes == ["attached app.py"]
    assert "app.py" in ctx.reads


def test_long_file_is_cut_with_a_note_and_dirs_are_listed(ctx: ToolContext) -> None:
    (ctx.root / "big.txt").write_text("\n".join(str(i) for i in range(500)))
    (ctx.root / "src").mkdir()
    (ctx.root / "src" / "m.py").write_text("")
    text, _ = expand_input("see @big.txt and @src/", ctx)
    assert "[first 300 lines, read_file for the rest]" in text and "300:" in text and "301:" not in text
    assert "[attached @src/]\nm.py" in text


def test_protected_escaping_and_missing_mentions_are_handled_quietly(ctx: ToolContext) -> None:
    (ctx.root / ".env").write_text("KEY=abc12345")
    text, notes = expand_input("look at @.env and @../x and @nothing.py and @/etc/passwd", ctx)
    assert "KEY" not in text and "[attached" not in text
    assert any("protected path" in n for n in notes) and any("outside the worktree" in n for n in notes)


def test_mentions_are_limited_and_deduplicated(ctx: ToolContext) -> None:
    for i in range(8):
        (ctx.root / f"f{i}.txt").write_text(str(i))
    text, notes = expand_input("@f0.txt @f0.txt " + " ".join(f"@f{i}.txt" for i in range(1, 8)), ctx)
    assert text.count("[attached @") == 5 and "only the first 5" in notes[-1]
