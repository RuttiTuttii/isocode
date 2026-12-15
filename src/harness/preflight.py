"""preflight: everything that can be wrong on a fresh machine, found before the first task instead of during it.

Each check returns one row (id, status, texts for the user). `fail` with `blocking` means the app cannot do its job
and the ui shows the critical-error screen; `warn` is shown but never stops anything. Network probes run in
parallel with a short timeout, so a dead network costs seconds, not minutes. The same rows feed the cli
(`harness preflight --json`), the setup wizard and the tests.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx

from harness import gitprovision
from harness.config import HarnessConfig, default_config_path, load_config
from harness.sandbox.runner import detect_runtime, resolve_backend
from harness.sandbox.wasi import find_assets

MIN_FREE_BLOCK = 200 * 1024 * 1024
MIN_FREE_WARN = 1024 * 1024 * 1024
CLOCK_SKEW_WARN_S = 300
NEUTRAL_PROBES = ("https://github.com", "https://one.one.one.one/cdn-cgi/trace")
# the one file whose digest is pinned in the code, the rest is checked against the manifest next to it
PINNED_WASM_SHA256 = "e5dc5a398b07b54ea8fdb503bf68fb583d533f10ec3f930963e02b9505f7a763"


@dataclass
class Check:
    id: str
    title: str
    status: str  # ok | info | warn | fail
    detail: str = ""
    hint: str = ""
    blocking: bool = False
    ms: int = 0
    data: dict = field(default_factory=dict)


@dataclass
class Probe:
    url: str
    status: int | None = None
    error: str = ""
    date: str = ""
    ms: int = 0

    @property
    def reachable(self) -> bool:
        # any http answer proves the host is there; 401 and 404 are normal for an api root
        return self.status is not None and self.status < 500


def http_probe(url: str, timeout_s: float) -> Probe:
    started = time.monotonic()
    try:
        resp = httpx.get(url, timeout=timeout_s, follow_redirects=True)
        return Probe(url, resp.status_code, "", resp.headers.get("date", ""), int((time.monotonic() - started) * 1000))
    except httpx.HTTPError as exc:
        return Probe(url, None, f"{type(exc).__name__}: {exc}"[:200], "", int((time.monotonic() - started) * 1000))


def _timed(fn: Callable[[], Check]) -> Check:
    started = time.monotonic()
    try:
        result = fn()
    except Exception as exc:  # a broken check must not take the report down with it
        result = Check("internal", "Внутренняя ошибка проверки", "warn", f"{type(exc).__name__}: {exc}"[:200])
    result.ms = int((time.monotonic() - started) * 1000)
    return result


# ---- local checks --------------------------------------------------------------------------------------


def check_platform() -> Check:
    system = platform.system()
    arch = platform.machine().lower()
    frozen = bool(getattr(sys, "frozen", False))
    data = {"system": system, "release": platform.release(), "arch": arch, "python": platform.python_version(), "frozen": frozen}
    detail = f"{platform.platform()}, {arch}, ядро {'в составе приложения' if frozen else 'python ' + platform.python_version()}"
    if sys.maxsize <= 2**32:
        return Check("platform", "Система", "fail", "32-разрядная система", "Нужна 64-разрядная Windows, macOS или Linux.", True, data=data)
    elevated = False
    try:
        elevated = bool(ctypes.windll.shell32.IsUserAnAdmin()) if system == "Windows" else os.geteuid() == 0  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        pass
    data["elevated"] = elevated
    if elevated:
        return Check("platform", "Система", "warn", detail + ", запущено с повышенными правами", "Запускайте без прав администратора: агентам они не нужны.", data=data)
    return Check("platform", "Система", "ok", detail, data=data)


def check_git(root: Path) -> list[Check]:
    found = gitprovision.find_git()
    if not found:
        return [Check("git", "Git", "fail", "git не найден в PATH", "Установите Git (git-scm.com) и перезапустите приложение.", True, data={"installable": False})]
    git = found.path
    where = {"source": found.source, "path": git}
    try:
        out = subprocess.run([git, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return [Check("git", "Git", "fail", f"git не запускается: {exc}", "Переустановите Git.", True, data=where)]
    match = re.search(r"(\d+)\.(\d+)", out)
    version = (int(match.group(1)), int(match.group(2))) if match else (0, 0)
    if version < (2, 5):  # git worktree appeared in 2.5
        return [Check("git", "Git", "fail", out, "Нужен Git 2.5 или новее (worktree).", True, data={"version": out, **where})]
    rows = [Check("git", "Git", "ok", out, data={"version": out, **where})]
    identity = [
        subprocess.run([git, "config", "--get", key], capture_output=True, text=True, timeout=10).stdout.strip()
        for key in ("user.name", "user.email")
    ]
    if not all(identity):
        rows.append(
            Check(
                "git_identity", "Имя в Git", "warn", "не заданы user.name или user.email",
                'Впишите имя и почту в приложении или выполните: git config --global user.name "Имя" и git config --global user.email "почта".',
                data={"name": identity[0], "email": identity[1]},
            )
        )
    return rows


def mark_git_installable(rows: list[Check], config: HarnessConfig, offline: bool, timeout_s: float, probe: Callable[[str, float], Probe]) -> None:
    """A missing git can be fetched when this is Windows x64 and the gateway really publishes the archive."""
    row = next((r for r in rows if r.id == "git"), None)
    if row is None or row.status != "fail" or "installable" not in row.data:
        return
    if not gitprovision.is_supported():
        return
    if offline:
        row.hint += " Скачать Git из приложения можно при наличии сети."
        return
    cloud = getattr(config, "cloud", None)
    service = cloud.url if cloud is not None and cloud.url else gitprovision.DEFAULT_SERVICE_URL
    answer = probe(gitprovision.asset_url(service), timeout_s)
    row.data["service_url"] = service
    if answer.status == 200:
        row.data["installable"] = True
        row.hint = "Нажмите «Скачать Git»: портативная копия ставится в вашу папку без прав администратора. Или установите Git с git-scm.com."
    else:
        row.hint += " Скачать Git из приложения не получится: сервис IsoCode не отдаёт его сейчас."


def check_project(root: Path) -> Check:
    if not root.is_dir():
        return Check("project", "Папка проекта", "fail", f"{root} не существует", "Укажите существующую папку репозитория.", False)
    found = gitprovision.find_git()
    git = found.path if found else None
    if not git:
        return Check("project", "Папка проекта", "info", str(root))
    inside = subprocess.run([git, "rev-parse", "--is-inside-work-tree"], cwd=root, capture_output=True, text=True, timeout=10)
    if inside.returncode != 0:
        return Check("project", "Папка проекта", "warn", "это не git-репозиторий", "Выполните в папке: git init и сделайте первый коммит.")
    head = subprocess.run([git, "rev-parse", "--verify", "HEAD"], cwd=root, capture_output=True, text=True, timeout=10)
    if head.returncode != 0:
        return Check("project", "Папка проекта", "warn", "в репозитории нет ни одного коммита", "Сделайте первый коммит: ветки задач создаются от него.")
    return Check("project", "Папка проекта", "ok", str(root))


def check_disk(root: Path) -> Check:
    target = root if root.exists() else Path.home()
    free = shutil.disk_usage(target).free
    gib = free / 1024**3
    if free < MIN_FREE_BLOCK:
        return Check("disk", "Место на диске", "fail", f"свободно {gib:.2f} ГБ", "Освободите хотя бы 1 ГБ.", True, data={"free": free})
    if free < MIN_FREE_WARN:
        return Check("disk", "Место на диске", "warn", f"свободно {gib:.2f} ГБ", "Мало места: рабочие копии задач занимают объём проекта.", data={"free": free})
    return Check("disk", "Место на диске", "ok", f"свободно {gib:.0f} ГБ", data={"free": free})


def check_writable(root: Path) -> Check:
    # a probe file in the root itself: no leftover .harness folder just from looking
    try:
        probe = root / f".harness-write-test-{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        return Check("writable", "Запись в проект", "fail", f"{root}: {exc.strerror or exc}", "Нет прав на запись в папку проекта. Выберите другую папку.", True)
    return Check("writable", "Запись в проект", "ok", str(root))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_assets(assets: Path) -> tuple[int, list[str]]:
    """Hash the built-in sandbox files. Returns (files checked, problems)."""
    problems: list[str] = []
    wasm = assets / "python.wasm"
    if _sha256(wasm) != PINNED_WASM_SHA256:
        problems.append("python.wasm: контрольная сумма не совпала с ожидаемой")
    manifest_path = assets / "manifest.json"
    checked = 1
    if not manifest_path.is_file():
        problems.append("manifest.json отсутствует")
        return checked, problems
    try:
        files = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
    except (ValueError, KeyError, OSError):
        return checked, [*problems, "manifest.json повреждён"]
    for rel, expected in files.items():
        target = assets / rel
        checked += 1
        if not target.is_file():
            problems.append(f"{rel}: файл отсутствует")
        elif _sha256(target) != expected:
            problems.append(f"{rel}: контрольная сумма не совпала")
        if len(problems) >= 8:
            problems.append("…")
            break
    return checked, problems


def check_integrity(has_container_runtime: bool) -> Check:
    assets = find_assets()
    if assets is None:
        return Check(
            "integrity", "Файлы встроенной песочницы", "info" if has_container_runtime else "warn",
            "не найдены", "" if has_container_runtime else "Переустановите приложение: файлы песочницы входят в установщик.",
        )
    checked, problems = verify_assets(assets)
    if problems:
        return Check(
            "integrity", "Файлы встроенной песочницы", "fail", "; ".join(problems[:3]),
            "Файлы повреждены или изменены. Переустановите приложение.", not has_container_runtime,
            data={"problems": problems, "checked": checked},
        )
    return Check("integrity", "Файлы встроенной песочницы", "ok", f"проверено файлов: {checked}, суммы совпали", data={"checked": checked})


def check_sandbox(config: HarnessConfig) -> Check:
    try:
        active = resolve_backend(config.sandbox.backend)
    except RuntimeError as exc:
        return Check("sandbox", "Изоляция команд", "fail", str(exc)[:200], "Установите Docker или Podman, либо переустановите приложение со встроенной песочницей.", True)
    names = {"wasi": "встроенная песочница (WebAssembly, Python)", "local": "без изоляции (выбрано вручную)"}
    status = "warn" if active == "local" else "ok"
    return Check("sandbox", "Изоляция команд", status, names.get(active, f"контейнеры: {active}"), "Режим local не изолирует команды от вашей системы." if active == "local" else "", data={"active": active})


def check_config(root: Path, config_path: Path) -> tuple[Check, HarnessConfig]:
    if not config_path.is_file():
        return Check("config", "Конфигурация", "info", "config.yaml ещё не создан", "Он появится на шаге «Проект»."), HarnessConfig()
    try:
        config = load_config(config_path)
    except Exception as exc:
        return Check("config", "Конфигурация", "fail", f"{config_path.name}: {str(exc)[:160]}", "Исправьте файл или удалите его, мастер создаст новый."), HarnessConfig()
    active = config.active_providers()
    if not active:
        return Check("config", "Конфигурация", "warn", "нет активного провайдера", "Добавьте провайдера на шаге «Модель»."), config
    from harness.chatgpt_auth import Store

    # a chatgpt provider has no key, it needs the sign-in instead
    missing = [
        p.name
        for p in active
        if (not Store().has_login() if p.protocol_type == "chatgpt" else p.protocol_type != "ollama" and not p.api_key)
    ]
    if missing:
        return Check("config", "Конфигурация", "warn", f"нет ключа у провайдера: {', '.join(missing)}", "Введите ключ на шаге «Модель»."), config
    return Check("config", "Конфигурация", "ok", f"активных провайдеров: {len(active)}"), config


# ---- network -------------------------------------------------------------------------------------------


def check_network(config: HarnessConfig, timeout_s: float, probe: Callable[[str, float], Probe]) -> list[Check]:
    targets: dict[str, str] = {f"net{i}": url for i, url in enumerate(NEUTRAL_PROBES)}
    for provider in config.active_providers():
        targets[f"provider:{provider.name}"] = provider.base_url
    cloud = getattr(config, "cloud", None)
    targets["cloud"] = cloud.url if cloud is not None and cloud.url else gitprovision.DEFAULT_SERVICE_URL
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        results = dict(zip(targets, pool.map(lambda url: probe(url, timeout_s), targets.values())))

    rows: list[Check] = []
    neutral = [results[key] for key in targets if key.startswith("net")]
    online = any(p.reachable for p in neutral)
    proxies = sorted(k for k in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy", "ALL_PROXY") if os.environ.get(k))
    if online:
        best = min((p for p in neutral if p.reachable), key=lambda p: p.ms)
        rows.append(Check("internet", "Интернет", "ok", f"есть связь ({best.ms} мс)" + (f", через прокси {proxies[0]}" if proxies else "")))
    else:
        reason = neutral[0].error or "нет ответа"
        rows.append(
            Check("internet", "Интернет", "warn", f"нет связи: {reason}",
                  "Проверьте подключение" + (f" и прокси ({proxies[0]})" if proxies else ", а в сети колледжа возможно нужен прокси (HTTPS_PROXY)") + ". Локальные модели работают и без сети.")
        )
    # the clock matters for tls and tokens: compare it with the Date header of any answer
    skews = []
    for p in results.values():
        if p.reachable and p.date:
            try:
                skews.append(abs(time.time() - parsedate_to_datetime(p.date).timestamp()))
            except (TypeError, ValueError):
                pass
    if skews:
        skew = min(skews)
        if skew > CLOCK_SKEW_WARN_S:
            rows.append(Check("clock", "Дата и время", "warn", f"часы расходятся с сетевыми на {int(skew // 60)} мин", "Включите автоматическую установку времени: иначе возможны ошибки TLS и ключей."))
        else:
            rows.append(Check("clock", "Дата и время", "ok", f"расхождение {int(skew)} с"))
    for key, probe_result in results.items():
        if key.startswith("provider:"):
            name = key.split(":", 1)[1]
            host = urlparse(probe_result.url).netloc
            if probe_result.reachable:
                rows.append(Check(key, f"Провайдер {name}", "ok", f"{host} отвечает ({probe_result.ms} мс)", data={"name": name}))
            else:
                rows.append(Check(key, f"Провайдер {name}", "warn", f"{host}: {probe_result.error or 'ошибка ' + str(probe_result.status)}", "Проверьте адрес API, сеть и прокси.", data={"name": name}))
    if "cloud" in results:
        p = results["cloud"]
        rows.append(
            Check(
                "cloud", "Сервис IsoCode", "ok" if p.reachable else "warn", "доступен" if p.reachable else (p.error or "недоступен"),
                "" if p.reachable else "Гостевой режим и вход недоступны, свои провайдеры работают.", data={"url": p.url},
            )
        )
    else:
        rows.append(Check("cloud", "Сервис IsoCode", "info", "адрес сервиса не задан", "Гостевой режим появится, когда сервис будет настроен (cloud.url)."))
    if proxies:
        rows.append(Check("proxy", "Прокси", "info", f"используется {proxies[0]}"))
    return rows


# ---- orchestration -------------------------------------------------------------------------------------


def run_preflight(
    root: str | Path,
    config_path: str | Path | None = None,
    *,
    offline: bool = False,
    timeout_s: float = 4.0,
    scope: str = "all",
    probe: Callable[[str, float], Probe] = http_probe,
) -> list[Check]:
    """scope `system` looks only at the machine (before a project exists), `project` adds the folder, config, providers."""
    root = Path(root).resolve()
    project = scope != "system"
    rows: list[Check] = [_timed(check_platform), *check_git(root)]
    if project:
        rows.append(_timed(lambda: check_project(root)))
    rows.append(_timed(lambda: check_disk(root if project else Path.home())))
    if project:
        rows.append(_timed(lambda: check_writable(root)))
        config_check, config = check_config(root, Path(config_path) if config_path else default_config_path(root))
        rows.append(config_check)
    else:
        config = HarnessConfig()
    has_runtime = bool(detect_runtime())
    rows.append(_timed(lambda: check_integrity(has_runtime)))
    rows.append(_timed(lambda: check_sandbox(config)))
    mark_git_installable(rows, config, offline, timeout_s, probe)
    if not offline:
        started = time.monotonic()
        rows += check_network(config, timeout_s, probe)
        rows[-1].ms = rows[-1].ms or int((time.monotonic() - started) * 1000)
    return rows


def summarize(rows: list[Check]) -> dict:
    blocking = [r for r in rows if r.status == "fail" and r.blocking]
    return {
        "ok": not blocking,
        "blocking": [r.id for r in blocking],
        "failures": sum(1 for r in rows if r.status == "fail"),
        "warnings": sum(1 for r in rows if r.status == "warn"),
        "checks": [asdict(r) for r in rows],
    }
