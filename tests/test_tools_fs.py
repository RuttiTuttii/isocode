"""file tool tests, jail, read-before-change rule, exact edit and search."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.tools.fs import MAX_LINES, register_fs
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.store import OutputStore, line_hash


@pytest.fixture()
def reg(tmp_path: Path) -> Registry:
    r = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_fs(r)
    return r


def _call(reg: Registry, name: str, **args):
    return reg.call(ToolCall(name, args))


def test_read_numbers_lines_with_hash_and_range(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("one\ntwo\nthree\n")
    res = _call(reg, "read_file", path="a.py", lines="2-3")
    assert res.ok
    assert res.result.splitlines() == ["a.py (3 lines)", f"2:{line_hash('two')}  two", f"3:{line_hash('three')}  three"]


def test_read_rejects_bad_range_binary_and_directory(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "b.bin").write_bytes(b"ab\0cd")
    (tmp_path / "t.txt").write_text("a\nb\n")
    (tmp_path / "d").mkdir()
    assert "lines must look like" in _call(reg, "read_file", path="t.txt", lines="3-2").error
    assert "lines must look like" in _call(reg, "read_file", path="t.txt", lines="0-1").error
    assert "binary file" in _call(reg, "read_file", path="b.bin").error
    assert "not a file" in _call(reg, "read_file", path="d").error


def test_read_cuts_long_files_and_says_where_to_continue(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "big.txt").write_text("\n".join(f"l{i}" for i in range(MAX_LINES + 50)))
    out = _call(reg, "read_file", path="big.txt").result
    assert f"[cut at line {MAX_LINES + 1}" in out and out.count("\n") == MAX_LINES + 1


@pytest.mark.parametrize("path", ["../x", "/etc/passwd", "a/../../x"])
def test_paths_outside_the_jail_are_rejected(reg: Registry, path: str) -> None:
    for tool, extra in (("read_file", {}), ("write_file", {"content": "x"}), ("list_dir", {})):
        res = _call(reg, tool, path=path, **extra)
        assert not res.ok and "outside the worktree" in res.error


def test_symlink_out_of_the_jail_is_rejected(reg: Registry, tmp_path: Path) -> None:
    outside = tmp_path.parent / "secret.txt"
    outside.write_text("top secret")
    try:
        (tmp_path / "link.txt").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("this system cannot create symlinks")
    assert "outside the worktree" in _call(reg, "read_file", path="link.txt").error
    assert "top secret" not in _call(reg, "grep", pattern="secret").result


@pytest.mark.parametrize("name", [".env", ".env.local", "config.yaml", "state.db", ".git/config"])
def test_protected_files_are_closed_for_read_and_write(reg: Registry, tmp_path: Path, name: str) -> None:
    (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / name).write_text("KEY=abc12345")
    assert "protected path" in _call(reg, "read_file", path=name).error
    assert "protected path" in _call(reg, "write_file", path=name, content="x").error
    assert "KEY" not in _call(reg, "grep", pattern="KEY").result


def test_overwrite_and_edit_need_a_prior_read(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")
    assert "unread" in _call(reg, "write_file", path="a.py", content="x = 2\n").error
    assert "unread" in _call(reg, "edit_file", path="a.py", old="1", new="2").error
    _call(reg, "read_file", path="a.py")
    assert _call(reg, "edit_file", path="a.py", old="1", new="2").ok
    assert (tmp_path / "a.py").read_text() == "x = 2\n"


def test_new_file_needs_no_read_and_can_be_edited_right_away(reg: Registry, tmp_path: Path) -> None:
    assert _call(reg, "write_file", path="pkg/new.py", content="a = 1\n").ok
    assert _call(reg, "edit_file", path="pkg/new.py", old="a = 1", new="a = 5").ok
    assert (tmp_path / "pkg" / "new.py").read_text() == "a = 5\n"


def test_change_after_read_is_detected(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = 1\n")
    _call(reg, "read_file", path="a.py")
    (tmp_path / "a.py").write_text("x = 9\n")
    assert "changed after read" in _call(reg, "edit_file", path="a.py", old="x", new="y").error


def test_edit_requires_a_unique_exact_match(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("a = 1\na = 1\nb = 2\n")
    _call(reg, "read_file", path="a.py")
    assert "matches 2 places" in _call(reg, "edit_file", path="a.py", old="a = 1", new="a = 3").error
    assert "not found" in _call(reg, "edit_file", path="a.py", old="zzz", new="q").error
    assert "must not be empty" in _call(reg, "edit_file", path="a.py", old="", new="q").error
    assert _call(reg, "edit_file", path="a.py", old="b = 2", new="b = 3").ok


def test_grep_finds_with_path_line_hash_and_skips_noise(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "m.py").write_text("def run():\n    pass\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_text("def run")
    res = _call(reg, "grep", pattern="DEF", ignore_case=True, glob="*.py")
    assert res.result == f"src/m.py:1:{line_hash('def run():')}  def run():"
    assert _call(reg, "grep", pattern="nothing-here").result == "no matches"
    assert "bad pattern" in _call(reg, "grep", pattern="(").error


def test_glob_and_list_dir(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("")
    (tmp_path / "src" / "b.txt").write_text("")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "x.py").write_text("")
    assert _call(reg, "glob", pattern="**/*.py").result == "src/a.py"
    assert "relative" in _call(reg, "glob", pattern="../*").error
    assert _call(reg, "list_dir").result.splitlines() == ["src/"]
    assert _call(reg, "list_dir", path="src").result.splitlines() == ["a.py", "b.txt"]


def test_crlf_files_read_without_the_carriage_return_and_hash_like_lf_files(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "w.txt").write_bytes(b"one\r\ntwo\r\n")
    (tmp_path / "u.txt").write_bytes(b"one\ntwo\n")
    crlf = _call(reg, "read_file", path="w.txt").result.splitlines()[1:]
    lf = _call(reg, "read_file", path="u.txt").result.splitlines()[1:]
    assert crlf == lf and all("\r" not in row for row in crlf)
    assert _call(reg, "grep", pattern="two", path="w.txt").result == f"w.txt:2:{line_hash('two')}  two"


def test_edit_keeps_the_line_endings_of_the_file_and_matches_multiline_text(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "w.txt").write_bytes(b"a = 1\r\nb = 2\r\nc = 3\r\n")
    _call(reg, "read_file", path="w.txt")
    assert _call(reg, "edit_file", path="w.txt", old="b = 2\nc = 3", new="b = 20\nc = 30").ok
    assert (tmp_path / "w.txt").read_bytes() == b"a = 1\r\nb = 20\r\nc = 30\r\n"
    assert _call(reg, "edit_file", path="w.txt", old="a = 1", new="a = 10").ok
    (tmp_path / "u.txt").write_bytes(b"x\ny\n")
    _call(reg, "read_file", path="u.txt")
    assert _call(reg, "edit_file", path="u.txt", old="x\ny", new="x\nz").ok and (tmp_path / "u.txt").read_bytes() == b"x\nz\n"


def test_write_file_stores_exactly_the_hashed_bytes_and_keeps_crlf_when_overwriting(reg: Registry, tmp_path: Path) -> None:
    assert _call(reg, "write_file", path="new.txt", content="a\nb\n").ok
    assert (tmp_path / "new.txt").read_bytes() == b"a\nb\n"
    # the hash matches what is on disk, so an edit right after the write needs no second read
    assert _call(reg, "edit_file", path="new.txt", old="a", new="A").ok
    (tmp_path / "w.txt").write_bytes(b"old\r\nlines\r\n")
    _call(reg, "read_file", path="w.txt")
    assert _call(reg, "write_file", path="w.txt", content="new\nlines\n").ok
    assert (tmp_path / "w.txt").read_bytes() == b"new\r\nlines\r\n"
