"""skills: discovery, validation, statuses, the prompt block and loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.skills import SkillManager, discover, estimate_tokens, skills_block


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
    ({"description": ""}, "description is required"), ({"description": "d" * 1025}, "over 1024"),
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
