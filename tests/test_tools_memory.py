"""memory store tests, scopes, provenance, secrets and the prompt block."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.tools.memory import MemoryStore, memory_block


def _store(tmp_path: Path, scope: str = "project") -> MemoryStore:
    return MemoryStore(tmp_path / f"{scope}.json", scope)


def test_add_keeps_provenance_and_survives_a_reload(tmp_path: Path) -> None:
    store = _store(tmp_path)
    entry = store.add("tests run with pytest -q", "user_said", quote="pytest -q", message_id=2)
    again = _store(tmp_path).list()
    assert [e.id for e in again] == ["p1"] and again[0].quote == "pytest -q" and again[0].message_id == 2
    assert entry.source == "user_said"


def test_duplicate_text_returns_the_existing_entry(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first = store.add("use ruff", "inferred")
    assert store.add("use ruff", "inferred").id == first.id and len(store.list()) == 1


@pytest.mark.parametrize("text", ["", "x" * 501, "api_key = sk-abcdefghijklmnopqrstu", "token=abcd1234efgh"])
def test_bad_or_secret_text_is_rejected(tmp_path: Path, text: str) -> None:
    with pytest.raises(ValueError):
        _store(tmp_path).add(text, "inferred")


def test_unknown_source_and_scope_are_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _store(tmp_path).add("a", "guess")
    with pytest.raises(ValueError):
        MemoryStore(tmp_path / "x.json", "team")


def test_edit_disable_and_delete_by_the_person(tmp_path: Path) -> None:
    store = _store(tmp_path)
    entry = store.add("old fact", "inferred", message_id=1)
    edited = store.update(entry.id, text="new fact")
    # a hand edit turns the entry into the person's own words, the agent's guess is gone
    assert edited.source == "user_said" and edited.text == "new fact" and edited.message_id == -1
    store.update(entry.id, enabled=False)
    assert store.list() == [] and len(store.list(enabled_only=False)) == 1
    store.delete(entry.id)
    assert store.list(enabled_only=False) == []
    with pytest.raises(KeyError):
        store.delete(entry.id)


def test_ids_are_scoped_and_never_reused(tmp_path: Path) -> None:
    g, p = _store(tmp_path, "global"), _store(tmp_path, "project")
    a, b = g.add("one", "inferred"), p.add("two", "inferred")
    g.delete(a.id)
    # a deleted id stays retired: an old quote or log line that says g1 must never point at a different entry
    assert (a.id, b.id, g.add("three", "inferred").id) == ("g1", "p1", "g2")
    g.delete("g2")
    assert g.add("four", "inferred").id == "g3"


def test_block_marks_user_words_apart_from_inferences_and_respects_the_budget(tmp_path: Path) -> None:
    g, p = _store(tmp_path, "global"), _store(tmp_path, "project")
    g.add("answers in russian", "user_said", quote="по-русски")
    p.add("probably uses uv", "inferred")
    block = memory_block({"global": g, "project": p})
    assert "g1 [global, user] answers in russian" in block and "p1 [project, inferred] probably uses uv" in block
    assert "never present those as something the person said" in block
    tiny = memory_block({"global": g, "project": p}, budget=20)
    assert "more entries not shown" in tiny
    assert memory_block({}) == ""
