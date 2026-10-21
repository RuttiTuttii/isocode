"""portable git for machines that have none and no admin rights (a college Windows 10, say).

The IsoCode gateway hosts a MinGit zip. `install` fetches its description, streams the zip, checks size and sha256,
unpacks it next to the target under a temporary name and only then renames it into `<harness home>/git`. Whatever
goes wrong on the way, the temporary folder is removed and the previous state stays untouched: there is never a
half unpacked git that `find_git` could pick up. `activate_portable` puts its cmd folder on PATH of this process, so
every subprocess call of the core finds it without knowing where it came from.
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import httpx

DEFAULT_SERVICE_URL = "https://moscow.fragmentzal.store/isocode/api"
ASSET_NAME = "git/windows-x86_64"
GIT_EXE = Path("cmd") / "git.exe"
MAX_UNPACKED = 2 * 1024**3  # a zip bomb guard, MinGit unpacks to a few hundred MB at most
CHUNK = 1 << 16
UNSUPPORTED = "Автоматическая установка Git есть только для Windows x64. Поставьте git через менеджер пакетов (brew, apt, dnf, winget)."

Progress = Callable[[int, int, str], None]  # done bytes, total bytes, stage: download | verify | unpack


class GitProvisionError(Exception):
    """An expected failure with a message that is safe to show to the user as is."""


@dataclass
class GitLocation:
    path: str
    source: str  # path | portable
    version: str = ""


def harness_home() -> Path:
    # HARNESS_HOME replaces the whole ~/.harness folder, handy for tests and for locked down profiles
    override = os.environ.get("HARNESS_HOME", "").strip()
    return Path(override) if override else Path.home() / ".harness"


def portable_root() -> Path:
    return harness_home() / "git"


def portable_exe() -> Path | None:
    exe = portable_root() / GIT_EXE
    return exe if exe.is_file() else None


def is_supported() -> bool:
    # MinGit from the gateway is a Windows x64 build; arm and other systems use their package manager
    return sys.platform == "win32" and platform.machine().lower() in ("amd64", "x86_64")


def asset_url(service_url: str) -> str:
    return f"{service_url.rstrip('/')}/v1/assets/{ASSET_NAME}"


def find_git() -> GitLocation | None:
    """System git first (PATH), then the portable copy this module installed."""
    system = shutil.which("git")
    if system:
        return GitLocation(system, "path")
    exe = portable_exe()
    return GitLocation(str(exe), "portable") if exe else None


def activate_portable() -> str | None:
    """Make the portable git visible to this process when there is no system git. Returns the folder added, if any."""
    if shutil.which("git"):
        return None
    exe = portable_exe()
    if exe is None:
        return None
    folder = str(exe.parent)
    os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
    return folder


def git_version(git: str) -> str:
    try:
        return subprocess.run([git, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


# ---- install -------------------------------------------------------------------------------------------


@dataclass
class AssetInfo:
    version: str
    sha256: str
    size: int
    url: str


def fetch_info(service_url: str, timeout_s: float = 15.0) -> AssetInfo:
    endpoint = asset_url(service_url)
    try:
        resp = httpx.get(endpoint, timeout=timeout_s, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise GitProvisionError(f"Сервис IsoCode недоступен: {type(exc).__name__}: {exc}"[:300]) from exc
    if resp.status_code == 404:
        raise GitProvisionError("На сервисе IsoCode портативный Git пока не опубликован. Установите Git с git-scm.com.")
    if resp.status_code != 200:
        raise GitProvisionError(f"Сервис IsoCode ответил ошибкой {resp.status_code} на запрос Git.")
    try:
        body = resp.json()
        version, digest, size, url = str(body["version"]), str(body["sha256"]).lower(), int(body["size"]), str(body["url"])
    except (ValueError, KeyError, TypeError) as exc:
        raise GitProvisionError("Сервис IsoCode вернул непонятное описание Git.") from exc
    if not re.fullmatch(r"[0-9a-f]{64}", digest) or size <= 0 or not url:
        raise GitProvisionError("Сервис IsoCode вернул неполное описание Git (нет суммы или размера).")
    full = urljoin(endpoint, url)
    if not full.startswith(("http://", "https://")):
        raise GitProvisionError("Сервис IsoCode вернул недопустимую ссылку на Git.")
    return AssetInfo(version, digest, size, full)


def _download(info: AssetInfo, target: Path, progress: Progress | None, timeout_s: float) -> None:
    digest = hashlib.sha256()
    done = 0
    try:
        with httpx.stream("GET", info.url, timeout=httpx.Timeout(timeout_s, read=60.0), follow_redirects=True) as resp:
            if resp.status_code != 200:
                raise GitProvisionError(f"Не удалось скачать Git: сервер ответил {resp.status_code}.")
            with target.open("wb") as handle:
                for chunk in resp.iter_bytes(CHUNK):
                    done += len(chunk)
                    if done > info.size:
                        raise GitProvisionError("Скачанный файл больше заявленного размера, загрузка остановлена.")
                    digest.update(chunk)
                    handle.write(chunk)
                    if progress:
                        progress(done, info.size, "download")
    except httpx.HTTPError as exc:
        raise GitProvisionError(f"Загрузка Git прервалась: {type(exc).__name__}: {exc}"[:300]) from exc
    except OSError as exc:
        raise GitProvisionError(f"Не удалось записать файл на диск: {exc.strerror or exc}") from exc
    if done != info.size:
        raise GitProvisionError(f"Скачано {done} байт вместо {info.size}: файл неполный.")
    if progress:
        progress(done, info.size, "verify")
    if digest.hexdigest() != info.sha256:
        raise GitProvisionError("Контрольная сумма скачанного Git не совпала с заявленной. Файл отброшен.")


def safe_extract(archive: Path, dest: Path, progress: Progress | None = None) -> None:
    """Unpack with zip-slip protection: every member must land inside dest, links and absolute names are refused."""
    base = dest.resolve()
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile as exc:
        raise GitProvisionError("Скачанный архив Git повреждён.") from exc
    with zf:
        members = zf.infolist()
        total = sum(m.file_size for m in members)
        if total > MAX_UNPACKED:
            raise GitProvisionError("Архив Git слишком большой после распаковки.")
        done = 0
        for member in members:
            name = member.filename
            if name.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", name) or ".." in re.split(r"[\\/]", name):
                raise GitProvisionError(f"В архиве небезопасный путь: {name}")
            if stat.S_ISLNK(member.external_attr >> 16):
                raise GitProvisionError(f"В архиве символическая ссылка, это не допускается: {name}")
            target = (base / name).resolve()
            if target != base and base not in target.parents:
                raise GitProvisionError(f"В архиве путь выходит за пределы папки: {name}")
            if member.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out, CHUNK)
            done += member.file_size
            if progress:
                progress(done, total, "unpack")


def _swap_in(staged: Path, final: Path) -> None:
    # atomic rename; an older copy is parked first and put back if the rename fails
    parked = None
    try:
        if final.exists():
            parked = final.with_name(f".git-old-{uuid.uuid4().hex[:8]}")
            os.replace(final, parked)
        os.replace(staged, final)
    except OSError as exc:
        if parked is not None and not final.exists():
            try:
                os.replace(parked, final)
            except OSError:
                pass
        raise GitProvisionError(f"Не удалось поставить Git в {final}: {exc.strerror or exc}") from exc
    if parked is not None:
        shutil.rmtree(parked, ignore_errors=True)


def install(service_url: str, progress: Progress | None = None, *, timeout_s: float = 30.0) -> Path:
    """Download, verify, unpack and move portable git into <harness home>/git. Returns the path of git.exe."""
    if not is_supported():
        raise GitProvisionError(UNSUPPORTED)
    info = fetch_info(service_url or DEFAULT_SERVICE_URL, timeout_s)
    home = harness_home()
    final = portable_root()
    staging = home / f".git-install-{uuid.uuid4().hex[:8]}"
    try:
        staging.mkdir(parents=True)
        archive = staging / "git.zip"
        unpacked = staging / "git"
        _download(info, archive, progress, timeout_s)
        unpacked.mkdir()
        safe_extract(archive, unpacked, progress)
        if not (unpacked / GIT_EXE).is_file():
            raise GitProvisionError("В скачанном архиве нет cmd/git.exe: это не MinGit.")
        archive.unlink()
        _swap_in(unpacked, final)
    except OSError as exc:
        raise GitProvisionError(f"Не удалось подготовить папку для Git: {exc.strerror or exc}") from exc
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return final / GIT_EXE
