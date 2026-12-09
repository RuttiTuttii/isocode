"""output store tests, stubs, numbering, anchors and persistence."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.tools import OutputStore, line_hash, strip_ansi


def test_stub_for_success_has_no_tail() -> None:
    store = OutputStore()
    entry = store.put("pytest -q", "a\nb\n5 passed\n", exit_code=0, duration_ms=1200)
    stub = store.stub(entry.id)
    assert "out#1" in stub and "exit 0" in stub and "3 lines" in stub
    assert "tail" not in stub and "5 passed" not in stub


def test_stub_for_failure_carries_numbered_tail() -> None:
    store = OutputStore()
    text = "\n".join(f"line {i}" for i in range(1, 51))
    entry = store.put("make", text, exit_code=2)
    stub = store.stub(entry.id)
    assert "tail (20 lines" in stub
    assert "50:" in stub and "31:" in stub and "30:" not in stub


def test_long_command_is_cut_with_reference() -> None:
    store = OutputStore()
    entry = store.put("echo " + "x" * 500, "", exit_code=0)
    stub = store.stub(entry.id)
    assert "[cut, full text in out#1]" in stub
    assert "x" * 400 not in stub


def test_model_text_hides_ansi_and_secrets_but_ui_keeps_colors() -> None:
    store = OutputStore()
    entry = store.put("run", "\x1b[31mFAIL\x1b[0m token=abcd1234efgh\n", exit_code=1)
    model = store.numbered(entry.id)
    assert "\x1b" not in model and "abcd1234efgh" not in model and "FAIL" in model
    ui = store.ui_lines(entry.id)
    assert ui[0].startswith("\x1b[31mFAIL") and "abcd1234efgh" not in ui[0]


def test_numbers_and_hash_follow_the_stored_line() -> None:
    store = OutputStore()
    entry = store.put("cat f", "alpha\n\x1b[1mbeta\x1b[0m\ngamma\n")
    rows = store.numbered(entry.id, 2, 3).splitlines()
    assert rows[0] == f"2:{line_hash('beta')}  beta"
    assert line_hash("\x1b[1mbeta\x1b[0m") == line_hash("beta")
    assert rows[1].startswith("3:")


def test_range_is_clamped_and_bad_range_raises() -> None:
    store = OutputStore()
    entry = store.put("c", "a\nb\n")
    assert store.numbered(entry.id, 2, 99).count("\n") == 0
    with pytest.raises(ValueError):
        store.numbered(entry.id, 3, 2)
    with pytest.raises(ValueError):
        store.numbered(entry.id, 0, 1)


def test_grep_returns_real_line_numbers_and_rejects_bad_regex() -> None:
    store = OutputStore()
    entry = store.put("c", "ok\nERROR one\nfine\nerror two\n")
    hits = store.grep(entry.id, "error").splitlines()
    assert [h.split(":")[0] for h in hits] == ["2", "4"]
    with pytest.raises(ValueError):
        store.grep(entry.id, "(")


def test_unknown_and_malformed_refs_raise_key_error() -> None:
    store = OutputStore()
    with pytest.raises(KeyError):
        store.get("out#9")
    with pytest.raises(KeyError):
        store.get("../etc/passwd")
    assert strip_ansi("\x1b[32mok\x1b[0m") == "ok"


def test_entries_survive_a_new_store_on_the_same_folder(tmp_path: Path) -> None:
    first = OutputStore(tmp_path / "outputs")
    first.put("one", "x\n", exit_code=0)
    second = OutputStore(tmp_path / "outputs")
    assert second.get("out#1").lines == ["x"]
    assert second.put("two", "y\n").id == "out#2"


def test_get_accepts_a_whole_stub_as_ref():
    # models in code mode pass the stub of run back as is
    store = OutputStore()
    ref = store.put("echo hi", "hi\n", 0, 2).id
    stub = f"{ref} cmd: echo hi\nexit 0 | 2 ms | 1 lines"
    assert store.get(stub).id == ref
    assert store.get(ref.removeprefix("out#")).id == ref
