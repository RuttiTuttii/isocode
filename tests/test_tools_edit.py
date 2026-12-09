"""multi_edit, apply_patch, move_path, delete_path and the extended read_file."""

from __future__ import annotations

import base64
import sys
import types
from pathlib import Path

import pytest

from harness.tools.fs import register_fs
from harness.tools.patch import register_patch
from harness.tools.paths import register_paths
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.store import OutputStore

PNG = (b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4, "big") + b"IHDR" + (7).to_bytes(4, "big") + (5).to_bytes(4, "big")
       + b"\x08\x06\x00\x00\x00" + b"\0" * 20)


@pytest.fixture()
def reg(tmp_path: Path) -> Registry:
    r = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_fs(r)
    register_patch(r)
    register_paths(r)
    return r


def _call(reg: Registry, name: str, **args):
    return reg.call(ToolCall(name, args))


def _read(reg: Registry, path: str) -> None:
    assert _call(reg, "read_file", path=path).ok


# read_file: slices, pictures, pdf

def test_offset_and_limit_slice_the_file(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("\n".join(f"l{n}" for n in range(1, 11)) + "\n")
    res = _call(reg, "read_file", path="a.txt", offset=3, limit=2)
    assert res.ok and [row.split("  ", 1)[1] for row in res.result.splitlines()[1:]] == ["l3", "l4"]
    assert _call(reg, "read_file", path="a.txt", offset=9).result.splitlines()[-1].endswith("l10")


def test_offset_limit_errors_are_clear(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("x\ny\n")
    assert "either lines or offset/limit" in _call(reg, "read_file", path="a.txt", lines="1-2", offset=1).error
    assert "offset must be at least 1" in _call(reg, "read_file", path="a.txt", offset=0).error
    assert "limit must be at least 1" in _call(reg, "read_file", path="a.txt", limit=0).error
    assert "past the end, the file has 2 lines" in _call(reg, "read_file", path="a.txt", offset=5).error


def test_a_cut_read_points_to_offset(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "big.txt").write_text("\n".join("x" * 10 for _ in range(2500)))
    res = _call(reg, "read_file", path="big.txt")
    assert "[cut at line 2001, continue with offset=2001]" in res.result


def test_a_picture_is_queued_for_the_model_and_described(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "shot.png").write_bytes(PNG)
    res = _call(reg, "read_file", path="shot.png")
    assert res.ok and "image/png" in res.result and "7x5" in res.result and "attached to the next message" in res.result
    (image,) = reg.ctx.images
    assert image.mime == "image/png" and image.name == "shot.png" and base64.b64decode(image.data) == PNG
    # a picture is not a text file: it cannot be edited afterwards
    assert "shot.png" not in reg.ctx.reads


def test_the_picture_is_recognised_by_its_bytes_not_its_name(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "x.dat").write_bytes(PNG)
    assert _call(reg, "read_file", path="x.dat").ok and len(reg.ctx.images) == 1


def test_big_and_too_many_pictures_are_refused(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "huge.png").write_bytes(PNG + b"\0" * (5 * 1024 * 1024))
    assert "over the 5.0 MB limit" in _call(reg, "read_file", path="huge.png").error
    for n in range(4):
        (tmp_path / f"{n}.png").write_bytes(PNG)
        assert _call(reg, "read_file", path=f"{n}.png").ok
    assert "at most 4 pictures per step" in _call(reg, "read_file", path="0.png").error


def test_pictures_in_protected_places_stay_closed(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / ".harness").mkdir()
    (tmp_path / ".harness" / "x.png").write_bytes(PNG)
    assert "protected path" in _call(reg, "read_file", path=".harness/x.png").error
    assert not reg.ctx.images


def test_pdf_without_pypdf_is_a_clear_refusal(reg: Registry, tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4\n%fake")
    monkeypatch.setitem(sys.modules, "pypdf", None)
    err = _call(reg, "read_file", path="a.pdf").error
    assert "pypdf is not installed" in err and "pip install pypdf" in err


def _fake_pypdf(monkeypatch, pages: list[str], encrypted: bool = False):
    class Page:
        def __init__(self, text: str):
            self.text = text

        def extract_text(self) -> str:
            return self.text

    class Reader:
        def __init__(self, path: str):
            self.pages = [Page(p) for p in pages]
            self.is_encrypted = encrypted

        def decrypt(self, password: str) -> int:
            return 0

    monkeypatch.setitem(sys.modules, "pypdf", types.SimpleNamespace(PdfReader=Reader))


def test_pdf_text_comes_with_page_markers(reg: Registry, tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4\n")
    _fake_pypdf(monkeypatch, ["hello\nworld", "second page"])
    res = _call(reg, "read_file", path="a.pdf")
    assert res.ok and res.result.splitlines()[0] == "a.pdf (pdf, 2 pages, 5 lines of text)"
    assert "[page 2]" in res.result and "second page" in res.result
    assert _call(reg, "read_file", path="a.pdf", offset=4, limit=1).result.splitlines()[1].endswith("[page 2]")


def test_scanned_and_encrypted_pdf_are_explained(reg: Registry, tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4\n")
    _fake_pypdf(monkeypatch, ["", "  "])
    assert "no text layer" in _call(reg, "read_file", path="a.pdf").error
    _fake_pypdf(monkeypatch, ["x"], encrypted=True)
    assert "encrypted" in _call(reg, "read_file", path="a.pdf").error


# multi_edit

def test_multi_edit_applies_in_order_and_writes_once(reg: Registry, tmp_path: Path) -> None:
    f = tmp_path / "a.py"
    f.write_text("a = 1\nb = 2\nc = 3\n")
    _read(reg, "a.py")
    res = _call(reg, "multi_edit", path="a.py", edits=[{"old": "a = 1", "new": "a = 10"}, {"old": "a = 10\nb", "new": "a = 10\nB"}])
    assert res.ok and res.result == "edited a.py: 2 edits"
    assert f.read_text() == "a = 10\nB = 2\nc = 3\n"
    # the file counts as read after the edit, a second call needs no new read_file
    assert _call(reg, "multi_edit", path="a.py", edits=[{"old": "c = 3", "new": "c = 4"}]).ok


def test_multi_edit_failure_names_the_edit_and_writes_nothing(reg: Registry, tmp_path: Path) -> None:
    f = tmp_path / "a.py"
    f.write_text("x = 1\nx = 1\ny = 2\n")
    _read(reg, "a.py")
    res = _call(reg, "multi_edit", path="a.py", edits=[{"old": "y = 2", "new": "y = 3"}, {"old": "x = 1", "new": "x = 0"}])
    assert not res.ok and res.error.startswith("ValueError: edit 2: old text matches 2 places") and "nothing was written" in res.error
    res = _call(reg, "multi_edit", path="a.py", edits=[{"old": "y = 2", "new": "y = 3"}, {"old": "zzz", "new": "q"}])
    assert "edit 2: old text not found" in res.error
    assert f.read_text() == "x = 1\nx = 1\ny = 2\n"


def test_multi_edit_replace_all_and_crlf(reg: Registry, tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_bytes(b"x\r\nx\r\ny\r\n")
    _read(reg, "a.txt")
    assert _call(reg, "multi_edit", path="a.txt", edits=[{"old": "x", "new": "z", "replace_all": True}, {"old": "y\n", "new": "w\n"}]).ok
    assert f.read_bytes() == b"z\r\nz\r\nw\r\n"


def test_multi_edit_input_checks(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("x\n")
    assert "refusing to change unread file" in _call(reg, "multi_edit", path="a.txt", edits=[{"old": "x", "new": "y"}]).error
    _read(reg, "a.txt")
    for edits, text in (
        ([], "1..50"),
        ([{"old": "x"}], "edit 1: needs string old and new"),
        ([{"old": "", "new": "y"}], "edit 1: old must not be empty"),
        ([{"old": "x", "new": "y", "all": True}], "unknown keys all"),
        ([{"old": "x", "new": "y", "replace_all": "yes"}], "replace_all must be true or false"),
        (["x"], "edit 1: needs string old and new"),
    ):
        assert text in _call(reg, "multi_edit", path="a.txt", edits=edits).error
    assert "path outside the worktree" in _call(reg, "multi_edit", path="../a.txt", edits=[{"old": "x", "new": "y"}]).error
    (tmp_path / ".env").write_text("K=1\n")
    assert "protected path" in _call(reg, "multi_edit", path=".env", edits=[{"old": "K", "new": "L"}]).error


def test_multi_edit_refuses_a_file_changed_after_the_read(reg: Registry, tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("x\n")
    _read(reg, "a.txt")
    f.write_text("x changed\n")
    assert "file changed after read" in _call(reg, "multi_edit", path="a.txt", edits=[{"old": "x", "new": "y"}]).error


# move_path and delete_path

def test_move_renames_files_and_keeps_them_editable(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("v = 1\n")
    _read(reg, "a.py")
    assert _call(reg, "move_path", src="a.py", dst="pkg/b.py").result == "moved a.py to pkg/b.py"
    assert not (tmp_path / "a.py").exists() and (tmp_path / "pkg" / "b.py").read_text() == "v = 1\n"
    assert _call(reg, "edit_file", path="pkg/b.py", old="v = 1", new="v = 2").ok


def test_move_moves_a_folder_and_its_read_records(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "x.txt").write_text("1\n")
    _read(reg, "d/x.txt")
    assert _call(reg, "move_path", src="d", dst="e").ok
    assert _call(reg, "edit_file", path="e/x.txt", old="1", new="2").ok


def test_move_refuses_bad_targets(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "b.txt").write_text("b")
    (tmp_path / "d").mkdir()
    (tmp_path / ".git").mkdir()
    (tmp_path / ".env").write_text("K=1")
    cases = [
        (dict(src="missing", dst="x"), "source does not exist"),
        (dict(src="a.txt", dst="b.txt"), "destination already exists"),
        (dict(src="d", dst="d/inner"), "into itself"),
        (dict(src=".", dst="x"), "project root"),
        (dict(src="a.txt", dst="../out.txt"), "outside the worktree"),
        (dict(src=".git", dst="g"), "protected path"),
        (dict(src="a.txt", dst=".git/a"), "protected path"),
        (dict(src=".env", dst="e"), "protected path"),
        (dict(src="a.txt", dst=".harness/a"), "protected path"),
        (dict(src="a.txt", dst="config.yaml"), "protected path"),
    ]
    for args, text in cases:
        assert text in _call(reg, "move_path", **args).error, args
    assert (tmp_path / "a.txt").exists() and (tmp_path / ".env").exists()


def test_move_of_a_symlink_moves_the_link_not_its_target(reg: Registry, tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-outside.txt"
    outside.write_text("secret")
    (tmp_path / "link").symlink_to(outside)
    assert _call(reg, "move_path", src="link", dst="link2").ok
    assert outside.read_text() == "secret" and (tmp_path / "link2").is_symlink() and not (tmp_path / "link").exists()
    assert _call(reg, "delete_path", path="link2").ok
    assert outside.read_text() == "secret"


def test_symlinked_folder_cannot_lead_out_of_the_project(reg: Registry, tmp_path: Path) -> None:
    outside = tmp_path.parent / f"{tmp_path.name}-dir"
    outside.mkdir()
    (outside / "f.txt").write_text("x")
    (tmp_path / "ln").symlink_to(outside, target_is_directory=True)
    assert "outside the worktree" in _call(reg, "delete_path", path="ln/f.txt").error
    assert "outside the worktree" in _call(reg, "move_path", src="ln/f.txt", dst="f.txt").error
    assert (outside / "f.txt").exists()


def test_delete_file_and_folder_rules(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("a")
    (tmp_path / "d" / "sub").mkdir(parents=True)
    (tmp_path / "d" / "sub" / "f.txt").write_text("1")
    (tmp_path / "d" / "g.txt").write_text("2")
    assert _call(reg, "delete_path", path="a.txt").result == "deleted a.txt"
    err = _call(reg, "delete_path", path="d").error
    assert "is a directory" in err and "recursive=true" in err
    assert _call(reg, "delete_path", path="d", recursive=False).error == err
    assert _call(reg, "delete_path", path="d", recursive=True).result == "deleted directory d (2 files)"
    assert not (tmp_path / "d").exists()
    assert "does not exist" in _call(reg, "delete_path", path="d").error


def test_delete_refuses_control_state_secrets_and_the_root(reg: Registry, tmp_path: Path) -> None:
    for name in (".git", ".harness"):
        (tmp_path / name).mkdir()
        assert "protected path" in _call(reg, "delete_path", path=name, recursive=True).error
        assert (tmp_path / name).exists()
    (tmp_path / ".env").write_text("K=1")
    assert "protected path" in _call(reg, "delete_path", path=".env").error
    assert "project root" in _call(reg, "delete_path", path=".", recursive=True).error
    assert "project root" in _call(reg, "delete_path", path="a/..", recursive=True).error
    assert "outside the worktree" in _call(reg, "delete_path", path="../x", recursive=True).error
    # a folder that holds a secret or a nested repository is not deleted at all
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "ok.txt").write_text("1")
    (tmp_path / "app" / ".env.local").write_text("K=1")
    err = _call(reg, "delete_path", path="app", recursive=True).error
    assert "contains a protected path (app/.env.local)" in err and (tmp_path / "app" / "ok.txt").exists()
    (tmp_path / "vendor" / ".git").mkdir(parents=True)
    assert "protected path" in _call(reg, "delete_path", path="vendor", recursive=True).error


def test_delete_forgets_the_read_record(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("a")
    _read(reg, "a.txt")
    assert _call(reg, "delete_path", path="a.txt").ok
    assert "a.txt" not in reg.ctx.reads


# apply_patch

def _diff(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def test_patch_changes_a_file(reg: Registry, tmp_path: Path) -> None:
    f = tmp_path / "a.py"
    f.write_text("one\ntwo\nthree\nfour\n")
    _read(reg, "a.py")
    res = _call(reg, "apply_patch", patch=_diff("--- a/a.py", "+++ b/a.py", "@@ -1,4 +1,4 @@", " one", "-two", "+TWO", " three", " four"))
    assert res.ok and res.result == "patch applied: changed a.py (1 hunks, +1 -1)"
    assert f.read_text() == "one\nTWO\nthree\nfour\n"
    # written files count as read
    assert _call(reg, "edit_file", path="a.py", old="TWO", new="2").ok


def test_patch_creates_and_deletes_files_in_one_call(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "old.txt").write_text("bye\n")
    _read(reg, "old.txt")
    patch = _diff(
        "diff --git a/new/n.txt b/new/n.txt", "new file mode 100644", "index 0000000..1111111",
        "--- /dev/null", "+++ b/new/n.txt", "@@ -0,0 +1,2 @@", "+hello", "+world",
        "--- a/old.txt", "+++ /dev/null", "@@ -1 +0,0 @@", "-bye",
    )
    res = _call(reg, "apply_patch", patch=patch)
    assert res.ok and "created new/n.txt" in res.result and "deleted old.txt" in res.result
    assert (tmp_path / "new" / "n.txt").read_text() == "hello\nworld\n" and not (tmp_path / "old.txt").exists()


def test_patch_with_several_hunks_and_shifted_line_numbers(reg: Registry, tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("".join(f"line{n}\n" for n in range(1, 21)))
    _read(reg, "a.txt")
    # the header numbers are off by 3 on purpose: the context is what decides
    patch = _diff("--- a/a.txt", "+++ b/a.txt", "@@ -2,3 +2,4 @@", " line5", "+extra", " line6", " line7",
                  "@@ -12,2 +13,2 @@", " line16", "-line17", "+LINE17")
    assert _call(reg, "apply_patch", patch=patch).ok
    lines = f.read_text().splitlines()
    assert lines[4:7] == ["line5", "extra", "line6"] and "LINE17" in lines and "line17" not in lines


def test_patch_mismatch_names_hunk_and_line_and_writes_nothing(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("one\ntwo\n")
    (tmp_path / "b.txt").write_text("x\n")
    _read(reg, "a.txt")
    _read(reg, "b.txt")
    patch = _diff("--- a/b.txt", "+++ b/b.txt", "@@ -1 +1 @@", "-x", "+y",
                  "--- a/a.txt", "+++ b/a.txt", "@@ -1,2 +1,2 @@", " one", "-three", "+3")
    err = _call(reg, "apply_patch", patch=patch).error
    assert "a.txt: hunk 1" in err and "line 2 of the hunk is not in the file: 'three'" in err and "nothing was written" in err
    # the first file of the patch was fine, but it is not touched either
    assert (tmp_path / "b.txt").read_text() == "x\n"


def test_patch_requires_a_read_and_existing_state(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("x\n")
    change = _diff("--- a/a.txt", "+++ b/a.txt", "@@ -1 +1 @@", "-x", "+y")
    assert "refusing to change unread file" in _call(reg, "apply_patch", patch=change).error
    _read(reg, "a.txt")
    (tmp_path / "a.txt").write_text("x2\n")
    assert "file changed after read" in _call(reg, "apply_patch", patch=change).error
    assert "already exists" in _call(reg, "apply_patch", patch=_diff("--- /dev/null", "+++ b/a.txt", "@@ -0,0 +1 @@", "+z")).error
    assert "does not exist" in _call(reg, "apply_patch", patch=_diff("--- a/none.txt", "+++ b/none.txt", "@@ -1 +1 @@", "-x", "+y")).error


def test_patch_path_checks_match_the_file_tools(reg: Registry, tmp_path: Path) -> None:
    for name, text in (("../out.txt", "outside the worktree"), (".env", "protected path"), (".git/config", "protected path"),
                       (".harness/x", "protected path"), ("config.yaml", "protected path")):
        err = _call(reg, "apply_patch", patch=_diff("--- /dev/null", f"+++ {name}", "@@ -0,0 +1 @@", "+z")).error
        assert text in err, name
    assert not (tmp_path.parent / "out.txt").exists()
    (tmp_path / "d").mkdir()
    assert "not a file path" in _call(reg, "apply_patch", patch=_diff("--- /dev/null", "+++ d", "@@ -0,0 +1 @@", "+z")).error


def test_patch_rejects_renames_binary_garbage_and_oversize(reg: Registry) -> None:
    assert "use move_path" in _call(reg, "apply_patch", patch="rename from a\nrename to b\n").error
    assert "binary patches" in _call(reg, "apply_patch", patch="Binary files a/x and b/x differ\n").error
    assert "no file changes found" in _call(reg, "apply_patch", patch="just some words\n").error
    assert "without a --- and +++ file header" in _call(reg, "apply_patch", patch="@@ -1 +1 @@\n-a\n+b\n").error
    assert "starts with a space, + or -" in _call(reg, "apply_patch", patch="--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\nplain\n").error
    assert "renames are not supported" in _call(reg, "apply_patch", patch="--- a/x\n+++ b/y\n@@ -1 +1 @@\n-a\n+b\n").error
    assert "over 400000 characters" in _call(reg, "apply_patch", patch="x" * 400_001).error


def test_patch_keeps_crlf_and_missing_final_newline(reg: Registry, tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_bytes(b"one\r\ntwo\r\nlast")
    _read(reg, "a.txt")
    patch = _diff("--- a/a.txt", "+++ b/a.txt", "@@ -1,3 +1,3 @@", " one", "-two", "+2", " last", "\\ No newline at end of file")
    assert _call(reg, "apply_patch", patch=patch).ok
    assert f.read_bytes() == b"one\r\n2\r\nlast"


def test_patch_tolerates_stripped_empty_context_and_trailing_blanks(reg: Registry, tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("a\n\nb\n")
    _read(reg, "a.txt")
    patch = "--- a/a.txt\n+++ b/a.txt\n@@ -1,3 +1,3 @@\n a\n\n-b\n+B\n\n\n"
    assert _call(reg, "apply_patch", patch=patch).ok and f.read_text() == "a\n\nB\n"


def test_two_patches_for_one_file_apply_in_order(reg: Registry, tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("1\n2\n")
    _read(reg, "a.txt")
    patch = _diff("--- a/a.txt", "+++ b/a.txt", "@@ -1 +1 @@", "-1", "+one",
                  "--- a/a.txt", "+++ b/a.txt", "@@ -1,2 +1,2 @@", " one", "-2", "+two")
    assert _call(reg, "apply_patch", patch=patch).ok and f.read_text() == "one\ntwo\n"


def test_a_delete_patch_must_remove_everything(reg: Registry, tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("1\n2\n")
    _read(reg, "a.txt")
    err = _call(reg, "apply_patch", patch=_diff("--- a/a.txt", "+++ /dev/null", "@@ -1 +0,0 @@", "-1")).error
    assert "must remove every line" in err and (tmp_path / "a.txt").exists()


def test_ambiguous_hunk_asks_for_more_context(reg: Registry, tmp_path: Path) -> None:
    f = tmp_path / "a.txt"
    f.write_text("x\nmid\nx\n")
    _read(reg, "a.txt")
    err = _call(reg, "apply_patch", patch=_diff("--- a/a.txt", "+++ b/a.txt", "@@ -20 +20 @@", "-x", "+y")).error
    assert "matches several places and its line numbers" in err and f.read_text() == "x\nmid\nx\n"
