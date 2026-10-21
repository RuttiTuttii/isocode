"""project registry and the checks around creating or opening a project (the states of the "new project" dialog)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from harness import gitprovision, projects
from harness.cli import main
from harness.projects import ProjectError

# the same vectors live in ui/scripts/projects.test.ts, the folder name is computed in both places
FOLDER_VECTORS = [
    ("landing-page", "landing-page", False),
    ("Landing Page", "landing-page", False),
    ("  Мой  Проект  ", "мой-проект", False),
    ('a<b>c:d"e/f\\g|h?i*j', "abcdefghij", False),
    ("v2.0.", "v2.0", False),
    ("...", "project", False),
    ("CON", "_con", False),
    ("nul.txt", "_nul.txt", False),
    ("a" * 70, "a" * 64, True),
    ("Внутренний сервис платежей и выставления счетов для партнёров (вторая версия)", "внутренний-сервис-платежей-и-выставления-счетов-для-партнёров-(в", True),
    ("a - b", "a-b", False),
]


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch):
    # a private harness home, projects folder and commit identity: nothing of the real machine is read or written
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "harness-home"))
    monkeypatch.setenv("HARNESS_PROJECTS_DIR", str(tmp_path / "IsoCode"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.com")
    return tmp_path


def _git(path: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=path, check=True, capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize("name,folder,truncated", FOLDER_VECTORS)
def test_folder_name_vectors(name, folder, truncated):
    assert projects.folder_name(name) == (folder, truncated)


def test_suggest_puts_the_project_under_the_projects_folder(home):
    data = projects.suggest("Мой Проект")
    assert data["path"] == str(home / "IsoCode" / "мой-проект")
    assert data["truncated"] is False


def test_create_makes_folder_repo_config_and_registers(home):
    steps: list[tuple[str, bool]] = []
    project = projects.create("Landing Page", None, True, lambda s, ok: steps.append((s, ok)))
    folder = Path(project["path"])
    assert folder == home / "IsoCode" / "landing-page"
    assert [s for s, _ in steps] == ["mkdir", "git_init", "first_commit", "open"]
    assert _git(folder, "symbolic-ref", "--short", "HEAD") == "main"
    assert _git(folder, "rev-list", "--count", "HEAD") == "1"
    # a clean working copy: config and state are excluded, not left untracked
    assert _git(folder, "status", "--porcelain") == ""
    assert (folder / "config.yaml").is_file() and (folder / ".harness" / "harness.db").is_file()
    assert not (folder / ".gitignore").exists()
    listed = projects.list_projects()
    assert [p["name"] for p in listed["projects"]] == ["Landing Page"]
    assert listed["projects"][0]["available"] is True and listed["projects"][0]["branch"] == "main"
    assert listed["last_id"] == project["id"]


def test_create_without_git_only_needs_the_files(home, monkeypatch):
    monkeypatch.setattr(gitprovision, "find_git", lambda: None)
    project = projects.create("plain", None, False)
    assert (Path(project["path"]) / "config.yaml").is_file()
    assert not (Path(project["path"]) / ".git").exists()


def test_missing_git_is_a_flag_for_the_download_button(home, monkeypatch):
    monkeypatch.setattr(gitprovision, "find_git", lambda: None)
    with pytest.raises(ProjectError) as caught:
        projects.create("x", None, True)
    assert caught.value.code == "need_git" and caught.value.extra["need_git"] is True
    assert not (home / "IsoCode" / "x").exists()


def test_non_empty_folder_is_offered_as_an_opening(home):
    folder = home / "old"
    folder.mkdir()
    (folder / "a.txt").write_text("a", encoding="utf-8")
    (folder / "sub").mkdir()
    (folder / "sub" / "b.txt").write_text("b", encoding="utf-8")
    with pytest.raises(ProjectError) as caught:
        projects.create("old", folder, True)
    assert caught.value.code == "not_empty" and caught.value.extra["can_open"] is True
    assert caught.value.extra["probe"]["file_count"] == 2
    opened = projects.open_project(path=folder)
    assert opened["was_repo"] is False and opened["name"] == "old"
    # what was there is committed, nothing is touched or added to the tree
    assert sorted(_git(folder, "ls-files").split()) == ["a.txt", "sub/b.txt"]
    assert _git(folder, "status", "--porcelain") == ""
    assert (folder / "a.txt").read_text(encoding="utf-8") == "a"


def test_existing_repository_is_opened_as_it_is(home):
    folder = home / "repo"
    folder.mkdir()
    _git(folder, "init", "-b", "trunk")
    (folder / "f.txt").write_text("f", encoding="utf-8")
    _git(folder, "add", "-A")
    _git(folder, "commit", "-m", "one")
    with pytest.raises(ProjectError) as caught:
        projects.create("repo", folder, True)
    assert caught.value.code == "is_repo" and caught.value.extra["probe"]["branch"] == "trunk"
    assert caught.value.extra["probe"]["commit_count"] == 1 and caught.value.extra["probe"]["clean"] is True
    opened = projects.open_project(path=folder, name="Мой репозиторий")
    assert opened["was_repo"] is True and opened["branch"] == "trunk"
    assert _git(folder, "rev-list", "--count", "HEAD") == "1"
    assert _git(folder, "status", "--porcelain") == ""


def test_folder_inside_another_repository_is_not_that_repository(home):
    outer = home / "outer"
    outer.mkdir()
    _git(outer, "init", "-b", "main")
    state = projects.probe(outer / "inner")
    assert state["state"] == "new" and state["is_repo"] is False
    (outer / "inner").mkdir()
    assert projects.probe(outer / "inner")["state"] == "empty"


def test_file_instead_of_folder_is_unavailable(home):
    target = home / "file.txt"
    target.write_text("x", encoding="utf-8")
    with pytest.raises(ProjectError) as caught:
        projects.create("x", target, True)
    assert caught.value.code == "not_a_folder"
    assert str(target) in caught.value.message


@pytest.mark.skipif(sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="needs a read-only folder")
def test_no_write_rights_names_the_folder_and_suggests_the_profile(home):
    locked = home / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        with pytest.raises(ProjectError) as caught:
            projects.create("x", locked / "x", True)
    finally:
        locked.chmod(0o700)
    assert caught.value.code == "no_permission"
    assert caught.value.message.startswith(f"Нет прав на запись в {locked}.")
    assert "~/IsoCode" in caught.value.message


def test_failed_commit_keeps_the_folder_and_a_retry_picks_it_up(home, monkeypatch):
    # no identity anywhere: the commit is refused, the dialog gets a code that leads to the settings of the commit name
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.delenv(f"GIT_{who}_NAME")
        monkeypatch.delenv(f"GIT_{who}_EMAIL")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "user.useConfigOnly")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "true")
    with pytest.raises(ProjectError) as caught:
        projects.create("retry", None, True)
    assert caught.value.code == "no_identity"
    folder = home / "IsoCode" / "retry"
    assert (folder / ".git").is_dir() and projects.list_projects()["projects"] == []
    monkeypatch.delenv("GIT_CONFIG_COUNT")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.com")
    project = projects.create("retry", None, True)
    assert Path(project["path"]) == folder and _git(folder, "rev-list", "--count", "HEAD") == "1"


def test_forget_keeps_the_folder_and_relocate_follows_a_moved_folder(home):
    project = projects.create("moved", None, True)
    folder = Path(project["path"])
    forgotten = projects.forget(project["id"])
    assert folder.is_dir() and projects.list_projects()["projects"] == [] and forgotten["name"] == "moved"
    again = projects.open_project(path=folder, name="moved")
    assert again["id"] == project["id"]
    target = home / "elsewhere"
    folder.rename(target)
    listed = projects.list_projects()["projects"][0]
    assert listed["available"] is False
    with pytest.raises(ProjectError) as caught:
        projects.open_project(project_key=project["id"])
    assert caught.value.code == "missing"
    relocated = projects.relocate(project["id"], target)
    assert relocated["name"] == "moved" and relocated["available"] is True
    assert [p["path"] for p in projects.list_projects()["projects"]] == [str(target)]


def test_list_is_ordered_by_last_opened(home):
    first = projects.create("one", None, True)
    second = projects.create("two", None, True)
    assert projects.list_projects()["last_id"] == second["id"]
    projects.open_project(project_key=first["id"])
    assert [p["name"] for p in projects.list_projects()["projects"]] == ["one", "two"]


def test_registry_is_written_atomically_and_a_broken_one_is_set_aside(home):
    projects.create("keep", None, True)
    path = projects.registry_path()
    assert json.loads(path.read_text(encoding="utf-8"))["projects"][0]["name"] == "keep"
    assert not list(path.parent.glob(".projects-*.tmp"))
    path.write_text("{not json", encoding="utf-8")
    listed = projects.list_projects()
    assert listed["projects"] == [] and "отложен" in listed["warning"]
    assert path.with_name("projects.json.broken").is_file()


def test_foreign_config_yaml_is_reported(home):
    folder = home / "alien"
    folder.mkdir()
    (folder / "config.yaml").write_text("providers: 5\n", encoding="utf-8")
    with pytest.raises(ProjectError) as caught:
        projects.open_project(path=folder)
    assert caught.value.code == "config_conflict"


def test_cli_create_streams_steps_then_one_envelope(home, capsys):
    code = main(["project", "create", "--name", "cli demo", "--json"])
    lines = capsys.readouterr().out.strip().splitlines()
    assert code == 0
    events = [json.loads(line) for line in lines[:-1]]
    assert [e["step"] for e in events] == ["mkdir", "git_init", "first_commit", "open"] and all(e["event"] == "step" for e in events)
    envelope = json.loads(lines[-1])
    assert envelope["ok"] is True and envelope["project"]["name"] == "cli demo"


def test_cli_errors_carry_code_and_hints(home, capsys):
    folder = home / "full"
    folder.mkdir()
    (folder / "x").write_text("x", encoding="utf-8")
    code = main(["project", "create", "--name", "full", "--path", str(folder), "--json"])
    payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert code == 1 and payload["ok"] is False and payload["code"] == "not_empty" and payload["can_open"] is True


def test_cli_list_probe_suggest_forget(home, capsys):
    assert main(["project", "list", "--json"]) == 0
    empty = json.loads(capsys.readouterr().out)
    assert empty["projects"] == [] and empty["projects_dir"] == str(home / "IsoCode")
    main(["project", "create", "--name", "a", "--json"])
    created = json.loads(capsys.readouterr().out.strip().splitlines()[-1])["project"]
    main(["project", "probe", "--path", created["path"], "--json"])
    assert json.loads(capsys.readouterr().out)["state"] == "repo"
    main(["project", "suggest", "--name", "Привет Мир", "--json"])
    assert json.loads(capsys.readouterr().out)["folder"] == "привет-мир"
    assert main(["project", "forget", "--id", created["id"], "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["project"]["id"] == created["id"]
    assert main(["project", "forget", "--id", "nope", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["code"] == "unknown_project"


def test_init_command_is_untouched(tmp_path, capsys):
    repo = tmp_path / "plain"
    repo.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    assert main(["init", "--root", str(repo), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["tables"] == 13
    assert ".harness/" in (repo / ".gitignore").read_text(encoding="utf-8")


def test_new_project_inherits_the_model_chosen_on_first_run(home, capsys):
    # first run has no project yet: provider and key go to the user's own folder, a new project is seeded from it
    user = projects.user_root()
    stdin_key = "sk-test-123\n"
    import io

    sys.stdin = io.StringIO(stdin_key)
    try:
        assert main(["provider", "add", "--root", str(user), "--name", "openai", "--base-url", "https://api.openai.com",
                     "--protocol", "openai", "--model", "m1", "--key-stdin", "--json"]) == 0
    finally:
        sys.stdin = sys.__stdin__
    capsys.readouterr()
    project = projects.create("seeded", None, True)
    from harness.config import load_config, read_secrets

    config = load_config(Path(project["path"]) / "config.yaml")
    assert [p.name for p in config.providers] == ["openai"] and config.providers[0].default_model == "m1"
    assert config.providers[0].api_key == "sk-test-123"
    assert read_secrets(Path(project["path"]))["OPENAI_API_KEY"] == "sk-test-123"
    assert _git(Path(project["path"]), "status", "--porcelain") == ""
    assert projects.list_projects()["user_root"] == str(user)
