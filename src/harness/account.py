"""клиент аккаунтов шлюза isocode: регистрация, вход, выход, whoami и смена пароля.

по форме как guest.py. пароль уходит только в json-теле одного запроса на заданный url.
любая ошибка выходит из модуля как AccountError без url, тела запроса и исходного httpx-исключения,
поэтому пароль не попадает ни в лог, ни в конверт, ни в traceback.
"""

from __future__ import annotations

import json
import os
import re
import sys
from importlib import metadata
from pathlib import Path
from urllib.parse import urlencode, urlsplit

import httpx

from harness.config import read_secrets, secrets_path

SESSION_ENV = "ISOCODE_SESSION"
TOKEN_ENV = "ISOCODE_CLOUD_TOKEN"
PROVIDER_NAME = "isocode-cloud"
TIMEOUT_S = 10.0
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
# сессия и шлюзовой токен это url-safe base64, всё остальное сломает файл секретов
_TOKEN = re.compile(r"[A-Za-z0-9_-]{8,256}")
# перечни и границы те же, что на шлюзе (docs/ACCOUNTS.md), проверка здесь только экономит запрос
TICKET_KINDS = ("bug", "question", "password_reset")
TICKET_STATUSES = ("open", "in_progress", "closed")
ROLES = ("user", "admin")
TICKET_ID_MAX = 10**18 - 1
META_MAX = 1000
# id пользователя уходит в путь url, поэтому только безопасные символы
_SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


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
) -> dict | list:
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
    # список нужен только админу: /v1/admin/users отдаёт голый json-массив
    if isinstance(data, (dict, list)) and resp.status_code < 400:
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


def coerce_int(raw: str, low: int, high: int, what: str) -> int:
    # целое из строки в заданных границах, иначе bad_request до сети
    text = str(raw)
    if not re.fullmatch(r"-?[0-9]{1,18}", text) or not low <= int(text) <= high:
        raise AccountError(f"{what} must be a whole number from {low} to {high}", "bad_request")
    return int(text)


def coerce_choice(raw: str, allowed: tuple[str, ...], what: str) -> str:
    # значение из перечня; в тексте ошибки сам перечень, введённое значение не эхо
    if raw not in allowed:
        raise AccountError(f"{what} must be one of: {', '.join(allowed)}", "bad_request")
    return raw


def coerce_user_id(raw: str) -> str:
    # id пользователя на шлюзе это uuid4 hex, здесь достаточно безопасных символов для пути url
    if not _SAFE_ID.fullmatch(raw):
        raise AccountError("user id is 1 to 64 chars of letters, digits, _ or -", "bad_request")
    return raw


def _app_version() -> str:
    # версия из метаданных установленного пакета, в замороженной сборке её может не быть
    try:
        return metadata.version("agent-git-harness")
    except metadata.PackageNotFoundError:
        return ""


def make_meta(raw: str | None) -> dict:
    # без --meta-json шлём версию и платформу; переданный объект уходит как есть, без добавок
    if raw is None:
        meta: dict = {"platform": sys.platform}
        version = _app_version()
        if version:
            meta["version"] = version
    else:
        # глубокую вложенность json отсекаем ошибкой, а не падением интерпретатора
        try:
            meta = json.loads(raw)
        except (ValueError, RecursionError):
            raise AccountError("meta-json is not valid json", "bad_request") from None
    if not isinstance(meta, dict):
        raise AccountError("meta-json must be a json object", "bad_request")
    # предел считается по тому, что уйдёт на шлюз: json без ascii-экранирования, в байтах
    try:
        size = len(json.dumps(meta, ensure_ascii=False, allow_nan=False).encode())
    except (ValueError, RecursionError):
        raise AccountError("meta-json must be a json object", "bad_request") from None
    if size > META_MAX:
        raise AccountError(f"meta must be a json object of at most {META_MAX} bytes", "bad_request")
    return meta


def make_ticket(
    *, kind: str, title: str, text: str, meta_raw: str | None,
    contact: str | None, login: str | None, signed_in: bool,
) -> dict:
    # тело POST /v1/tickets; без сессии уходит только сброс пароля с логином и контактом
    kind = coerce_choice(kind, TICKET_KINDS, "kind")
    if not signed_in and kind != "password_reset":
        raise AccountError("sign in to send a bug report or a question", "no_session")
    if kind == "password_reset" and not (contact or "").strip():
        raise AccountError("a password reset needs a contact", "bad_request")
    if not signed_in and not (login or "").strip():
        raise AccountError("a password reset without a session needs a login", "bad_request")
    # длины как на шлюзе: заголовок и контакт меряются без пробелов по краям, текст как введён
    if not 0 < len(title.strip()) <= 120:
        raise AccountError("title is 1 to 120 chars", "bad_request")
    if not text.strip() or len(text) > 4000:
        raise AccountError("body is 1 to 4000 chars", "bad_request")
    if contact is not None and len(contact.strip()) > 200:
        raise AccountError("contact is up to 200 chars", "bad_request")
    fields: dict = {"kind": kind, "title": title, "body": text, "meta": make_meta(meta_raw)}
    # contact и login уходят как введены, длину и формат проверит шлюз
    if contact is not None:
        fields["contact"] = contact
    if login:
        fields["login"] = login
    return fields


def coerce_comment(raw: str) -> str:
    # комментарий непустой после пробелов и до 2000 символов, меряется как введён, как на шлюзе
    if not raw.strip() or len(raw) > 2000:
        raise AccountError("comment body is 1 to 2000 chars", "bad_request")
    return raw


def make_ticket_filter(
    status: str | None, kind: str | None, limit: str | None, offset: str | None
) -> dict:
    # фильтры и страница списка админа, пустые параметры в query-строку не попадают
    query: dict[str, str] = {}
    if status is not None:
        query["status"] = coerce_choice(status, TICKET_STATUSES, "status")
    if kind is not None:
        query["kind"] = coerce_choice(kind, TICKET_KINDS, "kind")
    if limit is not None:
        query["limit"] = str(coerce_int(limit, 1, 200, "limit"))
    if offset is not None:
        query["offset"] = str(coerce_int(offset, 0, 10**9, "offset"))
    return query


def submit_ticket(url: str, session: str, fields: dict) -> dict:
    # без сессии заголовка Authorization нет, и шлюз примет только запрос на сброс пароля
    return _request("POST", url, "/v1/tickets", fields, session=session)


def ticket_list(url: str, session: str) -> dict:
    # свои тикеты, новые первыми
    return _request("GET", url, "/v1/tickets", session=session)


def ticket_show(url: str, session: str, ticket_id: int) -> dict:
    # тикет с комментариями; чужой id шлюз отдаёт как несуществующий
    return _request("GET", url, f"/v1/tickets/{ticket_id}", session=session)


def ticket_comment(url: str, session: str, ticket_id: int, text: str) -> dict:
    # комментарий владельца, в закрытый тикет шлюз не пустит
    return _request("POST", url, f"/v1/tickets/{ticket_id}/comments", {"body": text}, session=session)


def admin_users(url: str, session: str) -> dict | list:
    # голый список пользователей без хэшей
    return _request("GET", url, "/v1/admin/users", session=session)


def admin_set_role(url: str, session: str, user_id: str, role: str) -> None:
    # понижение последнего админа шлюз отклонит с forbidden
    _request("POST", url, f"/v1/admin/users/{user_id}/role", {"role": role}, session=session)


def admin_set_disabled(url: str, session: str, user_id: str, disabled: bool) -> None:
    # блокировка убивает сессии и шлюзовой токен пользователя на стороне шлюза
    _request("POST", url, f"/v1/admin/users/{user_id}/disable", {"disabled": disabled}, session=session)


def admin_reset_password(url: str, session: str, user_id: str) -> str:
    # временный пароль виден один раз: отдаётся вызывающему и никуда не пишется
    data = _request("POST", url, f"/v1/admin/users/{user_id}/reset-password", session=session)
    temp = data.get("temp_password") if isinstance(data, dict) else None
    if not isinstance(temp, str) or not _TOKEN.fullmatch(temp):
        raise AccountError("service answered without a temp password", "bad_shape")
    return temp


def admin_tickets(url: str, session: str, query: dict) -> dict:
    # фильтры и страница идут query-строкой, значения уже проверены make_ticket_filter
    path = "/v1/admin/tickets" + (f"?{urlencode(query)}" if query else "")
    return _request("GET", url, path, session=session)


def admin_ticket(url: str, session: str, ticket_id: int) -> dict:
    # любой тикет с комментариями и closed_by
    return _request("GET", url, f"/v1/admin/tickets/{ticket_id}", session=session)


def admin_ticket_comment(url: str, session: str, ticket_id: int, text: str) -> dict:
    # ответ админа виден владельцу как support, id админа ему не отдаётся
    return _request("POST", url, f"/v1/admin/tickets/{ticket_id}/comments", {"body": text}, session=session)


def admin_ticket_status(url: str, session: str, ticket_id: int, status: str) -> None:
    # при closed шлюз запишет, какой админ закрыл тикет
    _request("POST", url, f"/v1/admin/tickets/{ticket_id}/status", {"status": status}, session=session)
