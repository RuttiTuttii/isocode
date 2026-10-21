"""git identity (user.name and user.email) for the commits the agents make: read it and set it from the app."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

EMAIL_RE = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]{2,}$")


class IdentityError(Exception):
    """An expected failure, the message goes to the user as is."""


def validate(name: str, email: str) -> tuple[str, str]:
    name, email = name.strip(), email.strip()
    if not name:
        raise IdentityError("Имя не может быть пустым.")
    if len(name) > 200 or re.search(r"[\x00-\x1f<>]", name):
        raise IdentityError("Имя содержит недопустимые символы или слишком длинное.")
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise IdentityError("E-mail выглядит неверно: нужен вид name@example.com.")
    return name, email


def _git() -> str:
    git = shutil.which("git")
    if not git:
        raise IdentityError("git не найден: сначала установите Git.")
    return git


def _run(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    # a list of arguments, no shell: the values can hold any character without being interpreted
    try:
        return subprocess.run([_git(), *args], cwd=cwd, capture_output=True, text=True, timeout=15, encoding="utf-8")
    except (OSError, subprocess.SubprocessError) as exc:
        raise IdentityError(f"git не запустился: {exc}") from exc


def _get(key: str, scope: str | None, root: Path | None) -> str:
    flag = [f"--{scope}"] if scope else []
    return _run(["config", *flag, "--get", key], root).stdout.strip()


def show(root: str | Path | None = None) -> dict:
    """Effective identity (what a commit would use) plus the global one; root adds the repository view."""
    path = Path(root) if root else None
    if path is not None and not path.is_dir():
        raise IdentityError(f"{path} не существует.")
    effective_root = path if path is not None and (path / ".git").exists() else None
    result = {
        "name": _get("user.name", None, effective_root),
        "email": _get("user.email", None, effective_root),
        "global": {"name": _get("user.name", "global", None), "email": _get("user.email", "global", None)},
    }
    result["set"] = bool(result["name"] and result["email"])
    return result


def set_identity(name: str, email: str, scope: str = "global", root: str | Path | None = None) -> dict:
    name, email = validate(name, email)
    if scope not in ("global", "repo"):
        raise IdentityError("scope должен быть global или repo.")
    path: Path | None = None
    flag = "--global"
    if scope == "repo":
        if not root:
            raise IdentityError("Для области repo нужна папка репозитория (--root).")
        path = Path(root)
        if not (path / ".git").exists():
            raise IdentityError(f"{path} не git-репозиторий.")
        flag = "--local"
    for key, value in (("user.name", name), ("user.email", email)):
        done = _run(["config", flag, key, value], path)
        if done.returncode != 0:
            raise IdentityError(f"git config не сохранил {key}: {(done.stderr or done.stdout).strip()[:200]}")
    return show(path)
