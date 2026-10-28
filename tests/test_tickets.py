"""тикеты и баг-репорты шлюза по docs/ACCOUNTS.md, срез 2b: тесты описывают контракт, а не код."""

from __future__ import annotations

import json
import logging
import secrets
import sys
import threading
from dataclasses import dataclass
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import isocode_cloud as cloud  # noqa: E402
# общий харнес из test_accounts: сервис, фейковый апстрим, фикстуры и помощники
from test_accounts import (  # noqa: E402
    BAD_LOGINS,
    BASE,
    LOGIN,
    NEW,
    PASSWORD,
    FakeUpstream,
    Service,
    admin_reset,
    admin_session,
    db_exec,
    db_rows,
    err,
)
from test_accounts import make_service, svc, upstream  # noqa: E402, F401

BOB, CAROL, CAP, MUST, GONE = "bob_smith", "carol_jones", "cap_owner", "must_user", "gone_user"
FLOW, MARK = "flow_user", "mark_login_4417"  # MARK нужен для проверки журнала
USER_KEYS = {"id", "kind", "status", "login", "user_id", "title", "body", "contact", "meta",
             "created_at", "updated_at"}
ADMIN_KEYS = USER_KEYS | {"closed_by"}
COMMENT_KEYS = {"id", "author", "is_admin", "body", "created_at"}
STATUSES = ("open", "in_progress", "closed")


@dataclass
class Member:
    # участник общего шлюза: id в базе, сессия isu_ и шлюзовой токен isc_
    uid: str
    session: str
    gateway: str = ""


@dataclass
class Gate:
    # общий шлюз модуля: админ и пять пользователей с готовыми сессиями
    svc: Service
    admin: Member
    ann: Member
    bob: Member
    carol: Member
    cap: Member
    must: Member
    gone: Member


@pytest.fixture(scope="module")
def gate(tmp_path_factory):
    # один шлюз на модуль: каждый логин хэшируется один раз, сессии переиспользуются тестами
    root = tmp_path_factory.mktemp("tickets")
    db = root / "shared.db"
    fake = FakeUpstream()
    # регистраций здесь много, поэтому лимит по ip поднят; сам лимит проверяют другие тесты
    settings = cloud.Settings(**{**BASE, "db_path": str(db), "upstream_url": fake.url,
                                 "signups_per_ip_day": 500})
    store = cloud.Store(settings.db_path)
    handler = cloud.make_handler(cloud.Gateway(settings, store))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    shared = Service(f"http://127.0.0.1:{server.server_port}", store, db, fake)
    admin_uid, admin = admin_session(shared)

    def member(login: str) -> Member:
        # регистрация отдаёт сессию и шлюзовой токен сразу, uid берём из базы
        body = shared.register(login, PASSWORD).json()
        uid = db_rows(db, "SELECT id FROM users WHERE login = ?", login)[0][0]
        return Member(uid, body["session"], body["gateway_token"])

    yield Gate(shared, Member(admin_uid, admin), member(LOGIN), member(BOB), member(CAROL),
               member(CAP), member(MUST), member(GONE))
    server.shutdown()
    server.server_close()
    fake.server.shutdown()
    fake.server.server_close()


@pytest.fixture()
def world(make_service):
    # отдельный шлюз на тест: админ и один пользователь, списки админа маленькие и точные
    shared = make_service()
    admin_uid, admin = admin_session(shared)
    user = shared.register(LOGIN, PASSWORD).json()["session"]
    return shared, admin_uid, admin, user


def reset_body(login: str) -> dict:
    # анонимный запрос на сброс пароля: логин и контакт едут в теле
    return {"kind": "password_reset", "title": "lost password", "body": "please help",
            "contact": "@someone", "login": login}


def ok(resp: httpx.Response) -> httpx.Response:
    # любой успешный код 2xx, тело ответа попадает в сообщение о сбое
    assert 200 <= resp.status_code < 300, resp.text
    return resp


def make_ticket(svc: Service, token: str | None, kind: str = "bug", **fields: object) -> int:
    # создаёт тикет с сессией и возвращает id из базы; заголовок уникален, тикеты не путаются
    body = {"kind": kind, "title": f"t-{secrets.token_hex(4)}", "body": "text", **fields}
    ok(svc.post("/v1/tickets", body, token))
    return db_rows(svc.db, "SELECT max(id) FROM tickets")[0][0]


def unwrap(body: dict) -> tuple[dict, list[dict]]:
    # тикет лежит в поле ticket или в корне ответа; комментарии рядом с ним или внутри него
    ticket = body.get("ticket", body)
    return ticket, body.get("comments", ticket.get("comments", []))


def read_ticket(svc: Service, token: str, tid: int, admin: bool = False) -> tuple[dict, list]:
    # одиночный тикет владельцем или админом, ответ обязан быть 200
    path = f"/v1/admin/tickets/{tid}" if admin else f"/v1/tickets/{tid}"
    resp = svc.get(path, token)
    assert resp.status_code == 200, resp.text
    return unwrap(resp.json())


def set_status(svc: Service, admin: str, tid: int, status: str) -> None:
    # админ меняет статус тикета, ответ обязан быть успешным
    ok(svc.post(f"/v1/admin/tickets/{tid}/status", {"status": status}, admin))


def post_comment(svc: Service, token: str, tid: int, text: str,
                 admin: bool = False) -> httpx.Response:
    # комментарий владельца или ответ админа; ответ возвращается как есть
    path = f"/v1/admin/tickets/{tid}/comments" if admin else f"/v1/tickets/{tid}/comments"
    return svc.post(path, {"body": text}, token)


def comment_count(svc: Service, tid: int) -> int:
    # число комментариев к тикету прямо в базе, мимо шлюза
    return db_rows(svc.db, "SELECT count(*) FROM ticket_comments WHERE ticket_id = ?", tid)[0][0]


def stored_status(svc: Service, tid: int) -> str:
    # статус тикета прямо из базы
    return db_rows(svc.db, "SELECT status FROM tickets WHERE id = ?", tid)[0][0]


# анонимный сброс пароля: без сессии, ответ всегда 202, лимит на ip


@pytest.mark.parametrize("login", BAD_LOGINS, ids=[repr(v)[:30] for v in BAD_LOGINS])
def test_anonymous_reset_with_bad_login_format_answers_202_and_stores_nothing(svc, login):
    # формат логина ответом не раскрывается: 202 и ни одной строки, как для неизвестного логина
    resp = svc.post("/v1/tickets", reset_body(login))
    assert resp.status_code == 202 and resp.json() == {"ok": True}
    assert db_rows(svc.db, "SELECT count(*) FROM tickets")[0][0] == 0


def test_anonymous_reset_for_known_login_is_202_and_keeps_the_owner(make_service):
    # известный логин: 202 и строка с kind, status и user_id владельца
    svc = make_service()
    uid = svc.store.create_user(LOGIN, PASSWORD)
    resp = svc.post("/v1/tickets", reset_body(LOGIN))
    assert resp.status_code == 202 and resp.json() == {"ok": True}
    assert db_rows(svc.db, "SELECT kind, status, user_id FROM tickets") == [
        ("password_reset", "open", uid)]


def test_anonymous_reset_answers_the_same_for_unknown_login_and_keeps_no_owner(make_service):
    # неизвестный логин получает тот же ответ байт в байт, тикет хранится с введённым логином без владельца
    svc = make_service()
    uid = svc.store.create_user(LOGIN, PASSWORD)
    known = svc.post("/v1/tickets", reset_body(LOGIN))
    unknown = svc.post("/v1/tickets", reset_body("nobody_here"))
    assert known.status_code == unknown.status_code == 202
    assert known.content == unknown.content
    assert sorted(db_rows(svc.db, "SELECT login, user_id FROM tickets")) == sorted([
        ("nobody_here", ""), (LOGIN, uid)])


def test_sixth_anonymous_reset_from_one_ip_is_429_rate_limited(make_service):
    # пять тикетов с одного ip проходят, шестой даёт 429 rate_limited и не сохраняется
    svc = make_service()
    logins = [f"reset_user_{i}" for i in range(6)]
    for login in logins:
        svc.store.create_user(login, PASSWORD)
    for login in logins[:5]:
        assert svc.post("/v1/tickets", reset_body(login)).status_code == 202
    blocked = svc.post("/v1/tickets", reset_body(logins[5]))
    assert blocked.status_code == 429 and err(blocked)["code"] == "rate_limited"
    assert db_rows(svc.db, "SELECT count(*) FROM tickets")[0][0] == 5


@pytest.mark.parametrize("kind", ["bug", "question"])
def test_anonymous_bug_or_question_is_401_unauthorized(make_service, kind):
    # без сессии bug и question закрыты кодом unauthorized, строка не создаётся
    svc = make_service()
    resp = svc.post("/v1/tickets", {"kind": kind, "title": "t", "body": "b"})
    assert resp.status_code == 401 and err(resp)["code"] == "unauthorized"
    assert db_rows(svc.db, "SELECT count(*) FROM tickets")[0][0] == 0


def test_gateway_token_and_no_token_cannot_create_or_list_tickets(gate):
    # шлюзовой токен не открывает тикеты, без токена список тоже закрыт
    body = {"kind": "bug", "title": "t", "body": "b"}
    attempts = [
        gate.svc.post("/v1/tickets", body, gate.ann.gateway),
        gate.svc.get("/v1/tickets", gate.ann.gateway),
        gate.svc.get("/v1/tickets"),
    ]
    for resp in attempts:
        assert resp.status_code == 401 and err(resp)["code"] == "unauthorized"


# создание тикетов с сессией


@pytest.mark.parametrize("kind", ["bug", "question", "password_reset"])
def test_session_creates_each_kind_and_owner_reads_it_open(gate, kind):
    # пользователь с сессией создаёт bug, question и password_reset; тикет открыт и виден ему
    tid = make_ticket(gate.svc, gate.ann.session, kind, contact="@ann")
    ticket, _ = read_ticket(gate.svc, gate.ann.session, tid)
    assert ticket["kind"] == kind and ticket["status"] == "open"
    assert ticket["user_id"] == gate.ann.uid and ticket["login"] == LOGIN
    assert ticket["contact"] == "@ann"


def test_owner_comes_from_session_not_from_request_body(gate):
    # user_id и login из тела игнорируются: владелец берётся из сессии, чужой его не видит
    tid = make_ticket(gate.svc, gate.ann.session, user_id=gate.bob.uid, login=BOB)
    rows = db_rows(gate.svc.db, "SELECT user_id, login FROM tickets WHERE id = ?", tid)
    assert rows == [(gate.ann.uid, LOGIN)]
    assert gate.svc.get(f"/v1/tickets/{tid}", gate.bob.session).status_code == 404


@pytest.mark.parametrize("field", ["title", "body"])
def test_blank_title_or_body_after_strip_is_400_and_stores_nothing(gate, field):
    # текст из одних пробелов отклоняется до сохранения
    before = db_rows(gate.svc.db, "SELECT count(*) FROM tickets")[0][0]
    resp = gate.svc.post("/v1/tickets", {"kind": "bug", "title": "t", "body": "b", field: " \t "},
                         gate.bob.session)
    assert resp.status_code == 400 and err(resp)["code"] == "bad_request"
    assert db_rows(gate.svc.db, "SELECT count(*) FROM tickets")[0][0] == before


def test_unknown_kind_is_400_bad_request(gate):
    # kind вне bug, question и password_reset отклоняется
    resp = gate.svc.post("/v1/tickets", {"kind": "feature", "title": "t", "body": "b"},
                         gate.bob.session)
    assert resp.status_code == 400 and err(resp)["code"] == "bad_request"


def test_malformed_json_on_ticket_route_is_400_bad_request(gate):
    # битый json на маршруте тикетов даёт bad_request, а не 500
    resp = gate.svc.post("/v1/tickets", raw=b"{not json", token=gate.bob.session)
    assert resp.status_code == 400 and err(resp)["code"] == "bad_request"


@pytest.mark.parametrize(("field", "limit"), [("title", 120), ("body", 4000), ("contact", 200)])
def test_title_body_contact_limits_are_inclusive(gate, field, limit):
    # граница включительная: limit символов проходят, limit + 1 даёт 400 bad_request
    base = {"kind": "bug", "title": "t", "body": "b"}
    ok(gate.svc.post("/v1/tickets", {**base, field: "x" * limit}, gate.bob.session))
    over = gate.svc.post("/v1/tickets", {**base, field: "x" * (limit + 1)}, gate.bob.session)
    assert over.status_code == 400 and err(over)["code"] == "bad_request"


@pytest.mark.parametrize("meta", ["text", [1, 2]], ids=["string", "array"])
def test_meta_must_be_a_json_object(gate, meta):
    # meta принимается только как json-объект; строка и массив дают 400
    resp = gate.svc.post("/v1/tickets", {"kind": "bug", "title": "t", "body": "b", "meta": meta},
                         gate.bob.session)
    assert resp.status_code == 400 and err(resp)["code"] == "bad_request"


def test_meta_object_of_900_bytes_is_stored_and_returned_as_object(gate):
    # объект 900 байт в компактной записи проходит и возвращается json-объектом
    meta = {"v": "a" * 892}
    assert len(json.dumps(meta, separators=(",", ":"))) == 900
    tid = make_ticket(gate.svc, gate.bob.session, meta=meta)
    ticket, _ = read_ticket(gate.svc, gate.bob.session, tid)
    assert ticket["meta"] == meta


def test_meta_over_1000_bytes_is_400_bad_request(gate):
    # объект 1100 байт не проходит, тикет не создаётся
    meta = {"v": "a" * 1092}
    assert len(json.dumps(meta, separators=(",", ":"))) == 1100
    resp = gate.svc.post("/v1/tickets", {"kind": "bug", "title": "t", "body": "b", "meta": meta},
                         gate.bob.session)
    assert resp.status_code == 400 and err(resp)["code"] == "bad_request"


def test_script_text_comes_back_verbatim_as_json(gate):
    # html в заголовке, тексте, контакте и комментарии возвращается как есть, ответ application/json
    text = "<script>alert(1)</script>"
    tid = make_ticket(gate.svc, gate.bob.session, title=text, body=text, contact=text)
    ok(post_comment(gate.svc, gate.bob.session, tid, text))
    raw = gate.svc.get(f"/v1/tickets/{tid}", gate.bob.session)
    assert raw.headers["content-type"].startswith("application/json")
    ticket, comments = unwrap(raw.json())
    assert (ticket["title"], ticket["body"], ticket["contact"]) == (text, text, text)
    assert comments[0]["body"] == text
    admin_view, _ = read_ticket(gate.svc, gate.admin.session, tid, admin=True)
    assert admin_view["title"] == text


def test_sql_metacharacters_are_stored_verbatim_and_table_survives(gate):
    # sql в тексте хранится как строка, таблица тикетов после такого текста на месте
    evil = "'; DROP TABLE tickets;--"
    tid = make_ticket(gate.svc, gate.bob.session, title=evil, body="1' OR '1'='1")
    ok(post_comment(gate.svc, gate.bob.session, tid, "1); DROP TABLE tickets;--"))
    ticket, comments = read_ticket(gate.svc, gate.bob.session, tid)
    assert ticket["title"] == evil and ticket["body"] == "1' OR '1'='1"
    assert comments[0]["body"] == "1); DROP TABLE tickets;--"
    assert db_rows(gate.svc.db, "SELECT count(*) FROM tickets")[0][0] > 0


# чтение и изоляция


def test_user_list_has_only_own_tickets_newest_first(gate):
    # список пользователя содержит только его тикеты, новые первыми
    mine = [make_ticket(gate.svc, gate.carol.session) for _ in range(2)]
    foreign = make_ticket(gate.svc, gate.bob.session)
    listed = gate.svc.get("/v1/tickets", gate.carol.session).json()["tickets"]
    ids = [t["id"] for t in listed]
    assert set(mine) <= set(ids) and foreign not in ids
    assert all(t["user_id"] == gate.carol.uid for t in listed)
    assert ids == sorted(ids, reverse=True)


def test_user_ticket_shapes_have_documented_fields_and_no_closed_by(gate):
    # элемент списка несёт ровно поля спеки без closed_by, одиночный тикет тоже без него
    tid = make_ticket(gate.svc, gate.bob.session, meta={"app": "1.2.3", "platform": "linux"})
    listed = gate.svc.get("/v1/tickets", gate.bob.session).json()["tickets"]
    item = next(t for t in listed if t["id"] == tid)
    assert set(item) == USER_KEYS
    assert item["meta"] == {"app": "1.2.3", "platform": "linux"}
    ticket, comments = read_ticket(gate.svc, gate.bob.session, tid)
    assert USER_KEYS <= set(ticket) and "closed_by" not in ticket
    assert comments == []


def test_foreign_and_missing_ticket_ids_are_404_not_found(gate):
    # чужой и несуществующий id дают один и тот же 404 not_found
    tid = make_ticket(gate.svc, gate.bob.session)
    foreign = gate.svc.get(f"/v1/tickets/{tid}", gate.carol.session)
    missing = gate.svc.get("/v1/tickets/999999", gate.carol.session)
    for resp in (foreign, missing):
        assert resp.status_code == 404 and err(resp)["code"] == "not_found"


def test_admin_ticket_routes_refuse_anonymous_and_users(gate):
    # админские маршруты без входа дают 401, обычный пользователь получает 403
    tid = make_ticket(gate.svc, gate.carol.session)
    for path in ("/v1/admin/tickets", f"/v1/admin/tickets/{tid}"):
        assert gate.svc.get(path).status_code == 401
        denied = gate.svc.get(path, gate.carol.session)
        assert denied.status_code == 403 and err(denied)["code"] == "forbidden"
    denied_reply = post_comment(gate.svc, gate.carol.session, tid, "hi", admin=True)
    assert denied_reply.status_code == 403
    assert comment_count(gate.svc, tid) == 0


def test_admin_reads_any_ticket_with_comments_and_missing_is_404(gate):
    # админ читает чужой тикет вместе с комментариями; несуществующий id даёт 404 not_found
    tid = make_ticket(gate.svc, gate.carol.session)
    ok(post_comment(gate.svc, gate.carol.session, tid, "help"))
    ticket, comments = read_ticket(gate.svc, gate.admin.session, tid, admin=True)
    assert ticket["user_id"] == gate.carol.uid and len(comments) == 1
    missing = gate.svc.get("/v1/admin/tickets/999999", gate.admin.session)
    assert missing.status_code == 404 and err(missing)["code"] == "not_found"


# комментарии


def test_owner_comment_is_listed_with_author_and_is_admin_false(gate):
    # комментарий владельца виден с author равным id пользователя и is_admin ложью
    tid = make_ticket(gate.svc, gate.bob.session)
    ok(post_comment(gate.svc, gate.bob.session, tid, "details"))
    _, comments = read_ticket(gate.svc, gate.bob.session, tid)
    assert len(comments) == 1 and set(comments[0]) == COMMENT_KEYS
    assert comments[0]["author"] == gate.bob.uid and comments[0]["body"] == "details"
    assert not comments[0]["is_admin"]


def test_admin_reply_is_visible_to_owner_with_is_admin_true(gate):
    # ответ админа виден владельцу с is_admin истиной, id админа владельцу не показывается (author support)
    tid = make_ticket(gate.svc, gate.carol.session)
    ok(post_comment(gate.svc, gate.admin.session, tid, "we see it", admin=True))
    _, comments = read_ticket(gate.svc, gate.carol.session, tid)
    assert len(comments) == 1
    assert comments[0]["author"] == "support" and comments[0]["is_admin"]
    assert gate.admin.uid not in json.dumps(comments)


def test_comment_body_is_1_to_2000_characters(gate):
    # комментарий из пробелов и в 2001 символ дают 400, в 2000 символов проходит
    tid = make_ticket(gate.svc, gate.bob.session)
    blank = post_comment(gate.svc, gate.bob.session, tid, "  ")
    assert blank.status_code == 400 and err(blank)["code"] == "bad_request"
    ok(post_comment(gate.svc, gate.bob.session, tid, "x" * 2000))
    over = post_comment(gate.svc, gate.bob.session, tid, "x" * 2001)
    assert over.status_code == 400 and err(over)["code"] == "bad_request"
    assert comment_count(gate.svc, tid) == 1


def test_foreign_user_cannot_comment_on_someone_elses_ticket(gate):
    # чужой пользователь не пишет в чужой тикет, комментарий не сохраняется
    tid = make_ticket(gate.svc, gate.carol.session)
    resp = post_comment(gate.svc, gate.bob.session, tid, "hi")
    assert resp.status_code in (403, 404)  # спека называет владельца, код отказа не назван
    assert comment_count(gate.svc, tid) == 0


def test_user_cannot_comment_on_closed_ticket_but_admin_can(gate):
    # в закрытый тикет владелец не пишет (409, код ожидается conflict), админ пишет
    tid = make_ticket(gate.svc, gate.carol.session)
    set_status(gate.svc, gate.admin.session, tid, "closed")
    refused = post_comment(gate.svc, gate.carol.session, tid, "one more")
    assert refused.status_code == 409 and "code" in err(refused)
    ok(post_comment(gate.svc, gate.admin.session, tid, "closed by me", admin=True))
    assert comment_count(gate.svc, tid) == 1


# статусы


def test_status_change_is_refused_for_anonymous_and_users(gate):
    # смена статуса только админом: без входа 401, пользователь 403, статус не меняется
    tid = make_ticket(gate.svc, gate.carol.session)
    path = f"/v1/admin/tickets/{tid}/status"
    anon = gate.svc.post(path, {"status": "closed"})
    assert anon.status_code == 401 and err(anon)["code"] == "unauthorized"
    user = gate.svc.post(path, {"status": "closed"}, gate.carol.session)
    assert user.status_code == 403 and err(user)["code"] == "forbidden"
    assert stored_status(gate.svc, tid) == "open"


def test_admin_moves_ticket_through_in_progress_closed_and_back_to_open(gate):
    # админ переводит тикет по статусам, владелец на каждом шаге видит текущий статус
    tid = make_ticket(gate.svc, gate.carol.session)
    for status in ("in_progress", "closed", "open"):
        set_status(gate.svc, gate.admin.session, tid, status)
        ticket, _ = read_ticket(gate.svc, gate.carol.session, tid)
        assert ticket["status"] == status


def test_closing_stores_admin_id_and_reopening_clears_it(gate):
    # closed_by хранит id админа при закрытии и очищается при переоткрытии
    tid = make_ticket(gate.svc, gate.carol.session)
    set_status(gate.svc, gate.admin.session, tid, "closed")
    closed, _ = read_ticket(gate.svc, gate.admin.session, tid, admin=True)
    assert closed["closed_by"] == gate.admin.uid
    set_status(gate.svc, gate.admin.session, tid, "open")
    reopened, _ = read_ticket(gate.svc, gate.admin.session, tid, admin=True)
    assert not reopened["closed_by"]


def test_status_outside_the_three_values_is_400(gate):
    # статус вне open, in_progress и closed отклоняется, текущий статус не меняется
    tid = make_ticket(gate.svc, gate.carol.session)
    for value in ("done", "Closed", ""):
        resp = gate.svc.post(f"/v1/admin/tickets/{tid}/status", {"status": value},
                             gate.admin.session)
        assert resp.status_code == 400 and err(resp)["code"] == "bad_request"
    assert stored_status(gate.svc, tid) == "open"


@pytest.mark.parametrize("action", ["status", "comment"])
def test_updated_at_moves_on_status_change_and_on_comment(gate, action):
    # updated_at двигается при смене статуса и при комментарии; старое значение задано в базе
    tid = make_ticket(gate.svc, gate.ann.session)
    db_exec(gate.svc.db, f"UPDATE tickets SET updated_at = 1 WHERE id = {tid}")
    if action == "status":
        set_status(gate.svc, gate.admin.session, tid, "in_progress")
    else:
        ok(post_comment(gate.svc, gate.ann.session, tid, "bump"))
    ticket, _ = read_ticket(gate.svc, gate.admin.session, tid, admin=True)
    assert ticket["updated_at"] > 1


# пароль и блокировка


def test_must_change_user_is_blocked_from_tickets_until_password_change(gate):
    # после сброса сессия с must_change не создаёт и не читает тикеты, пока пароль не сменён
    other = make_ticket(gate.svc, gate.ann.session)
    temp = admin_reset(gate.svc, gate.admin.session, gate.must.uid)
    session = gate.svc.login(MUST, temp).json()["session"]
    created = gate.svc.post("/v1/tickets", {"kind": "bug", "title": "t", "body": "b"}, session)
    assert created.status_code == 403 and err(created)["code"] == "must_change_password"
    listed = gate.svc.get("/v1/tickets", session)
    assert listed.status_code == 403 and err(listed)["code"] == "must_change_password"
    commented = post_comment(gate.svc, session, other, "x")
    assert commented.status_code == 403 and err(commented)["code"] == "must_change_password"
    ok(gate.svc.post("/v1/auth/password", {"old": temp, "new": NEW}, session))
    assert gate.svc.get("/v1/tickets", session).status_code == 200


def test_disabled_user_session_loses_ticket_access(gate):
    # блокировка гасит сессию: список и создание тикетов дают 401
    ok(gate.svc.post(f"/v1/admin/users/{gate.gone.uid}/disable", {"disabled": True},
                     gate.admin.session))
    assert gate.svc.get("/v1/tickets", gate.gone.session).status_code == 401
    created = gate.svc.post("/v1/tickets", {"kind": "bug", "title": "t", "body": "b"},
                            gate.gone.session)
    assert created.status_code == 401


def test_password_reset_ticket_end_to_end(make_service):
    # анонимный сброс: админ видит тикет открытым, сбрасывает пароль и закрывает; временный вход
    # с must_change
    svc = make_service()
    uid = svc.store.create_user(FLOW, PASSWORD)
    admin_uid, admin = admin_session(svc)
    title = "lost access 4421"
    sent = svc.post("/v1/tickets", {"kind": "password_reset", "title": title,
                                    "body": "cannot log in", "contact": "@flow_tg", "login": FLOW})
    assert sent.status_code == 202 and sent.json() == {"ok": True}
    listed = svc.get("/v1/admin/tickets?kind=password_reset&status=open", admin).json()["tickets"]
    mine = [t for t in listed if t["title"] == title]
    assert len(mine) == 1
    ticket = mine[0]
    assert ticket["status"] == "open" and ticket["user_id"] == uid
    assert ticket["login"] == FLOW and ticket["contact"] == "@flow_tg"
    temp = admin_reset(svc, admin, uid)
    assert len(temp) == 16
    set_status(svc, admin, ticket["id"], "closed")
    closed, _ = read_ticket(svc, admin, ticket["id"], admin=True)
    assert closed["status"] == "closed" and closed["closed_by"] == admin_uid
    fresh = svc.login(FLOW, temp)
    assert fresh.status_code == 200 and fresh.json()["must_change_password"] is True


# админский список: фильтры, счётчики, страницы


def test_admin_list_filters_by_status_and_kind(world):
    # фильтры status и kind режут список по отдельности и вместе; элементы админского списка полные
    svc, admin_uid, admin, user = world
    question = make_ticket(svc, user, "question")
    bug = make_ticket(svc, user)
    open_bug = make_ticket(svc, user)
    set_status(svc, admin, bug, "closed")

    def listed(**params: str) -> dict[int, dict]:
        # элементы списка админа по id; параметры кодируются в строку запроса
        resp = svc.get("/v1/admin/tickets?" + urlencode(params), admin)
        assert resp.status_code == 200, resp.text
        return {t["id"]: t for t in resp.json()["tickets"]}

    by_kind = listed(kind="question")
    assert set(by_kind) == {question} and set(by_kind[question]) == ADMIN_KEYS
    closed = listed(status="closed")
    assert set(closed) == {bug} and closed[bug]["closed_by"] == admin_uid
    assert set(listed(status="open", kind="bug")) == {open_bug}


def test_admin_counts_cover_the_whole_table_whatever_the_filter(world):
    # counts считает всю таблицу по статусам; фильтры и limit строку счётчиков не меняют
    svc, _, admin, user = world
    first = make_ticket(svc, user)
    second = make_ticket(svc, user)
    make_ticket(svc, user)
    make_ticket(svc, user, "question")
    set_status(svc, admin, first, "in_progress")
    set_status(svc, admin, second, "closed")
    expected = {"open": 2, "in_progress": 1, "closed": 1}
    for params in ({}, {"kind": "question"}, {"status": "closed", "limit": "1"}):
        resp = svc.get("/v1/admin/tickets?" + urlencode(params), admin)
        assert resp.status_code == 200
        counts = resp.json()["counts"]
        assert {s: counts.get(s, 0) for s in STATUSES} == expected


def test_admin_list_limit_and_offset_split_without_overlap(world):
    # limit и offset делят список на страницы без пересечений и без потерь
    svc, _, admin, user = world
    created = {make_ticket(svc, user) for _ in range(5)}

    def page(**params: str) -> list[int]:
        # id тикетов на одной странице списка админа
        resp = svc.get("/v1/admin/tickets?" + urlencode(params), admin)
        assert resp.status_code == 200, resp.text
        return [t["id"] for t in resp.json()["tickets"]]

    pages = [page(limit="2"), page(limit="2", offset="2"), page(limit="2", offset="4")]
    assert [len(p) for p in pages] == [2, 2, 1]
    flat = [tid for p in pages for tid in p]
    assert len(set(flat)) == 5 and set(flat) == created


@pytest.mark.parametrize(("name", "value"), [
    ("status", "bogus"), ("kind", "feature"), ("limit", "abc"), ("limit", "-1"), ("offset", "-1"),
])
def test_admin_list_bad_filter_values_are_400(gate, name, value):
    # значения вне списка, нечисловой и отрицательные limit или offset дают 400 bad_request
    resp = gate.svc.get("/v1/admin/tickets?" + urlencode({name: value}), gate.admin.session)
    assert resp.status_code == 400 and err(resp)["code"] == "bad_request"


@pytest.mark.parametrize("value", ["open' OR '1'='1", "bug; DROP TABLE tickets;--",
                                   "1 UNION SELECT 1"])
def test_sql_looking_filter_values_do_not_break_admin_list(gate, value):
    # sql-похожие значения отсекаются валидацией, таблица и список остаются рабочими
    for name in ("status", "kind"):
        resp = gate.svc.get("/v1/admin/tickets?" + urlencode({name: value}), gate.admin.session)
        assert resp.status_code == 400 and err(resp)["code"] == "bad_request"
    assert gate.svc.get("/v1/admin/tickets?limit=1", gate.admin.session).status_code == 200
    assert db_rows(gate.svc.db, "SELECT count(*) FROM tickets")[0][0] > 0


# лимиты открытых тикетов и журнал


def test_twenty_open_tickets_per_user_then_429_and_closing_frees_a_slot(gate):
    # двадцать открытых тикетов проходят, двадцать первый даёт 429 rate_limited;
    # закрытие освобождает место
    made = [make_ticket(gate.svc, gate.cap.session) for _ in range(20)]
    blocked = gate.svc.post("/v1/tickets", {"kind": "bug", "title": "t", "body": "b"},
                            gate.cap.session)
    assert blocked.status_code == 429 and err(blocked)["code"] == "rate_limited"
    make_ticket(gate.svc, gate.bob.session)  # лимит другого пользователя не задет
    set_status(gate.svc, gate.admin.session, made[0], "closed")
    make_ticket(gate.svc, gate.cap.session)  # закрытый тикет больше не считается открытым


def test_logs_hold_no_ticket_text_contact_login_comment_or_password(gate, caplog, capsys):
    # журнал не получает заголовок, текст, контакт, логин, комментарий и пароль; маркеры уникальны
    caplog.set_level(logging.DEBUG)
    capsys.readouterr()  # выбрасываем то, что записано до теста
    session = gate.svc.register(MARK, PASSWORD).json()["session"]
    anon = gate.svc.post("/v1/tickets", {"kind": "password_reset", "title": "mark-title-4417",
                                         "body": "mark-body-4417", "contact": "mark-contact-4417",
                                         "login": MARK})
    assert anon.status_code == 202  # запрос принят, дальше смотрим журнал
    tid = make_ticket(gate.svc, session, title="mark-title-4417", body="mark-body-4417",
                      contact="mark-contact-4417")
    ok(post_comment(gate.svc, session, tid, "mark-comment-4417"))
    set_status(gate.svc, gate.admin.session, tid, "in_progress")
    captured = capsys.readouterr()
    text = captured.out + captured.err + caplog.text
    markers = ("mark-title-4417", "mark-body-4417", "mark-contact-4417", "mark-comment-4417",
               MARK, PASSWORD)
    for marker in markers:
        assert marker not in text
