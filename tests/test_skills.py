"""skills: discovery, validation, statuses, the prompt block and loading."""

from __future__ import annotations

from pathlib import Path

import json

import pytest

from harness.cli import main
from harness.skills import SkillManager, SkillRoot, discover, estimate_tokens, skills_block, standard_roots


def _skill(root: Path, folder: str, body: str = "do the thing", **meta) -> Path:
    fm = {"name": folder, "description": f"use for {folder} work", **meta}
    lines = "\n".join(f"{k}: {v}" for k, v in fm.items() if v is not None)
    path = root / folder / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{lines}\n---\n{body}\n", encoding="utf-8")
    return path


def _mgr(tmp_path: Path) -> SkillManager:
    return SkillManager(tmp_path / "user", tmp_path / "proj", tmp_path / "state.json")


def test_discovers_valid_skills_with_token_estimates(tmp_path: Path) -> None:
    _skill(tmp_path / "user", "pdf-tools", body="x" * 400)
    skills = {s.name: s for s in _mgr(tmp_path).skills}
    s = skills["pdf-tools"]
    assert s.status == "on" and s.source == "user" and s.description == "use for pdf-tools work"
    assert s.body_tokens == estimate_tokens("x" * 400) == 100 and s.listing_tokens == estimate_tokens(s.listing())


@pytest.mark.parametrize(("meta", "needle"), [
    ({"name": "Bad_Name"}, "bad name"), ({"name": "a" * 65}, "bad name"), ({"name": "double--hyphen"}, "bad name"),
    ({"description": ""}, "description is required"),
])
def test_invalid_frontmatter_marks_the_skill_invalid_with_a_reason(tmp_path: Path, meta: dict, needle: str) -> None:
    _skill(tmp_path / "user", "broken", **meta)
    (skill,) = _mgr(tmp_path).skills
    assert skill.status == "invalid" and needle in skill.error


def test_missing_frontmatter_bad_yaml_and_huge_files_are_invalid(tmp_path: Path) -> None:
    for folder, text in (("plain", "no frontmatter here"), ("yaml", "---\nname: [oops\n---\nbody"), ("list", "---\n- a\n---\nbody")):
        (tmp_path / "user" / folder).mkdir(parents=True)
        (tmp_path / "user" / folder / "SKILL.md").write_text(text)
    (tmp_path / "user" / "huge").mkdir()
    (tmp_path / "user" / "huge" / "SKILL.md").write_bytes(b"---\nname: huge\ndescription: d\n---\n" + b"a" * 100_001)
    errors = {s.name: s.error for s in _mgr(tmp_path).skills}
    assert "missing frontmatter" in errors["plain"] and "not valid yaml" in errors["yaml"]
    assert "mapping" in errors["list"] and "over 100000 bytes" in errors["huge"]


def test_name_defaults_to_the_folder_and_nested_folders_are_found(tmp_path: Path) -> None:
    (tmp_path / "user" / "group" / "inner").mkdir(parents=True)
    (tmp_path / "user" / "group" / "inner" / "SKILL.md").write_text("---\ndescription: nested one\n---\nbody")
    (tmp_path / "user" / ".hidden").mkdir()
    (tmp_path / "user" / ".hidden" / "SKILL.md").write_text("---\ndescription: hidden\n---\nbody")
    assert [s.name for s in _mgr(tmp_path).skills] == ["inner"]


def test_project_skill_beats_a_user_skill_of_the_same_name(tmp_path: Path) -> None:
    _skill(tmp_path / "user", "deploy", body="user version")
    _skill(tmp_path / "proj", "deploy", body="project version")
    statuses = {s.source: s.status for s in _mgr(tmp_path).skills}
    assert statuses == {"user": "shadowed", "project": "on"}
    assert "project version" in _mgr(tmp_path).load("deploy")


def test_same_source_collision_keeps_the_first_found(tmp_path: Path) -> None:
    _skill(tmp_path / "user" / "a", "dup", body="first")
    _skill(tmp_path / "user" / "b", "dup", body="second")
    states = sorted(s.status for s in _mgr(tmp_path).skills)
    assert states == ["on", "shadowed"] and "first" in _mgr(tmp_path).load("dup")


def test_switching_a_skill_off_persists_and_hides_it_from_the_prompt(tmp_path: Path) -> None:
    _skill(tmp_path / "user", "alpha")
    _skill(tmp_path / "user", "beta")
    m = _mgr(tmp_path)
    m.set_enabled("alpha", False)
    fresh = _mgr(tmp_path)
    assert {s.name: s.status for s in fresh.skills} == {"alpha": "off", "beta": "on"}
    assert "alpha" not in fresh.block() and "beta" in fresh.block()
    with pytest.raises(ValueError, match="switched off"):
        fresh.load("alpha")
    fresh.set_enabled("alpha", True)
    assert _mgr(tmp_path).get("alpha").status == "on"
    with pytest.raises(KeyError, match="unknown skill nope"):
        fresh.set_enabled("nope", False)


def test_block_lists_one_line_each_under_a_budget_and_skips_manual_only_skills(tmp_path: Path) -> None:
    for i in range(30):
        _skill(tmp_path / "user", f"skill-{i:02d}", description="d" * 80)
    _skill(tmp_path / "user", "manual", **{"disable-model-invocation": "true"})
    block = _mgr(tmp_path).block(budget=500)
    assert block.startswith("skills available") and "manual" not in block and "more skills not shown" in block
    assert len(block) < 900
    assert skills_block([]) == ""


def test_manual_only_skill_loads_for_the_person_but_not_for_the_model(tmp_path: Path) -> None:
    _skill(tmp_path / "user", "manual", body="steps", **{"disable-model-invocation": "true"})
    m = _mgr(tmp_path)
    with pytest.raises(ValueError, match="only for the person"):
        m.load("manual")
    assert "steps" in m.load("manual", by_person=True)


def test_load_returns_the_body_and_lists_bundled_files(tmp_path: Path) -> None:
    path = _skill(tmp_path / "user", "pdf", body="# pdf\nread references/formats.md first")
    (path.parent / "references").mkdir()
    (path.parent / "references" / "formats.md").write_text("formats text")
    out = _mgr(tmp_path).load("pdf")
    assert out.startswith("[skill pdf from user]\n# pdf") and "references/formats.md" in out and "description:" not in out


def test_bundled_files_are_jailed_to_the_skill_folder(tmp_path: Path) -> None:
    path = _skill(tmp_path / "user", "pdf")
    (path.parent / "notes.txt").write_text("notes")
    (path.parent / "blob.bin").write_bytes(b"a\0b")
    (path.parent / "big.txt").write_text("x" * 50_001)
    (tmp_path / "secret.txt").write_text("top secret")
    links = True
    try:
        (path.parent / "link.txt").symlink_to(tmp_path / "secret.txt")
    except (OSError, NotImplementedError):
        links = False
    m = _mgr(tmp_path)
    assert m.load("pdf", file="notes.txt") == "notes"
    for bad in ("../../secret.txt", "/etc/passwd", *(("link.txt",) if links else ()), "blob.bin", "big.txt", "missing.txt", "."):
        with pytest.raises(ValueError):
            m.load("pdf", file=bad)


def test_discover_without_folders_is_empty(tmp_path: Path) -> None:
    assert discover([(tmp_path / "none", "user")], set()) == []

# roots, precedence and frontmatter compatibility with Claude Code and Codex


def _homes(tmp_path: Path, monkeypatch) -> tuple[Path, Path, Path, Path]:
    harness, claude, agents, codex = (tmp_path / n for n in ("harness", "claude", "agents", "codex"))
    monkeypatch.setenv("HARNESS_HOME", str(harness))
    monkeypatch.setenv("HARNESS_CLAUDE_HOME", str(claude))
    monkeypatch.setenv("HARNESS_AGENTS_HOME", str(agents))
    monkeypatch.setenv("CODEX_HOME", str(codex))
    return harness, claude, agents, codex


def _standard(tmp_path: Path, plugin_roots=None) -> SkillManager:
    return SkillManager(tmp_path / "harness" / "skills", tmp_path / "proj" / ".harness" / "skills", tmp_path / "harness" / "skills-state.json",
                        standard_roots(tmp_path / "harness", tmp_path / "proj", plugin_roots))


def test_skills_are_found_in_the_claude_agents_and_codex_folders(tmp_path: Path, monkeypatch) -> None:
    harness, claude, agents, codex = _homes(tmp_path, monkeypatch)
    for root, name in ((harness, "from-harness"), (claude, "from-claude"), (agents, "from-agents"), (codex, "from-codex")):
        _skill(root / "skills", name)
    for folder, name in ((".harness", "p-harness"), (".claude", "p-claude"), (".agents", "p-agents")):
        _skill(tmp_path / "proj" / folder / "skills", name)
    found = {s.name: (s.root, s.source) for s in _standard(tmp_path).skills}
    assert found == {"from-harness": ("harness", "user"), "from-claude": ("claude", "user"), "from-agents": ("agents", "user"),
                     "from-codex": ("codex", "user"), "p-harness": ("project-harness", "project"),
                     "p-claude": ("project-claude", "project"), "p-agents": ("project-agents", "project")}


def test_precedence_is_project_then_user_then_plugin_with_harness_first_in_a_level(tmp_path: Path, monkeypatch) -> None:
    harness, claude, agents, codex = _homes(tmp_path, monkeypatch)
    plugin_skills = tmp_path / "plug" / "skills"
    _skill(plugin_skills, "same", body="plugin")
    _skill(codex / "skills", "same", body="codex")
    _skill(agents / "skills", "same", body="agents")
    _skill(claude / "skills", "same", body="claude")
    plugin_root = [SkillRoot(plugin_skills, "plugin", "plugins")]
    assert "codex" not in _standard(tmp_path, plugin_root).load("same") and "claude" in _standard(tmp_path, plugin_root).load("same")
    _skill(harness / "skills", "same", body="harness")
    assert "harness" in _standard(tmp_path, plugin_root).load("same")
    _skill(tmp_path / "proj" / ".agents" / "skills", "same", body="project")
    m = _standard(tmp_path, plugin_root)
    assert "project" in m.load("same")
    assert sorted(s.root for s in m.skills if s.status == "shadowed") == ["agents", "claude", "codex", "harness", "plugins"]


def test_roots_can_be_switched_off_and_the_state_survives_skill_toggles(tmp_path: Path, monkeypatch) -> None:
    _, claude, _, _ = _homes(tmp_path, monkeypatch)
    _skill(claude / "skills", "one")
    _skill(claude / "skills", "two")
    m = _standard(tmp_path)
    rows = {r["id"]: r for r in m.root_rows()}
    assert rows["claude"]["skills"] == 2 and rows["claude"]["enabled"] and rows["agents"]["exists"] is False
    m.set_enabled("one", False)
    m.set_root_enabled("claude", False)
    fresh = _standard(tmp_path)
    assert fresh.skills == [] and {r["id"]: r["enabled"] for r in fresh.root_rows()}["claude"] is False
    assert fresh.root_rows()[1]["skills"] == 2
    state = json.loads((tmp_path / "harness" / "skills-state.json").read_text())
    assert state == {"disabled": ["one"], "roots": {"claude": False}}
    fresh.set_root_enabled("claude", True)
    assert {s.name: s.status for s in fresh.skills} == {"one": "off", "two": "on"}
    with pytest.raises(KeyError, match="unknown skill root nope"):
        fresh.set_root_enabled("nope", False)


def test_claude_code_frontmatter_is_accepted(tmp_path: Path) -> None:
    root = tmp_path / "user"
    (root / "My_Folder").mkdir(parents=True)
    (root / "My_Folder" / "SKILL.md").write_text("---\ndescription: no name given\n---\nbody")
    long = "d" * 1500
    _skill(root, "long", description=long)
    _skill(root, "tooly", **{"allowed-tools": "Bash(git:*)", "model": "opus", "argument-hint": "'[file]'", "user-invocable": "false",
                             "disable-model-invocation": "true"})
    (root / "colon").mkdir()
    (root / "colon" / "SKILL.md").write_text("---\nname: colon\ndescription: Use when: the user asks for X\n---\nbody")
    m = SkillManager(root, None, tmp_path / "state.json")
    by = {s.name: s for s in m.skills}
    assert by["my-folder"].status == "on" and by["my-folder"].description == "no name given"
    assert by["long"].status == "on" and by["long"].description == long
    assert len(by["long"].listing()) < 450 and by["long"].listing().endswith("...") and len(m.block()) < 1200
    assert by["tooly"].auto is False and by["tooly"].user_invocable is False
    assert by["tooly"].extra == {"allowed-tools": "Bash(git:*)", "model": "opus", "argument-hint": "[file]"}
    with pytest.raises(ValueError, match="model only"):
        m.load("tooly", by_person=True)
    assert by["colon"].status == "on" and by["colon"].description == "Use when: the user asks for X"


def test_skill_cli_json_has_root_and_plugin_and_roots_commands(tmp_path: Path, monkeypatch, capsys) -> None:
    _, claude, _, _ = _homes(tmp_path, monkeypatch)
    _skill(claude / "skills", "alpha", **{"allowed-tools": "Read"})
    proj = tmp_path / "proj"
    proj.mkdir()
    assert main(["skill", "list", "--json", "--root", str(proj)]) == 0
    (row,) = json.loads(capsys.readouterr().out)["skills"]
    assert row["root"] == "claude" and row["plugin"] == "" and row["allowed_tools"] == "Read" and row["status"] == "on"
    assert main(["skill", "roots", "--json", "--root", str(proj)]) == 0
    roots = {r["id"]: r for r in json.loads(capsys.readouterr().out)["roots"]}
    assert roots["claude"]["skills"] == 1 and roots["claude"]["enabled"] and "plugins" in roots and "project-claude" in roots
    assert main(["skill", "roots", "off", "claude", "--json", "--root", str(proj)]) == 0
    assert {r["id"]: r["enabled"] for r in json.loads(capsys.readouterr().out)["roots"]}["claude"] is False
    assert main(["skill", "list", "--json", "--root", str(proj)]) == 0
    assert json.loads(capsys.readouterr().out)["skills"] == []
    assert main(["skill", "roots", "on", "nope", "--json", "--root", str(proj)]) == 2
    assert json.loads(capsys.readouterr().out)["ok"] is False