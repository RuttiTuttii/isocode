"""клиент аккаунтов шлюза isocode: регистрация, вход, выход, whoami и смена пароля.

по форме как guest.py. пароль уходит только в json-теле одного запроса на заданный url.
любая ошибка выходит из модуля как AccountError без url, тела запроса и исходного httpx-исключения,
поэтому пароль не попадает ни в лог, ни в конверт, ни в traceback.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from harness.config import read_secrets, secrets_path

SESSION_ENV = "ISOCODE_SESSION"
TOKEN_ENV = "ISOCODE_CLOUD_TOKEN"
PROVIDER_NAME = "isocode-cloud"
TIMEOUT_S = 10.0
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
# сессия и шлюзовой токен это url-safe base64, всё остальное сломает файл секретов
_TOKEN = re.compile(r"[A-Za-z0-9_-]{8,256}")


class AccountError(RuntimeError):
    # message это текст сервера или наш короткий, code уходит в поле reason
    # retry_after приходит только с locked и rate_limited
    def __init__(self, message: str, code: str = "", retry_after: int | None = None):
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after


def check_url(url: str, insecure: bool) -> None:
    # пустой адрес и http вне этой машины отсекаются до того, как что-то уйдёт в сеть
    if not url:
        raise AccountError("service address unknown, pass --url or set cloud.url", "no_service")
    try:
        parts = urlsplit(url)
    except ValueError:
        raise AccountError("service address is malformed", "bad_url") from None
    local = parts.scheme == "http" and parts.hostname in _LOCAL_HOSTS
    if insecure or parts.scheme == "https" or local:
        return
    raise AccountError(
        "plain http is allowed only for localhost, use https or --insecure", "insecure_url"
    )


def _request(
    method: str, url: str, path: str, body: dict | None = None, session: str = ""
) -> dict:
    # один json-вызов, отказ сервера уходит как AccountError с его кодом
    headers = {"Authorization": f"Bearer {session}"} if session else {}
    try:
        resp = httpx.request(
            method, url.rstrip("/") + path, json=body, headers=headers, timeout=TIMEOUT_S
        )
    except (httpx.HTTPError, httpx.InvalidURL):
        # транспортная ошибка может нести тело с паролем, поэтому её не сохраняем и не чейним
        resp = None
    if resp is None:
        raise AccountError("service IsoCode is unreachable", "unreachable")
    try:
        data = resp.json()
    except ValueError:
        data = None
    # ответы аккаунтов: {"ok": true, ...} или {"ok": false, "error", "code"}, остальное не наше
    if isinstance(data, dict) and resp.status_code < 400:
        return data
    if isinstance(data, dict) and isinstance(data.get("error"), str):
        if isinstance(data.get("code"), str):
            retry = data.get("retry_after")
            retry_after = retry if isinstance(retry, int) else None
            raise AccountError(data["error"], data["code"], retry_after)
    raise AccountError(f"service answered http {resp.status_code}", "bad_response")


def coerce_grant(data: dict) -> dict:
    # register и login отдают сессию и шлюзовой токен, оба пойдут в секреты, поэтому строки простые

    if not (isinstance(data.get("session"), str) and _TOKEN.fullmatch(data["session"])):
        raise AccountError("service answered without a session", "bad_shape")
    if not (isinstance(data.get("gateway_token"), str) and _TOKEN.fullmatch(data["gateway_token"])):
        raise AccountError("service answered without a gateway token", "bad_shape")
    return data


def register(url: str, login_name: str, password: str) -> dict:
    # создаёт аккаунт и сразу входит, ответ несёт сессию и шлюзовой токен
    body = {"login": login_name, "password": password}
    return coerce_grant(_request("POST", url, "/v1/auth/register", body))


def login(url: str, login_name: str, password: str) -> dict:
    # временный пароль тоже получает сессию, вызывающий сам сообщит про must_change_password
    body = {"login": login_name, "password": password}
    return coerce_grant(_request("POST", url, "/v1/auth/login", body))


def logout(url: str, session: str) -> None:
    # закрывает только эту сессию на сервере, остальные остаются
    _request("POST", url, "/v1/auth/logout", session=session)


def whoami(url: str, session: str) -> dict:
    # логин, роль, флаг временного пароля и квота этой сессии
    return _request("GET", url, "/v1/auth/me", session=session)


def change_password(url: str, session: str, old: str, new: str) -> None:
    # остальные сессии аккаунта умирают, эта остаётся действующей
    _request("POST", url, "/v1/auth/password", {"old": old, "new": new}, session=session)


def drop_secret(root: str | Path, name: str) -> None:
    # в config.py нет удаления, поэтому файл с правами 0600 переписывается без записи
    entries = read_secrets(root)
    if entries.pop(name, None) is None:
        return
    path = secrets_path(root)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("# written by harness, owner-only, never commit\n")
        for key, value in entries.items():
            handle.write(f"{key}={value}\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)
