"""аккаунты и роли шлюза по docs/ACCOUNTS.md: логин, вход, сессии, роли, сброс пароля, cli."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
import re
import sqlite3
import statistics
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import isocode_cloud as cloud  # noqa: E402

LOGIN = "ann_smith"
ADMIN = "sysop"  # логин админа в тестах, не из списка зарезервированных
PASSWORD = "correct-horse-42"  # проходит политику: 16 символов, не логин и не частый пароль
WRONG = "wrong-password-77"
NEW = "brand-new-pass-55"
BASE = {  # общие настройки тестовых шлюзов, базу и апстрим подставляет make_service
    "port": 0,
    "upstream_key": "SECRET",
    "models": ("model-a", "model-b"),
    "max_tokens_cap": 100,
    "open_signup": True,
    "signups_per_ip_day": 50,  # щедро: лимит регистраций проверяют только отдельные тесты
}
BAD_LOGINS = ["", "ab", "-ann", "ann smith", "ann@example.com", "a" * 33, "ann/x"]
RESERVED_LOGINS = ["admin", "Root", "  support ", "system", "isocode"]


class FakeUpstream:
    # записывает, что шлюз переслал, отвечает как openai-совместимый сервер
    def __init__(self) -> None:
        self.seen: list[dict] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_a: object) -> None:
                pass

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.seen.append({"body": body, "auth": self.headers.get("Authorization")})
                raw = json.dumps(
                    {"model": body["model"], "choices": [{"message": {"content": "ok"}}],
                     "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


class Service:
    # работающий шлюз: адрес, хранилище, файл sqlite и фейковый апстрим
    def __init__(self, url: str, store: cloud.Store, db: Path, upstream: FakeUpstream) -> None:
        self.url, self.store, self.db, self.upstream = url, store, db, upstream

    def post(self, path: str, body: object = None, token: str | None = None,
             raw: bytes | None = None) -> httpx.Response:
        # json-запрос с необязательным bearer; raw нужен, когда тело ломают намеренно
        if raw is not None:
            headers = {**bearer(token), "Content-Type": "application/json"}
            return httpx.post(f"{self.url}{path}", content=raw, headers=headers)
        return httpx.post(f"{self.url}{path}", json=body, headers=bearer(token))

    def get(self, path: str, token: str | None = None) -> httpx.Response:
        return httpx.get(f"{self.url}{path}", headers=bearer(token))

    def register(self, login: str, password: str) -> httpx.Response:
        return self.post("/v1/auth/register", {"login": login, "password": password})

    def login(self, login: str, password: str) -> httpx.Response:
        return self.post("/v1/auth/login", {"login": login, "password": password})

    def me(self, token: str | None) -> httpx.Response:
        return self.get("/v1/auth/me", token)

    def chat(self, token: str | None) -> httpx.Response:
        # один вызов модели через шлюз, фейковый апстрим тратит 15 токенов
        body = {"model": "default", "messages": [{"role": "user", "content": "hi"}]}
        return self.post("/v1/chat/completions", body, token)

    def guest(self, device: str) -> httpx.Response:
        return self.post("/v1/guest", {"device_id": device})


def bearer(token: str | None) -> dict[str, str]:
    # заголовок авторизации для сессии или шлюзового токена, пустой без токена
    return {"Authorization": f"Bearer {token}"} if token else {}


def err(resp: httpx.Response) -> dict:
    # объект ошибки: само тело или его поле error, если оно вложенное
    body = resp.json()
    inner = body.get("error") if isinstance(body, dict) else None
    return inner if isinstance(inner, dict) else body


def leaves(obj: object):
    # все скалярные значения json-документа на любой глубине
    if isinstance(obj, dict):
        for value in obj.values():
            yield from leaves(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from leaves(value)
    else:
        yield obj


def db_rows(db: Path, sql: str, *args: object) -> list[tuple]:
    # чтение напрямую из sqlite, мимо шлюза
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def db_exec(db: Path, sql: str) -> None:
    # запись напрямую в sqlite, нужна только чтобы состарить сессию
    conn = sqlite3.connect(db)
    try:
        conn.execute(sql)
        conn.commit()
    finally:
        conn.close()


def db_bytes(db: Path) -> bytes:
    # файл базы вместе с wal, если он есть
    wal = db.with_name(db.name + "-wal")
    return db.read_bytes() + (wal.read_bytes() if wal.exists() else b"")


def admin_session(svc: Service) -> tuple[str, str]:
    # админ создаётся прямо в базе, затем входит по http; возвращает (id, сессия)
    uid = svc.store.create_user(ADMIN, PASSWORD, role="admin")
    return uid, svc.login(ADMIN, PASSWORD).json()["session"]


def admin_reset(svc: Service, admin: str, uid: str) -> str:
    # админ сбрасывает пароль пользователя и получает временный пароль
    resp = svc.post(f"/v1/admin/users/{uid}/reset-password", {}, admin)
    assert resp.status_code == 200
    return resp.json()["temp_password"]


@pytest.fixture()
def upstream():
    # один фейковый апстрим на тест
    fake = FakeUpstream()
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


@pytest.fixture()
def make_service(tmp_path, upstream):
    # поднимает шлюз на эфемерном порту; все серверы гасятся после теста
    servers: list[ThreadingHTTPServer] = []

    def make(db_name: str = "c.db", **overrides: object) -> Service:
        # настройки собираются как в test_guest: общие BASE плюс база и апстрим
        db = tmp_path / db_name
        settings = cloud.Settings(
            **{**BASE, "db_path": str(db), "upstream_url": upstream.url, **overrides})
        store = cloud.Store(settings.db_path)
        handler = cloud.make_handler(cloud.Gateway(settings, store))
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return Service(f"http://127.0.0.1:{server.server_port}", store, db, upstream)

    yield make
    for server in servers:
        server.shutdown()
        server.server_close()


@pytest.fixture()
def svc(make_service):
    # шлюз с настройками по умолчанию
    return make_service()


# регистрация и логин


def test_register_returns_201_with_both_token_kinds(svc):
    # регистрация отдаёт 201, сессию isu_, шлюзовой токен isc_, роль user, логин и флаг смены пароля
    resp = svc.register(LOGIN, PASSWORD)
    body = resp.json()
    assert resp.status_code == 201 and body["ok"] is True
    assert body["session"].startswith("isu_") and body["gateway_token"].startswith("isc_")
    assert body["role"] == "user" and body["login"] == LOGIN
    assert body["must_change_password"] is False  # свежий аккаунт не просит смены пароля


def test_gateway_token_opens_chat_but_not_auth_and_session_opens_auth_not_chat(svc):
    # два вида токенов не взаимозаменяемы: шлюзовой открывает chat, сессия открывает auth
    body = svc.register(LOGIN, PASSWORD).json()
    assert svc.chat(body["gateway_token"]).status_code == 200
    sent = svc.upstream.seen[-1]
    assert sent["auth"] == "Bearer SECRET" and body["gateway_token"] not in json.dumps(sent)
    assert svc.chat(body["session"]).status_code == 401  # сессия не открывает chat
    assert svc.me(body["gateway_token"]).status_code == 401  # шлюзовой токен не открывает me
    assert svc.me(body["session"]).status_code == 200  # контроль: сессия рабочая


def test_role_field_in_register_is_ignored(svc):
    # роль admin нельзя выбрать через http, поле role в теле игнорируется
    body = {"login": LOGIN, "password": PASSWORD, "role": "admin"}
    resp = svc.post("/v1/auth/register", body)
    assert resp.status_code == 201 and resp.json()["role"] == "user"
    assert svc.get("/v1/admin/users", resp.json()["session"]).status_code == 403


def test_duplicate_login_is_409_login_taken(svc):
    # повторная регистрация занятого логина отклоняется кодом login_taken
    assert svc.register(LOGIN, PASSWORD).status_code == 201
    resp = svc.register(LOGIN, "another-pass-12")
    assert resp.status_code == 409 and err(resp)["code"] == "login_taken"


def test_login_case_spaces_and_nfkc_map_to_one_account(svc):
    # логин нормализуется: регистр, пробелы по краям и fullwidth-буквы дают один аккаунт
    created = svc.register("  Ann_Smith ", PASSWORD)
    assert created.status_code == 201 and created.json()["login"] == LOGIN
    dup_case = svc.register("ANN_smith", PASSWORD)
    assert dup_case.status_code == 409 and err(dup_case)["code"] == "login_taken"
    fullwidth = svc.register("ａｎｎ_smith", PASSWORD)  # NFKC даёт "ann_smith"
    assert fullwidth.status_code == 409
    resp = svc.login(" ann_SMITH ", PASSWORD)
    assert resp.status_code == 200 and resp.json()["login"] == LOGIN


@pytest.mark.parametrize("login", BAD_LOGINS, ids=[repr(v)[:30] for v in BAD_LOGINS])
def test_bad_login_variants_are_400_bad_login(svc, login):
    # формат логина [a-z0-9][a-z0-9_.-]{2,31} проверяется до создания аккаунта
    resp = svc.register(login, PASSWORD)
    assert resp.status_code == 400 and err(resp)["code"] == "bad_login"


def test_login_length_boundaries_3_and_32_are_accepted(svc):
    # граница включительная: три символа и тридцать два символа проходят формат
    assert svc.register("abc", PASSWORD).status_code == 201
    assert svc.register("a" + "b" * 31, PASSWORD).status_code == 201


@pytest.mark.parametrize("login", RESERVED_LOGINS, ids=[repr(v) for v in RESERVED_LOGINS])
def test_reserved_logins_cannot_be_registered_over_http(svc, login):
    # служебные логины не регистрируются через http, в том числе в другом регистре и с пробелами
    resp = svc.register(login, PASSWORD)
    assert resp.status_code in (400, 403, 409)
    assert db_rows(svc.db, "SELECT count(*) FROM users")[0][0] == 0


def test_store_may_create_reserved_admin_login_for_the_first_admin(svc):
    # create_user может завести admin, хотя по http этот логин не регистрируется
    svc.store.create_user("admin", PASSWORD, role="admin")
    resp = svc.login("admin", PASSWORD)
    assert resp.status_code == 200 and resp.json()["role"] == "admin"


def test_password_of_9_characters_is_weak(svc):
    # девять символов на один меньше минимума
    resp = svc.register(LOGIN, "abcdEFGH1")
    assert resp.status_code == 400 and err(resp)["code"] == "weak_password"


def test_password_of_129_characters_is_weak(svc):
    # сто двадцать девять символов на один больше максимума
    resp = svc.register(LOGIN, "Aa1" + "x" * 126)
    assert resp.status_code == 400 and err(resp)["code"] == "weak_password"


def test_password_equal_to_login_is_weak(svc):
    # пароль не может совпадать с логином, длина при этом проходит
    resp = svc.register("ann_smith_1", "ann_smith_1")
    assert resp.status_code == 400 and err(resp)["code"] == "weak_password"


def test_common_password_is_weak_even_at_full_length(svc):
    # 1234567890 проходит по длине, но входит в короткий список частых паролей в коде
    resp = svc.register(LOGIN, "1234567890")
    assert resp.status_code == 400 and err(resp)["code"] == "weak_password"


def test_password_length_limits_are_inclusive(svc):
    # граница включительная: ровно 10 и ровно 128 символов принимаются
    assert svc.register("minimum", "abcdEFGH12").status_code == 201
    assert svc.register("maximum", "Ab1" + "x" * 125).status_code == 201


def test_login_returns_same_shape_and_same_gateway_token(svc):
    # вход отдаёт ответ как регистрация: новая сессия, тот же шлюзовой токен, флаг смены пароля
    reg = svc.register(LOGIN, PASSWORD).json()
    resp = svc.login(LOGIN, PASSWORD)
    body = resp.json()
    assert resp.status_code == 200 and body["ok"] is True
    assert body["gateway_token"] == reg["gateway_token"]  # токен выводится от user_id, он стабилен
    assert body["session"].startswith("isu_") and body["session"] != reg["session"]
    assert body["role"] == "user" and body["login"] == LOGIN
    assert body["must_change_password"] is False  # равно users.must_change


# вход и блокировки


def test_wrong_password_and_unknown_login_answer_byte_for_byte_the_same(svc):
    # тело ответа не выдаёт, есть ли аккаунт с таким логином
    svc.store.create_user(LOGIN, PASSWORD)
    wrong_password = svc.login(LOGIN, WRONG)
    unknown_login = svc.login("nobody_here", PASSWORD)
    assert wrong_password.status_code == unknown_login.status_code == 401
    assert wrong_password.content == unknown_login.content
    assert err(unknown_login)["code"] == "invalid_credentials"


def test_unknown_login_costs_about_as_much_as_a_wrong_password(svc):
    # на неизвестный логин тоже считается хэш, поэтому время не выдаёт аккаунт
    svc.store.create_user(LOGIN, PASSWORD)

    def seconds(login: str) -> float:
        # wall time одной неудачной попытки входа
        start = time.perf_counter()
        svc.login(login, WRONG)
        return time.perf_counter() - start

    known = statistics.median(seconds(LOGIN) for _ in range(2))
    unknown = statistics.median(seconds("nobody_here") for _ in range(2))
    assert unknown > 0.3 * known  # пропущенный хэш даёт отношение около нуля


def test_five_failures_lock_the_pair_and_block_the_right_password(svc):
    # после пяти неудач пара закрыта: шестая попытка locked с retry_after, верный пароль тоже
    svc.store.create_user(LOGIN, PASSWORD)
    for _ in range(5):
        assert svc.login(LOGIN, WRONG).status_code == 401
    locked = svc.login(LOGIN, WRONG)
    assert locked.status_code == 429 and err(locked)["code"] == "locked"
    assert 0 < err(locked)["retry_after"] <= 900  # секунды, не больше окна в 15 минут
    refused = svc.login(LOGIN, PASSWORD)
    assert refused.status_code == 429 and err(refused)["code"] == "locked"
    svc.store.create_user("bob_smith", PASSWORD)
    assert svc.login("bob_smith", PASSWORD).status_code == 200  # лок по паре, не по ip


def test_per_ip_cap_refuses_after_30_failures_with_any_logins(svc):
    # 30 неудач с одного ip на разных логинах закрывают ip, даже для нового логина
    for i in range(30):
        # по четыре неудачи на логин, чтобы каждая пара оставалась под своим локом
        resp = svc.login(f"victim{i // 4}", WRONG)
        assert resp.status_code == 401, f"attempt {i} must still be a plain failure"
    blocked = svc.login("fresh_one", WRONG)
    assert blocked.status_code == 429 and err(blocked)["code"] == "rate_limited"


def test_successful_login_clears_the_pair_counter(svc):
    # четыре неудачи, успех, снова четыре неудачи: восемь суммарно, но пара не закрыта
    svc.store.create_user(LOGIN, PASSWORD)
    for _ in range(4):
        assert svc.login(LOGIN, WRONG).status_code == 401
    assert svc.login(LOGIN, PASSWORD).status_code == 200  # успех очищает счётчик
    for _ in range(4):
        assert svc.login(LOGIN, WRONG).status_code == 401  # счётчик начат с нуля
    assert svc.login(LOGIN, PASSWORD).status_code == 200


# сессии и пароль


def test_logout_ends_only_the_current_session(svc):
    # два входа дают две сессии; выход из одной не трогает вторую
    svc.register(LOGIN, PASSWORD)
    first = svc.login(LOGIN, PASSWORD).json()["session"]
    second = svc.login(LOGIN, PASSWORD).json()["session"]
    out = svc.post("/v1/auth/logout", token=first)
    assert out.status_code == 200 and out.json() == {"ok": True}
    assert svc.me(first).status_code == 401
    assert svc.me(second).status_code == 200


def test_me_returns_role_login_flag_and_default_user_quota(svc):
    # me отдаёт роль, логин, флаг смены пароля и квоту user из таблицы ролей; без сессии 401
    body = svc.register(LOGIN, PASSWORD).json()
    resp = svc.me(body["session"])
    data = resp.json()
    assert resp.status_code == 200 and data["ok"] is True
    assert data["login"] == LOGIN and data["role"] == "user"
    assert data["must_change_password"] is False
    assert 2_000_000 in leaves(data["quota"]) and 500_000 in leaves(data["quota"])  # дефолты
    assert svc.me(None).status_code == 401


def test_password_change_drops_other_sessions_and_the_old_password(svc):
    # неверный старый пароль ничего не меняет; верная смена гасит чужие сессии и старый пароль
    session = svc.register(LOGIN, PASSWORD).json()["session"]
    other = svc.login(LOGIN, PASSWORD).json()["session"]
    wrong_old = svc.post("/v1/auth/password", {"old": "not-my-password", "new": NEW}, session)
    assert wrong_old.status_code != 200
    weak_new = svc.post("/v1/auth/password", {"old": PASSWORD, "new": "short"}, session)
    assert weak_new.status_code == 400  # политика распространяется на новый пароль
    changed = svc.post("/v1/auth/password", {"old": PASSWORD, "new": NEW}, session)
    assert changed.status_code == 200
    assert svc.me(other).status_code == 401  # чужая сессия погашена
    assert svc.me(session).status_code == 200  # сессия, которая меняла пароль, живёт
    assert svc.login(LOGIN, PASSWORD).status_code == 401  # старый пароль больше не работает
    assert svc.login(LOGIN, NEW).status_code == 200


def test_expired_session_is_refused_and_its_row_is_deleted(svc):
    # сессия с истёкшим expires_at не работает, а её строка удаляется при проверке
    body = svc.register(LOGIN, PASSWORD).json()
    db_exec(svc.db, "UPDATE sessions SET expires_at = 1")  # единица в прошлом в любых единицах
    assert svc.me(body["session"]).status_code == 401
    assert db_rows(svc.db, "SELECT count(*) FROM sessions")[0][0] == 0


# сброс пароля админом и флаг must_change


def test_reset_password_is_admin_only(svc):
    # сброс доступен только админу: без сессии 401, для обычного user 403
    uid = svc.store.create_user(LOGIN, PASSWORD)
    user = svc.login(LOGIN, PASSWORD).json()["session"]
    _, admin = admin_session(svc)
    path = f"/v1/admin/users/{uid}/reset-password"
    assert svc.post(path, {}).status_code == 401
    denied = svc.post(path, {}, user)
    assert denied.status_code == 403 and err(denied)["code"] == "forbidden"
    assert svc.post(path, {}, admin).status_code == 200


def test_reset_returns_temp_password_once_and_kills_sessions(svc):
    # сброс ставит временный пароль из 16 символов, гасит сессии, старый пароль не работает;
    # шлюзовой токен остаётся тем же и продолжает работать; в базе лежит только хэш
    uid = svc.store.create_user(LOGIN, PASSWORD)
    gateway = svc.login(LOGIN, PASSWORD).json()["gateway_token"]
    first = svc.login(LOGIN, PASSWORD).json()["session"]
    second = svc.login(LOGIN, PASSWORD).json()["session"]
    _, admin = admin_session(svc)
    temp = admin_reset(svc, admin, uid)
    assert len(temp) == 16
    assert svc.me(first).status_code == 401 and svc.me(second).status_code == 401
    assert svc.me(admin).status_code == 200  # сессия админа не затронута
    assert svc.login(LOGIN, PASSWORD).status_code == 401  # старый пароль больше не работает
    fresh = svc.login(LOGIN, temp)
    assert fresh.status_code == 200 and fresh.json()["must_change_password"] is True
    assert fresh.json()["gateway_token"] == gateway  # шлюзовой токен тот же
    assert svc.chat(gateway).status_code == 200  # и продолжает работать
    assert temp.encode() not in db_bytes(svc.db)  # в базе только хэш временного пароля
    listing = svc.get("/v1/admin/users", admin)
    assert temp not in listing.text  # временный пароль показывается только в ответе сброса
    users = listing.json()["users"] if isinstance(listing.json(), dict) else listing.json()
    assert bool(next(u for u in users if u["login"] == LOGIN)["must_change"]) is True


def test_must_change_session_reaches_only_me_password_and_logout(svc):
    # сессия с must_change=1 открывает me, password и logout, остальное даёт 403 must_change
    admin_id, admin = admin_session(svc)
    second_id = svc.store.create_user("second_admin", PASSWORD, role="admin")
    temp = admin_reset(svc, admin, second_id)
    session = svc.login("second_admin", temp).json()["session"]
    assert svc.me(session).json()["must_change_password"] is True
    blocked = svc.get("/v1/admin/users", session)
    assert blocked.status_code == 403 and err(blocked)["code"] == "must_change_password"
    disable = svc.post(f"/v1/admin/users/{admin_id}/disable", {"disabled": True}, session)
    assert disable.status_code == 403 and err(disable)["code"] == "must_change_password"
    extra = svc.login("second_admin", temp).json()["session"]
    assert svc.post("/v1/auth/logout", token=extra).status_code == 200  # выход разрешён
    assert svc.me(extra).status_code == 401
    assert svc.post("/v1/auth/password", {"old": temp, "new": NEW}, session).status_code == 200
    assert svc.me(session).json()["must_change_password"] is False  # смена сняла флаг
    assert svc.login("second_admin", NEW).json()["must_change_password"] is False
    assert svc.get("/v1/admin/users", session).status_code == 200  # доступ открыт


# хранение


def test_session_is_stored_as_sha256_and_raw_secrets_stay_out_of_the_file(svc):
    # в базе лежит sha256 токена сессии; ни токен, ни шлюзовой токен, ни пароль не попадают в файл
    body = svc.register(LOGIN, PASSWORD).json()
    stored = [row[0] for row in db_rows(svc.db, "SELECT id FROM sessions")]
    assert stored == [hashlib.sha256(body["session"].encode()).hexdigest()]
    raw = db_bytes(svc.db)
    for secret in (body["session"], body["gateway_token"], PASSWORD):
        assert secret.encode() not in raw


def test_password_hash_is_scrypt_with_spec_parameters_and_fresh_salt(svc):
    # строку можно пересчитать по паролю; одинаковые пароли дают разные хэши
    svc.store.create_user("one_user", PASSWORD)
    svc.store.create_user("two_user", PASSWORD)
    hashes = dict(db_rows(svc.db, "SELECT login, pw_hash FROM users"))
    one, two = hashes["one_user"], hashes["two_user"]
    assert one.startswith("scrypt$") and one != two
    _, n, r, p, salt_b64, key_b64 = one.split("$")
    assert (n, r, p) == ("32768", "8", "3")  # n=2^15, r=8, p=3 из спеки
    salt, key = base64.b64decode(salt_b64), base64.b64decode(key_b64)
    assert len(salt) == 16 and len(key) == 32
    # maxmem нужен: при n=2^15, r=8 по умолчанию OpenSSL отказывает в 32 МБ
    recomputed = hashlib.scrypt(PASSWORD.encode(), salt=salt, n=32768, r=8, p=3, dklen=32,
                                maxmem=128 * 1024 * 1024)
    assert recomputed == key


# квоты и лимиты


def test_user_tokens_are_not_charged_to_guest_ip_pool(make_service):
    # chat пользователя не тратит пул гостевого ip, поэтому гость с того же адреса проходит
    svc = make_service(guest_ip_daily=20)
    token = svc.register(LOGIN, PASSWORD).json()["gateway_token"]
    assert svc.chat(token).status_code == 200  # 15 из 20
    assert svc.chat(token).status_code == 200  # 30 больше 20: если бы считалось, тут был бы отказ
    guest = svc.guest("device-aaaaaaaaaaaa").json()["token"]
    assert svc.chat(guest).status_code == 200  # пул ip для гостя не потрачен


def test_user_quota_is_spent_then_chat_is_refused(make_service):
    # user_quota=30 при стоимости 15 за вызов: два ответа, третий отказ
    svc = make_service(user_quota=30)
    token = svc.register(LOGIN, PASSWORD).json()["gateway_token"]
    assert svc.chat(token).status_code == 200
    assert svc.chat(token).status_code == 200
    assert svc.chat(token).status_code == 429


def test_user_daily_limit_applies_to_users(make_service):
    # user_daily=15: один вызов проходит, второй за сутки упирается в лимит
    svc = make_service(user_daily=15)
    token = svc.register(LOGIN, PASSWORD).json()["gateway_token"]
    assert svc.chat(token).status_code == 200
    assert svc.chat(token).status_code == 429


def test_third_registration_from_one_address_is_rate_limited(make_service):
    # при signups_per_ip_day=2 третья регистрация с одного ip отклоняется
    svc = make_service(signups_per_ip_day=2)
    assert svc.register("one_user", PASSWORD).status_code == 201
    assert svc.register("two_user", PASSWORD).status_code == 201
    blocked = svc.register("three_user", PASSWORD)
    assert blocked.status_code == 429 and err(blocked)["code"] == "rate_limited"


def test_guest_signup_spends_the_same_registration_budget(make_service):
    # гостевое устройство тратит один из двух дневных лимитов, регистрация тратит тот же счётчик
    svc = make_service(signups_per_ip_day=2)
    assert svc.guest("device-aaaaaaaaaaaa").status_code == 200
    assert svc.register(LOGIN, PASSWORD).status_code == 201
    assert svc.register("two_user", PASSWORD).status_code == 429


# тело запроса


def test_auth_body_over_4096_bytes_is_413_and_exactly_4096_is_parsed(svc):
    # граница включительная: 4096 байт доходят до разбора, 4097 отсекаются до него
    head, tail = b'{"login":"ann_smith","password":"', b'"}'
    fits = head + b"x" * (4096 - len(head) - len(tail)) + tail
    over = head + b"x" * (4097 - len(head) - len(tail)) + tail
    assert len(fits) == 4096 and len(over) == 4097
    parsed = svc.post("/v1/auth/register", raw=fits)  # пароль слишком длинный, но тело разобрано
    assert parsed.status_code == 400 and err(parsed)["code"] == "weak_password"
    for path in ("/v1/auth/register", "/v1/auth/login"):
        resp = svc.post(path, raw=over)
        assert resp.status_code == 413 and err(resp)["code"] == "too_large"


@pytest.mark.parametrize("path", ["/v1/auth/register", "/v1/auth/login"])
def test_malformed_json_is_400_bad_request(svc, path):
    # битый json даёт bad_request, а не 500
    resp = svc.post(path, raw=b"{not json")
    assert resp.status_code == 400 and err(resp)["code"] == "bad_request"


# админка


def test_admin_endpoints_need_a_session_and_the_admin_role(svc):
    # без сессии 401, обычный user получает 403, админ получает список
    user = svc.register(LOGIN, PASSWORD).json()["session"]
    admin_id, admin = admin_session(svc)
    assert svc.get("/v1/admin/users").status_code == 401
    denied = svc.get("/v1/admin/users", user)
    assert denied.status_code == 403 and err(denied)["code"] == "forbidden"
    disable = svc.post(f"/v1/admin/users/{admin_id}/disable", {"disabled": True}, user)
    assert disable.status_code == 403
    assert svc.post(f"/v1/admin/users/{admin_id}/role", {"role": "user"}).status_code == 401
    assert svc.get("/v1/admin/users", admin).status_code == 200


def test_admin_list_has_the_six_fields_and_no_hash(svc):
    # список содержит ровно документированные поля и ни одного хэша
    svc.store.create_user(LOGIN, PASSWORD)
    _, admin = admin_session(svc)
    resp = svc.get("/v1/admin/users", admin)
    body = resp.json()
    users = body["users"] if isinstance(body, dict) else body
    assert resp.status_code == 200 and {u["login"] for u in users} == {LOGIN, ADMIN}
    for user in users:
        assert set(user) == {"id", "login", "role", "disabled", "must_change", "created_at"}
    assert not any("scrypt" in str(value) for value in leaves(body))
    assert "pw_hash" not in resp.text


def test_role_is_read_per_request_and_demotion_kills_sessions(svc):
    # повышение видно старой сессии сразу, потому что роль берётся из базы; понижение гасит сессии
    uid = svc.store.create_user(LOGIN, PASSWORD)
    user = svc.login(LOGIN, PASSWORD).json()["session"]
    _, admin = admin_session(svc)
    unknown = svc.post(f"/v1/admin/users/{uid}/role", {"role": "owner"}, admin)
    assert unknown.status_code == 400  # роль вне user и admin
    promoted = svc.post(f"/v1/admin/users/{uid}/role", {"role": "admin"}, admin)
    assert promoted.status_code == 200
    assert svc.me(user).json()["role"] == "admin"
    assert svc.get("/v1/admin/users", user).status_code == 200
    demoted = svc.post(f"/v1/admin/users/{uid}/role", {"role": "user"}, admin)
    assert demoted.status_code == 200
    assert svc.me(user).status_code == 401  # понижение погасило сессию


def test_last_admin_cannot_be_demoted(svc):
    # при двух админах один может уйти в user, а последний остаётся админом
    admin_id, admin = admin_session(svc)
    second_id = svc.store.create_user("second_admin", PASSWORD, role="admin")
    stepped_down = svc.post(f"/v1/admin/users/{second_id}/role", {"role": "user"}, admin)
    assert stepped_down.status_code == 200
    last = svc.post(f"/v1/admin/users/{admin_id}/role", {"role": "user"}, admin)
    assert last.status_code in (400, 403, 409)  # код в спеке не назван, важен отказ
    assert svc.me(admin).json()["role"] == "admin"


def test_admin_cannot_disable_themselves(svc):
    # самоблокировка отклоняется, и админ продолжает работать
    admin_id, admin = admin_session(svc)
    resp = svc.post(f"/v1/admin/users/{admin_id}/disable", {"disabled": True}, admin)
    assert resp.status_code in (400, 403, 409)
    assert svc.me(admin).status_code == 200


def test_disable_kills_sessions_and_gateway_token_and_unblock_restores_login(svc):
    # блокировка гасит сессии и шлюзовой токен, вход закрыт; снятие блокировки возвращает вход
    uid = svc.store.create_user(LOGIN, PASSWORD)
    body = svc.login(LOGIN, PASSWORD).json()
    assert svc.chat(body["gateway_token"]).status_code == 200  # до блокировки работает
    _, admin = admin_session(svc)
    blocked = svc.post(f"/v1/admin/users/{uid}/disable", {"disabled": True}, admin)
    assert blocked.status_code == 200
    assert svc.me(body["session"]).status_code == 401  # сессия погашена
    assert svc.chat(body["gateway_token"]).status_code in (401, 403)  # ошибка авторизации
    assert svc.login(LOGIN, PASSWORD).status_code in (401, 403)  # заблокированный не входит
    unblocked = svc.post(f"/v1/admin/users/{uid}/disable", {"disabled": False}, admin)
    assert unblocked.status_code == 200
    assert svc.login(LOGIN, PASSWORD).status_code == 200


# журнал и create-admin


def test_logs_hold_neither_the_login_nor_any_password(svc, caplog, capsys):
    # журнал пишет событие с id пользователя; логин, пароли и временный пароль в нём не появляются
    caplog.set_level(logging.DEBUG)
    login, password = "secret_person", "Very-Secret-Pass-321"
    capsys.readouterr()  # выбрасываем то, что записано до теста
    svc.register(login, password)
    svc.login(login, password)
    svc.login(login, "wrong-but-still-secret-99")
    uid = db_rows(svc.db, "SELECT id FROM users WHERE login = ?", login)[0][0]
    _, admin = admin_session(svc)
    temp = admin_reset(svc, admin, uid)
    captured = capsys.readouterr()
    text = captured.out + captured.err + caplog.text
    for secret in (login, password, "wrong-but-still-secret", temp):
        assert secret not in text
    assert uid in text  # событие записано с id пользователя


def test_create_admin_takes_password_from_stdin_and_prints_only_the_id(
        make_service, tmp_path, monkeypatch, capsys):
    # пароль читается из stdin, stdout содержит только id, а созданный админ входит по http
    # путь к базе через окружение, как у Settings.db_path
    monkeypatch.setenv("ISOCODE_DB", str(tmp_path / "cli.db"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(PASSWORD + "\n"))
    assert cloud.main(["create-admin", "--login", ADMIN]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and re.fullmatch(r"[0-9a-f]{32}", lines[0])  # uuid4 hex и ничего больше
    svc = make_service(db_name="cli.db")
    assert db_rows(svc.db, "SELECT id FROM users WHERE login = ?", ADMIN)[0][0] == lines[0]
    resp = svc.login(ADMIN, PASSWORD)
    assert resp.status_code == 200 and resp.json()["role"] == "admin"


def test_create_admin_refuses_password_on_the_command_line(tmp_path, monkeypatch):
    # пароль не принимается аргументом командной строки, парсер завершает работу
    monkeypatch.setenv("ISOCODE_DB", str(tmp_path / "argv.db"))
    with pytest.raises(SystemExit):
        cloud.main(["create-admin", "--login", ADMIN, "--password", PASSWORD])
