"""harness files open|reveal: path jail, argv per platform, refusal of programs."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from harness.cli import main
from harness.tools import files as files_mod
from harness.tools.files import FileOpenError, open_project_file, plan_open


@pytest.fixture()
def spawned(monkeypatch) -> list[tuple]:
    calls: list[tuple] = []
    monkeypatch.setattr(files_mod, "_spawn", lambda argv, target, action: calls.append((argv, target.name, action)))
    return calls


@pytest.fixture()
def proj(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    (root / "out").mkdir(parents=True)
    (root / "out" / "report.pdf").write_bytes(b"%PDF")
    (root / "run.bat").write_text("echo hi")
    (tmp_path / "secret.txt").write_text("x")
    return root


def test_open_runs_the_platform_opener_on_the_resolved_file(proj: Path, spawned) -> None:
    info = open_project_file(proj, "./out/../out/report.pdf", "open", platform="linux")
    assert info == {"action": "open", "path": "out/report.pdf", "opener": "xdg-open"}
    assert spawned == [(["xdg-open", str((proj / "out" / "report.pdf").resolve())], "report.pdf", "open")]


@pytest.mark.parametrize("platform,action,expected_head,opener", [
    ("linux", "open", ["xdg-open"], "xdg-open"),
    ("darwin", "open", ["open"], "open"),
    ("darwin", "reveal", ["open", "-R"], "open"),
    ("win32", "reveal", ["explorer"], "explorer"),
])
def test_plan_argv_per_platform(proj: Path, platform: str, action: str, expected_head: list[str], opener: str) -> None:
    target = (proj / "out" / "report.pdf").resolve()
    argv, name = plan_open(action, target, platform)
    assert argv[: len(expected_head)] == expected_head and name == opener
    if platform == "win32":
        assert argv[1] == f"/select,{target}"
    else:
        assert argv[-1] == str(target)


def test_windows_open_uses_startfile(proj: Path) -> None:
    assert plan_open("open", (proj / "out" / "report.pdf").resolve(), "win32") == (None, "startfile")


def test_linux_reveal_opens_the_parent_folder_with_gio_or_xdg(proj: Path, monkeypatch) -> None:
    target = (proj / "out" / "report.pdf").resolve()
    monkeypatch.setattr(files_mod.shutil, "which", lambda name: "/usr/bin/gio" if name == "gio" else None)
    assert plan_open("reveal", target, "linux") == (["gio", "open", str(target.parent)], "gio")
    monkeypatch.setattr(files_mod.shutil, "which", lambda name: None)
    assert plan_open("reveal", target, "linux") == (["xdg-open", str(target.parent)], "xdg-open")


@pytest.mark.parametrize("rel", ["../secret.txt", "/etc/hostname", "out/../../secret.txt", ".", "out/nope.pdf", ""])
def test_refuses_outside_missing_and_empty(proj: Path, spawned, rel: str) -> None:
    with pytest.raises(FileOpenError):
        open_project_file(proj, rel, "open", platform="linux")
    assert spawned == []


def test_refuses_a_symlink_that_leaves_the_project(proj: Path, spawned, tmp_path: Path) -> None:
    (proj / "link.txt").symlink_to(tmp_path / "secret.txt")
    (proj / "dirlink").symlink_to(tmp_path, target_is_directory=True)
    for rel in ("link.txt", "dirlink/secret.txt"):
        with pytest.raises(FileOpenError, match="outside the project"):
            open_project_file(proj, rel, "reveal", platform="linux")
    # a link that stays inside is fine
    (proj / "inner.pdf").symlink_to(proj / "out" / "report.pdf")
    assert open_project_file(proj, "inner.pdf", "open", platform="linux")["path"] == "out/report.pdf"


def test_programs_are_revealed_never_opened(proj: Path, spawned) -> None:
    with pytest.raises(FileOpenError, match="can run as a program"):
        open_project_file(proj, "run.bat", "open", platform="win32")
    assert spawned == []
    assert open_project_file(proj, "run.bat", "reveal", platform="win32")["opener"] == "explorer"


def test_cli_json_envelopes(proj: Path, spawned, capsys, monkeypatch) -> None:
    monkeypatch.setattr(files_mod.sys, "platform", "linux")
    assert main(["files", "open", "out/report.pdf", "--root", str(proj), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "action": "open", "path": "out/report.pdf", "opener": "xdg-open"}
    assert main(["files", "--root", str(proj), "reveal", "out/report.pdf", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "reveal"
    assert main(["files", "open", "../secret.txt", "--root", str(proj), "--json"]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and "outside the project" in out["error"]


def test_completion_form_still_works(proj: Path, capsys) -> None:
    assert main(["files", "--root", str(proj), "--query", "report", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["items"][0]["path"] == "out/report.pdf"


@pytest.mark.skipif(os.name == "nt", reason="no executable bit on windows")
def test_open_refuses_a_file_with_the_executable_bit(tmp_path):
    # macOS open runs such a file in Terminal, so only reveal is allowed
    script = tmp_path / "build"
    script.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
    script.chmod(0o755)
    with pytest.raises(FileOpenError, match="can run as a program"):
        plan_open("open", script, "darwin")
    argv, _ = plan_open("reveal", script, "darwin")
    assert argv == ["open", "-R", str(script)]
