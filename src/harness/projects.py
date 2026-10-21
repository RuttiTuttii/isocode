"""projects the desktop app knows about: a registry in the user's folder and the checks around creating one.

A project is a folder with a git repository. The registry (`<harness home>/projects.json`, written atomically) keeps
the list the app shows in its switcher: name, path, when it was opened last. Nothing here ever deletes a folder: a
project is only added to or removed from the list. Messages are Russian and go to the user as they are, `code` tells
the interface which state of the dialog to draw (see docs/design/settings-projects/SPEC.md, screen B).

The commit rules are chosen so a new project starts with a clean working copy: `.harness/` and `config.yaml` are
ignored through `.git/info/exclude` (nothing tracked is touched, so "files are not changed" holds for a folder that
is opened as a project), and the first commit is empty for a new folder or holds what was already there.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from harness import gitprovision

NAME_MAX = 120
FOLDER_MAX = 64
SCAN_CAP = 10_000
PROJECTS_DIR_NAME = "IsoCode"
REGISTRY_FILE = "projects.json"
HARNESS_ARTEFACTS = {".git", ".harness", "config.yaml"}

_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))}
_IDENTITY_HINTS = ("please tell me who you are", "empty ident name", "unable to auto-detect email", "author identity unknown", "auto-detection is disabled")

StepSink = Callable[[str, bool], None]


class ProjectError(Exception):
    """An expected failure: `message` is shown as is, `code` and `extra` steer the dialog."""

    def __init__(self, message: str, code: str, **extra):
        super().__init__(message)
        self.message = message
        self.code = code
        self.extra = extra


# ---- places ------------------------------------------------------------------------------------------------


def registry_path() -> Path:
    return gitprovision.harness_home() / REGISTRY_FILE


def projects_dir() -> Path:
    # where new projects go unless the person picks another folder; HARNESS_PROJECTS_DIR is for tests and locked profiles
    override = os.environ.get("HARNESS_PROJECTS_DIR", "").strip()
    return Path(override).expanduser() if override else Path.home() / PROJECTS_DIR_NAME


def folder_name(name: str) -> tuple[str, bool]:
    """Project name -> safe folder name and whether it had to be shortened. Cyrillic stays, the OS-forbidden go."""
    text = unicodedata.normalize("NFC", name).strip().lower()
    text = re.sub(r"\s+", "-", text)
    text = _FORBIDDEN.sub("", text)
    text = re.sub(r"-{2,}", "-", text).strip(" .-")
    truncated = len(text) > FOLDER_MAX
    text = text[:FOLDER_MAX].rstrip(" .-")
    if not text:
        text = "project"
    if text.split(".")[0] in _RESERVED:
        text = f"_{text}"
    return text, truncated


def default_path(name: str) -> Path:
    return projects_dir() / folder_name(name)[0]


def suggest(name: str) -> dict:
    folder, truncated = folder_name(name)
    return {
        "name": name.strip(),
        "folder": folder,
        "truncated": truncated,
        "path": str(projects_dir() / folder),
        "projects_dir": str(projects_dir()),
        "home": str(Path.home()),
        "user_root": str(user_root()),
    }


def normalize(path: str | Path) -> Path:
    text = str(path).strip()
    if not text:
        raise ProjectError("Укажите путь к папке.", "path_empty")
    return Path(os.path.abspath(os.path.expanduser(text)))


def project_id(path: str | Path) -> str:
    # one folder is one project, whichever way it was typed
    key = os.path.normcase(os.path.realpath(str(path)))
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _now() -> str:
    # milliseconds, so two projects opened within one second still sort in the order they were opened
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


# ---- registry ----------------------------------------------------------------------------------------------


def _read_registry() -> tuple[list[dict], str]:
    """Entries and a warning ("" when fine). A broken file is set aside, never silently overwritten."""
    path = registry_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], ""
    except OSError as exc:
        raise ProjectError(f"Список проектов не читается: {exc}", "registry_unreadable") from exc
    try:
        data = json.loads(raw)
        items = data["projects"] if isinstance(data, dict) else data
        entries = [dict(item) for item in items if isinstance(item, dict) and isinstance(item.get("path"), str)]
        for item in entries:
            item.setdefault("name", Path(item["path"]).name or item["path"])
            item.setdefault("id", project_id(item["path"]))
            item.setdefault("created_at", "")
            item.setdefault("last_opened_at", "")
        return entries, ""
    except (ValueError, KeyError, TypeError):
        aside = path.with_name(f"{REGISTRY_FILE}.broken")
        try:
            os.replace(path, aside)
        except OSError:
            pass
        return [], f"projects.json был повреждён и отложен как {aside.name}, список начат заново."


def _write_registry(entries: list[dict]) -> None:
    path = registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"version": 1, "projects": entries}, ensure_ascii=False, indent=2)
    fd, tmp = tempfile.mkstemp(prefix=".projects-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except OSError as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise ProjectError(f"Список проектов не сохранился: {exc}", "registry_unwritable") from exc


def _upsert(path: Path, name: str | None, opened: bool) -> dict:
    entries, _ = _read_registry()
    pid = project_id(path)
    now = _now()
    found = next((e for e in entries if e["id"] == pid), None)
    if found is None:
        found = {"id": pid, "name": name or path.name or str(path), "path": str(path), "created_at": now, "last_opened_at": now}
        entries.append(found)
    else:
        if name:
            found["name"] = name
        found["path"] = str(path)
        if opened:
            found["last_opened_at"] = now
    _write_registry(entries)
    return dict(found)


# ---- git helpers -------------------------------------------------------------------------------------------


def _git_exe() -> str | None:
    found = gitprovision.find_git()
    return found.path if found else None


def _run_git(args: list[str], cwd: Path, timeout: float = 60) -> subprocess.CompletedProcess:
    exe = _git_exe()
    if exe is None:
        raise ProjectError("Git не найден. Без него проект не создать.", "need_git", need_git=True)
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run([exe, *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProjectError(f"git не запустился: {exc}", "git_failed") from exc


def _git_text(args: list[str], cwd: Path) -> str | None:
    # a quiet read: None when git is missing or the answer is an error
    try:
        done = _run_git(args, cwd, timeout=10)
    except ProjectError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _repo_top(path: Path) -> Path | None:
    """The repository that is exactly this folder (a folder inside someone else's repo is not a project repo)."""
    top = _git_text(["rev-parse", "--show-toplevel"], path)
    if top is None:
        return path if (path / ".git").exists() and _git_exe() is None else None
    try:
        return path if os.path.samefile(top, path) else None
    except OSError:
        return None


def _git_fail(step: str, done: subprocess.CompletedProcess) -> ProjectError:
    detail = (done.stderr or done.stdout).strip()[:600]
    lowered = detail.lower()
    if any(hint in lowered for hint in _IDENTITY_HINTS):
        return ProjectError(f"git {step}: {detail}", "no_identity", detail=detail)
    return ProjectError(f"git {step}: {detail}", "git_failed", detail=detail)


# ---- probe -------------------------------------------------------------------------------------------------


def _count_files(path: Path) -> int:
    count = 0
    stack = [path]
    while stack and count < SCAN_CAP:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    if current == path and entry.name in (".git", ".harness"):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
                    else:
                        count += 1
        except OSError:
            continue
    return min(count, SCAN_CAP)


def _can_write(folder: Path) -> tuple[bool, str]:
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True, ""
    except OSError as exc:
        return False, str(exc)


def _nearest_existing(path: Path) -> Path | None:
    current = path
    while True:
        if current.exists():
            return current
        if current.parent == current:
            return None
        current = current.parent


def probe(path: str | Path) -> dict:
    """What is at this path and what would creating or opening a project there do. Never raises for a bad folder."""
    try:
        folder = normalize(path)
    except ProjectError as exc:
        return {"path": "", "state": "unavailable", "exists": False, "error": exc.message, "code": exc.code, "git_found": _git_exe() is not None}
    info: dict = {
        "path": str(folder), "state": "new", "exists": False, "is_dir": False, "empty": True, "file_count": 0, "writable": True,
        "is_repo": False, "branch": "", "commit_count": 0, "clean": True, "git_found": _git_exe() is not None, "registered": "",
    }
    pid = project_id(folder)
    try:
        info["registered"] = next((e["id"] for e in _read_registry()[0] if e["id"] == pid), "")
    except ProjectError:
        pass
    example = f"~/{PROJECTS_DIR_NAME}"
    if folder.exists():
        info["exists"] = True
        if not folder.is_dir():
            return {**info, "state": "unavailable", "error": f"{folder} это файл, а не папка.", "code": "not_a_folder"}
        info["is_dir"] = True
        try:
            names = [n for n in os.listdir(folder)]
        except OSError as exc:
            return {**info, "state": "unavailable", "error": f"Папка недоступна: {exc}", "code": "unavailable", "detail": str(exc)}
        info["empty"] = not [n for n in names if n not in HARNESS_ARTEFACTS]
        info["file_count"] = _count_files(folder)
        writable, why = _can_write(folder)
        info["writable"] = writable
        if not writable:
            return {**info, "state": "no_permission", "code": "no_permission", "detail": why,
                    "error": f"Нет прав на запись в {folder}. Выберите папку в своём профиле, например {example}."}
        top = _repo_top(folder)
        if top is not None:
            info["is_repo"] = True
            info["branch"] = _git_text(["symbolic-ref", "--short", "HEAD"], folder) or ""
            info["commit_count"] = int(_git_text(["rev-list", "--count", "HEAD"], folder) or 0)
            status = _git_text(["status", "--porcelain"], folder)
            info["clean"] = status == ""
        if info["is_repo"] and info["commit_count"] > 0:
            info["state"] = "repo"
        elif not info["empty"]:
            info["state"] = "not_empty"
        else:
            info["state"] = "empty"
        return info
    anchor = _nearest_existing(folder)
    if anchor is None:
        return {**info, "state": "unavailable", "writable": False, "code": "unavailable", "error": f"Папка недоступна: {folder} (нет такого диска или пути)."}
    if not anchor.is_dir():
        return {**info, "state": "unavailable", "writable": False, "code": "not_a_folder", "error": f"Папка недоступна: {anchor} это файл, а не папка."}
    writable, why = _can_write(anchor)
    info["writable"] = writable
    if not writable:
        return {**info, "state": "no_permission", "code": "no_permission", "detail": why,
                "error": f"Нет прав на запись в {anchor}. Выберите папку в своём профиле, например {example}."}
    return info


# ---- files of a project ------------------------------------------------------------------------------------


def _exclude_harness_files(folder: Path) -> None:
    # the harness state and config stay out of the repository without touching any tracked file
    raw = _git_text(["rev-parse", "--git-path", "info/exclude"], folder)
    if not raw:
        return
    target = Path(raw) if os.path.isabs(raw) else folder / raw
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        existing = target.read_text(encoding="utf-8") if target.is_file() else ""
        lines = existing.splitlines()
        missing = [rule for rule in (".harness/", "config.yaml") if rule not in lines]
        if missing:
            with target.open("a", encoding="utf-8") as handle:
                if existing and not existing.endswith("\n"):
                    handle.write("\n")
                handle.write("# IsoCode\n" + "\n".join(missing) + "\n")
    except OSError:
        pass


def user_root() -> Path:
    # the model and the guest token are chosen once, on first run, before any project exists: they live here
    return gitprovision.harness_home()


def _seed_from_user_config(config_path: Path, folder: Path) -> None:
    """A new project starts with the providers (and their keys) the person set up on first run."""
    import yaml

    from harness.config import read_secrets, write_secret

    home = user_root()
    source = home / "config.yaml"
    if not source.is_file() or home.resolve() == folder.resolve():
        return
    try:
        user = yaml.safe_load(source.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return
    providers = [p for p in user.get("providers", []) if isinstance(p, dict)] if isinstance(user, dict) else []
    if not providers:
        return
    data = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    data["providers"] = providers
    if isinstance(user.get("cloud"), dict):
        data["cloud"] = user["cloud"]
    config_path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    secrets = read_secrets(home)
    for provider in providers:
        match = re.fullmatch(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}", str(provider.get("api_key", "")))
        if match and match.group(1) in secrets:
            write_secret(folder, match.group(1), secrets[match.group(1)])


def bootstrap(folder: Path) -> dict:
    """config.yaml and the local database, the same files `harness init` writes, without touching .gitignore."""
    from harness.cli import _find_example_config, write_default_config
    from harness.config import default_config_path, load_config
    from harness.db import init_db

    config_path = default_config_path(folder)
    try:
        if not config_path.exists():
            example = _find_example_config()
            if example is not None:
                shutil.copyfile(example, config_path)
            else:
                write_default_config(config_path)
            _seed_from_user_config(config_path, folder)
        config = load_config(config_path)
    except Exception as exc:  # a foreign or broken config.yaml: say so instead of failing somewhere deeper
        if isinstance(exc, OSError):
            raise ProjectError(f"Не удалось записать config.yaml: {exc}", "no_permission", detail=str(exc)) from exc
        raise ProjectError(f"В папке есть config.yaml, который IsoCode не понимает: {str(exc)[:300]}", "config_conflict", detail=str(exc)[:300]) from exc
    try:
        db_path = init_db(folder / config.database.path)
    except OSError as exc:
        raise ProjectError(f"Не удалось создать базу: {exc}", "no_permission", detail=str(exc)) from exc
    return {"config": str(config_path), "db": str(db_path)}


def _git_init(folder: Path) -> None:
    done = _run_git(["init"], folder)
    if done.returncode != 0:
        raise _git_fail("init", done)
    # `init -b` needs git 2.28; this works everywhere
    done = _run_git(["symbolic-ref", "HEAD", "refs/heads/main"], folder)
    if done.returncode != 0:
        raise _git_fail("symbolic-ref", done)
    _exclude_harness_files(folder)


def _first_commit(folder: Path, message: str, add_all: bool) -> None:
    if add_all:
        done = _run_git(["add", "-A"], folder)
        if done.returncode != 0:
            raise _git_fail("add", done)
    done = _run_git(["-c", "commit.gpgsign=false", "commit", "--allow-empty", "-m", message], folder)
    if done.returncode != 0:
        raise _git_fail("commit", done)


def _project_view(entry: dict) -> dict:
    folder = Path(entry["path"])
    available = folder.is_dir()
    view = {**entry, "available": available, "branch": ""}
    if available:
        view["branch"] = _git_text(["symbolic-ref", "--short", "HEAD"], folder) or ""
    return view


# ---- commands ----------------------------------------------------------------------------------------------


def list_projects() -> dict:
    entries, warning = _read_registry()
    entries.sort(key=lambda e: e.get("last_opened_at", ""), reverse=True)
    items = [_project_view(e) for e in entries]
    data = {"projects": items, "last_id": items[0]["id"] if items else "", "projects_dir": str(projects_dir()), "home": str(Path.home()), "user_root": str(user_root()), "git_found": _git_exe() is not None}
    if warning:
        data["warning"] = warning
    return data


def create(name: str, path: str | Path | None = None, init_git: bool = True, step: StepSink | None = None) -> dict:
    """Make the folder (if it is not there), a repository with `main` and a first commit, config and database, then register."""
    say = step or (lambda _step, _ok: None)
    title = name.strip()
    if not title:
        raise ProjectError("Укажите название проекта.", "name_empty")
    if len(title) > NAME_MAX:
        raise ProjectError(f"Название длиннее {NAME_MAX} символов.", "name_long")
    folder = normalize(path) if path not in (None, "") else default_path(title)
    state = probe(folder)
    code = state["state"]
    if code in ("unavailable", "no_permission"):
        raise ProjectError(state["error"], state["code"], probe=state, detail=state.get("detail", ""))
    if code == "repo":
        raise ProjectError("В папке уже есть git-репозиторий. Откройте её как проект.", "is_repo", can_open=True, probe=state)
    if code == "not_empty":
        raise ProjectError(f"Эта папка уже существует и не пуста: файлов {state['file_count']}. Откройте её как проект или выберите другую.", "not_empty", can_open=True, probe=state)
    # a repository without commits is what an earlier attempt left behind: carry on from there
    has_repo = bool(state["is_repo"])
    if init_git and not has_repo and not state["git_found"]:
        raise ProjectError("Git не найден. Без него проект не создать.", "need_git", need_git=True, probe=state)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ProjectError(f"Не удалось создать папку {folder}: {exc}", "no_permission", detail=str(exc)) from exc
    say("mkdir", True)
    if init_git:
        if has_repo:
            _exclude_harness_files(folder)
        else:
            _git_init(folder)
        say("git_init", True)
        _first_commit(folder, "Initial commit", add_all=False)
        say("first_commit", True)
    bootstrap(folder)
    project = _upsert(folder, title, opened=True)
    say("open", True)
    return _project_view(project)


def open_project(path: str | Path | None = None, project_key: str | None = None, name: str | None = None, step: StepSink | None = None) -> dict:
    """Open a registered project by id, or adopt a folder: a repository as it is, any other folder gets one first."""
    say = step or (lambda _step, _ok: None)
    if project_key:
        entries, _ = _read_registry()
        found = next((e for e in entries if e["id"] == project_key), None)
        if found is None:
            raise ProjectError("Такого проекта нет в списке.", "unknown_project")
        folder = Path(found["path"])
        if not folder.is_dir():
            raise ProjectError(f"Папка проекта не найдена: {folder}", "missing", project=_project_view(found))
    else:
        folder = normalize(path or "")
    state = probe(folder)
    code = state["state"]
    if code in ("unavailable", "no_permission"):
        raise ProjectError(state["error"], state["code"], probe=state, detail=state.get("detail", ""))
    if code == "new":
        raise ProjectError(f"Папка не найдена: {folder}", "missing", probe=state)
    say("mkdir", True)
    if not state["is_repo"]:
        if not state["git_found"]:
            raise ProjectError("Git не найден. Без него проект не открыть.", "need_git", need_git=True, probe=state)
        _git_init(folder)
        say("git_init", True)
        _first_commit(folder, "Initial commit (existing files, IsoCode)", add_all=True)
        say("first_commit", True)
    else:
        _exclude_harness_files(folder)
    bootstrap(folder)
    project = _upsert(folder, name, opened=True)
    say("open", True)
    return {**_project_view(project), "was_repo": bool(state["is_repo"])}


def forget(project_key: str) -> dict:
    entries, _ = _read_registry()
    found = next((e for e in entries if e["id"] == project_key), None)
    if found is None:
        raise ProjectError("Такого проекта нет в списке.", "unknown_project")
    _write_registry([e for e in entries if e["id"] != project_key])
    return _project_view(found)


def relocate(project_key: str, path: str | Path) -> dict:
    """Point a project whose folder moved at its new place. The folder is adopted like any other, the name stays."""
    entries, _ = _read_registry()
    found = next((e for e in entries if e["id"] == project_key), None)
    if found is None:
        raise ProjectError("Такого проекта нет в списке.", "unknown_project")
    moved = open_project(path=path, name=found["name"])
    if moved["id"] != project_key:
        entries, _ = _read_registry()
        _write_registry([e for e in entries if e["id"] != project_key])
    return moved
