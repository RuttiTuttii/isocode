"""harness ticket и harness admin против реального шлюза: тикеты, роли, блокировка, сброс.

контракт из docs/ACCOUNTS.md, реализацию cli тесты не читают. шлюз, фейковый апстрим и вход
берутся из test_accounts и test_account_cli, сами эти файлы не меняем.
"""

from __future__ import annotations

import io
import json
import secrets
import sys
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from harness.cli import main
from harness.config import read_secrets

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import isocode_cloud as cloud  # noqa: E402

from test_accounts import BASE, FakeUpstream, Service, db_rows  # noqa: E402
from test_accounts import make_service  # noqa: E402,F401
from test_accounts import upstream  # noqa: E402,F401
from test_account_cli import (  # noqa: E402
    DEAD_URL,
    LOGIN,
    PASSWORD,
    Run,
    block_network,
    expect_ok,
    isolate,  # noqa: F401
    where,
)

BOSS = "boss_cli"  # админ модуля, заводится прямо в шлюзе
BOB = "bob_cli"  # второй пользователь: чужие тикеты и чужие id
ZERO = "0" * 32  # id пользователя, которого в базе нет
REMOTE = "http://gateway.invalid:9"  # plain http на чужой хост, без --insecure не пускается
ADMIN_NAMES = ["users", "role", "disable", "reset-password", "tickets", "ticket",
               "ticket-comment", "ticket-status"]
BIG_META = json.dumps({"v": "a" * 1092}, separators=(",", ":"))  # ровно 1100 байт
assert len(BIG_META.encode()) == 1100


@dataclass
class Gate:
    # общий шлюз модуля: сервис и id трёх аккаунтов, у всех пароль PASSWORD
    svc: Service
    ann: str
    bob: str
    boss: str


class Recorder:
    # фейковый шлюз: запоминает путь, заголовок авторизации и тело, отвечает заготовкой
    def __init__(self, status: int, payload: dict) -> None:
        self.seen: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def do_POST(self) -> None:
                # запись запроса и ответ заготовкой
                raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                outer.seen.append({"path": self.path,
                                   "auth": self.headers.get("Authorization"),
                                   "body": json.loads(raw or b"{}")})
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture(scope="module")
def gate(tmp_path_factory):
    # один шлюз на модуль: три аккаунта хэшируются один раз, cli входит по паролю
    db = tmp_path_factory.mktemp("cli_tickets") / "gate.db"
    fake = FakeUpstream()
    settings = cloud.Settings(**{**BASE, "db_path": str(db), "upstream_url": fake.url})
    store = cloud.Store(settings.db_path)
    handler = cloud.make_handler(cloud.Gateway(settings, store))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    shared = Service(f"http://127.0.0.1:{server.server_port}", store, db, fake)
    yield Gate(shared, store.create_user(LOGIN, PASSWORD), store.create_user(BOB, PASSWORD),
               store.create_user(BOSS, PASSWORD, role="admin"))
    server.shutdown()
    server.server_close()
    fake.server.shutdown()
    fake.server.server_close()


@pytest.fixture()
def make_recorder():
    # фабрика фейковых шлюзов на тест, все серверы гасятся после теста
    made: list[Recorder] = []

    def make(status: int, payload: dict) -> Recorder:
        # один фейк с заданным ответом
        rec = Recorder(status, payload)
        made.append(rec)
        return rec

    yield make
    for rec in made:
        rec.server.shutdown()
        rec.server.server_close()


@pytest.fixture()
def cli(monkeypatch, capsys):
    # вызов cli с --json; argparse отказывает через SystemExit, он превращается в код выхода
    def call(*argv: str, stdin: str = "") -> Run:
        # вывод прошлых вызовов и печать init выбрасываем, чтобы каждый ответ был один json
        capsys.readouterr()
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin.encode()), "utf-8"))
        try:
            code = main([*argv, "--json"])
        except SystemExit as exc:
            code = exc.code  # argparse завершил процесс сам, json на stdout не пишется
        captured = capsys.readouterr()
        return Run(code, captured.out, captured.err)

    return call


@pytest.fixture(autouse=True)
def stay_out_of_repo(tmp_path, monkeypatch):
    # рабочий каталог во временной папке: база и файлы не попадают в корень репозитория
    monkeypatch.chdir(tmp_path)


# хелперы: проекты, вход, разбор ответов

def new_root(tmp_path: Path, name: str) -> Path:
    # пустой проект с config.yaml и базой, как в test_account_cli
    root = tmp_path / name
    root.mkdir()
    assert main(["init", "--root", str(root)]) == 0
    return root


def sign_in(cli, root: Path, url: str, login: str = LOGIN) -> None:
    # вход через account login с паролем в stdin: сессия ложится в секреты проекта
    expect_ok(cli("account", "login", *where(root, url), "--login", login,
                  "--password-stdin", stdin=PASSWORD + "\n"))


def signed(cli, tmp_path: Path, name: str, url: str, login: str = LOGIN) -> Path:
    # новый проект, уже вошедший под логином
    root = new_root(tmp_path, name)
    sign_in(cli, root, url, login)
    return root


def session_of(root: Path) -> str:
    # сессия isu_ из секретов проекта
    return read_secrets(root)["ISOCODE_SESSION"]


def fresh_owner(cli, tmp_path: Path, gate: Gate, name: str) -> tuple[Path, str, str]:
    # свой пользователь на тест: открытых тикетов у общего логина копится больше лимита в 20
    login = f"own_{secrets.token_hex(4)}"
    uid = gate.svc.store.create_user(login, PASSWORD)
    return signed(cli, tmp_path, name, gate.svc.url, login), login, uid


def expect_reason(res: Run, reason: str, code: int | None = None) -> dict:
    # отказ: ok false, текст ошибки и причина; код выхода точный, если задан, иначе ненулевой
    body = res.body
    assert body["ok"] is False and body["error"], res.out
    assert body["reason"] == reason, f"reason {body.get('reason')!r}, want {reason!r}"
    if code is None:
        assert res.code != 0
    else:
        assert res.code == code
    return body


def expect_refused(res: Run) -> None:
    # отказ перечисления: argparse закрывает процесс кодом 2 без json, либо json с bad_request
    if res.out.strip():
        expect_reason(res, "bad_request")
    else:
        assert res.code == 2, res.err


def records(node: object, key: str) -> list[dict]:
    # записи с полем key в порядке появления: тикеты по title, пользователи по login
    if isinstance(node, dict):
        if key in node:
            return [node]
        return [rec for value in node.values() for rec in records(value, key)]
    if isinstance(node, list):
        return [rec for value in node for rec in records(value, key)]
    return []


def find_key(node: object, key: str) -> object:
    # значение поля key на любой глубине, None если его нет
    if isinstance(node, dict):
        if key in node:
            return node[key]
        children = list(node.values())
    elif isinstance(node, list):
        children = node
    else:
        return None
    for child in children:
        found = find_key(child, key)
        if found is not None:
            return found
    return None


def comments_of(body: dict) -> list[dict]:
    # комментарии тикета из ответа cli, где бы они ни лежали
    return find_key(body, "comments") or []


# хелперы: тикеты и база

def uniq(prefix: str) -> str:
    # заголовок, уникальный в пределах общего шлюза модуля
    return f"{prefix}-{secrets.token_hex(4)}"


def ticket_id(svc: Service, title: str) -> int:
    # id тикета по заголовку прямо из базы, мимо шлюза
    return db_rows(svc.db, "SELECT id FROM tickets WHERE title = ?", title)[0][0]


def ticket_meta(svc: Service, tid: int) -> dict:
    # meta тикета из базы: там лежит json-строка
    return json.loads(db_rows(svc.db, "SELECT meta FROM tickets WHERE id = ?", tid)[0][0])


def comment_count(svc: Service, tid: int) -> int:
    # число комментариев к тикету прямо в базе
    return db_rows(svc.db, "SELECT count(*) FROM ticket_comments WHERE ticket_id = ?", tid)[0][0]


def state(svc: Service) -> tuple:
    # срез базы, который отказанные команды обязаны оставить как был
    return (db_rows(svc.db, "SELECT id, role, disabled, must_change FROM users ORDER BY id"),
            db_rows(svc.db, "SELECT id, status, closed_by FROM tickets ORDER BY id"),
            db_rows(svc.db, "SELECT count(*) FROM ticket_comments"))


def submit(cli, root: Path, svc: Service, title: str, kind: str = "bug") -> int:
    # тикет от вошедшего через cli, возвращает id из базы по заголовку
    expect_ok(cli("ticket", "submit", *where(root, svc.url), "--kind", kind,
                  "--title", title, "--body", "details"))
    return ticket_id(svc, title)


def ticket_argv(sub: str, tid: int) -> list[str]:
    # команда над одним тикетом: показ или комментарий
    if sub == "show":
        return ["ticket", "show", "--id", str(tid)]
    return ["ticket", "comment", "--id", str(tid), "--body", "hi"]


def admin_argv(name: str, uid: str = ZERO, tid: str = "1") -> list[str]:
    # одна админская команда с целями: пользователь по uid и тикет по tid
    return {
        "users": ["admin", "users"],
        "role": ["admin", "role", "--id", uid, "--role", "admin"],
        "disable": ["admin", "disable", "--id", uid],
        "reset-password": ["admin", "reset-password", "--id", uid],
        "tickets": ["admin", "tickets"],
        "ticket": ["admin", "ticket", "--id", tid],
        "ticket-comment": ["admin", "ticket-comment", "--id", tid, "--body", "hi"],
        "ticket-status": ["admin", "ticket-status", "--id", tid, "--status", "closed"],
    }[name]


# списки параметров

NO_SESSION = [
    pytest.param(["ticket", "list"], id="ticket-list"),
    pytest.param(["ticket", "show", "--id", "1"], id="ticket-show"),
    pytest.param(["ticket", "comment", "--id", "1", "--body", "hi"], id="ticket-comment"),
    pytest.param(["ticket", "submit", "--kind", "bug", "--title", "t", "--body", "b"],
                 id="submit-bug"),
    pytest.param(["ticket", "submit", "--kind", "question", "--title", "t", "--body", "b"],
                 id="submit-question"),
    *[pytest.param(admin_argv(name), id=f"admin-{name}") for name in ADMIN_NAMES],
]

BAD_META = [
    pytest.param("[1,2]", id="array"),
    pytest.param('"text"', id="string"),
    pytest.param("{bad", id="broken-json"),
    pytest.param(BIG_META, id="over-1000-bytes"),
]

BAD_ENUM = [
    pytest.param(LOGIN, ["ticket", "submit", "--kind", "feature", "--title", "t", "--body", "b"],
                 id="kind-feature"),
    pytest.param(BOSS, ["admin", "tickets", "--status", "bogus"], id="filter-status-bogus"),
    pytest.param(BOSS, ["admin", "tickets", "--kind", "feature"], id="filter-kind-feature"),
    pytest.param(BOSS, ["admin", "ticket-status", "--id", "1", "--status", "done"],
                 id="status-done"),
    pytest.param(BOSS, ["admin", "role", "--id", ZERO, "--role", "owner"], id="role-owner"),
]

BAD_REQUEST = [
    pytest.param(LOGIN, ["ticket", "show", "--id", "abc"], id="show-non-numeric-id"),
    pytest.param(LOGIN, ["ticket", "comment", "--id", "x1", "--body", "hi"],
                 id="comment-non-numeric-id"),
    pytest.param(BOSS, ["admin", "ticket", "--id", "abc"], id="admin-ticket-non-numeric-id"),
    pytest.param(BOSS, ["admin", "ticket-status", "--id", "one", "--status", "closed"],
                 id="status-non-numeric-id"),
    pytest.param(BOSS, ["admin", "tickets", "--limit", "-1"], id="negative-limit"),
    pytest.param(BOSS, ["admin", "tickets", "--offset", "-1"], id="negative-offset"),
    pytest.param(LOGIN, ["ticket", "submit", "--kind", "bug", "--title", "", "--body", "b"],
                 id="empty-title"),
    pytest.param(LOGIN, ["ticket", "submit", "--kind", "bug", "--title", "t", "--body", ""],
                 id="empty-body"),
]


# отправка тикетов

def test_anonymous_reset_has_no_authorization_and_carries_login_and_contact(
        cli, tmp_path, make_recorder):
    # анонимный сброс без заголовка авторизации, логин и контакт едут в теле
    rec = make_recorder(202, {"ok": True})
    root = new_root(tmp_path, "anon")
    res = cli("ticket", "submit", *where(root, rec.url), "--kind", "password_reset",
              "--title", "lost access", "--body", "cannot log in", "--contact", "@ann_tg",
              "--login", LOGIN)
    assert res.code == 0 and res.body == {"ok": True}
    sent = rec.seen[-1]
    assert sent["path"] == "/v1/tickets" and sent["auth"] is None
    assert sent["body"]["kind"] == "password_reset" and sent["body"]["login"] == LOGIN
    assert sent["body"]["contact"] == "@ann_tg"


def test_signed_in_submit_sends_session_as_bearer_to_post_tickets(
        cli, tmp_path, gate, make_recorder):
    # вошедший шлёт тикет с сохранённой сессией в Bearer на POST /v1/tickets
    rec = make_recorder(201, {"ok": True, "ticket": {"id": 1}})
    root = signed(cli, tmp_path, "bearer", gate.svc.url)
    expect_ok(cli("ticket", "submit", *where(root, rec.url), "--kind", "bug",
                  "--title", "crash", "--body", "on start"))
    sent = rec.seen[-1]
    assert sent["path"] == "/v1/tickets"
    assert sent["auth"] == f"Bearer {session_of(root)}"


def test_signed_in_bug_is_owned_by_the_session_user_and_listed_for_them(cli, tmp_path, gate):
    # тикет вошедшего хранится с его user_id и логином и попадает в его список
    ann, ann_login, ann_uid = fresh_owner(cli, tmp_path, gate, "owner")
    tid = submit(cli, ann, gate.svc, uniq("owned"))
    rows = db_rows(gate.svc.db, "SELECT user_id, login FROM tickets WHERE id = ?", tid)
    assert rows == [(ann_uid, ann_login)]
    body = expect_ok(cli("ticket", "list", *where(ann, gate.svc.url)))
    assert tid in [t["id"] for t in records(body, "title")]


def test_submit_adds_version_and_platform_to_meta_when_no_meta_json(cli, tmp_path, gate):
    # без --meta-json cli кладёт в meta ключи version и platform
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "meta_auto")
    tid = submit(cli, ann, gate.svc, uniq("meta"))
    assert {"version", "platform"} <= set(ticket_meta(gate.svc, tid))


def test_meta_json_given_by_the_caller_is_stored_as_is(cli, tmp_path, gate):
    # свой объект meta уходит в базу ровно как передан, автоматических ключей нет
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "meta_own")
    title = uniq("own-meta")
    expect_ok(cli("ticket", "submit", *where(ann, gate.svc.url), "--kind", "bug",
                  "--title", title, "--body", "b", "--meta-json", '{"screen":"login","n":3}'))
    assert ticket_meta(gate.svc, ticket_id(gate.svc, title)) == {"screen": "login", "n": 3}


def test_meta_of_900_bytes_is_accepted_and_stored(cli, tmp_path, gate):
    # объект 900 байт в компактной записи проходит и попадает в базу целиком
    meta = {"v": "a" * 892}
    text = json.dumps(meta, separators=(",", ":"))
    assert len(text) == 900
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "meta_900")
    title = uniq("big-meta")
    expect_ok(cli("ticket", "submit", *where(ann, gate.svc.url), "--kind", "bug",
                  "--title", title, "--body", "b", "--meta-json", text))
    assert ticket_meta(gate.svc, ticket_id(gate.svc, title)) == meta


@pytest.mark.parametrize("dropped", ["--login", "--contact"])
def test_anonymous_reset_without_login_or_contact_is_refused_before_network(
        cli, tmp_path, monkeypatch, dropped):
    # анонимный сброс без логина или контакта отказывает до сети: argparse или bad_request
    calls = block_network(monkeypatch)
    root = new_root(tmp_path, "partial")
    given = {"--login": LOGIN, "--contact": "@ann_tg"}
    extra = [part for flag, value in given.items() if flag != dropped for part in (flag, value)]
    res = cli("ticket", "submit", *where(root, DEAD_URL), "--kind", "password_reset",
              "--title", "t", "--body", "b", *extra)
    expect_refused(res)
    assert calls == []


@pytest.mark.parametrize("argv", NO_SESSION)
def test_every_command_without_saved_session_is_no_session_without_network(
        cli, tmp_path, monkeypatch, argv):
    # без сохранённой сессии любая команда кроме анонимного сброса даёт no_session, сети нет
    calls = block_network(monkeypatch)
    root = new_root(tmp_path, "nosession")
    expect_reason(cli(*argv, *where(root, DEAD_URL)), "no_session", code=2)
    assert calls == []


@pytest.mark.parametrize("meta", BAD_META)
def test_meta_json_not_a_small_object_is_bad_request_before_network(
        cli, tmp_path, monkeypatch, gate, meta):
    # meta не json-объект или больше 1000 байт: bad_request до сети
    ann = signed(cli, tmp_path, "bad_meta", gate.svc.url)
    calls = block_network(monkeypatch)
    res = cli("ticket", "submit", *where(ann, DEAD_URL), "--kind", "bug", "--title", "t",
              "--body", "b", "--meta-json", meta)
    expect_reason(res, "bad_request")
    assert calls == []


@pytest.mark.parametrize(("who", "argv"), BAD_REQUEST)
def test_local_validation_is_bad_request_before_network(
        cli, tmp_path, monkeypatch, gate, who, argv):
    # пустой заголовок, текст, нечисловой id и отрицательные limit и offset: bad_request без сети
    root = signed(cli, tmp_path, "validate", gate.svc.url, who)
    calls = block_network(monkeypatch)
    expect_reason(cli(*argv, *where(root, DEAD_URL)), "bad_request")
    assert calls == []


@pytest.mark.parametrize(("who", "argv"), BAD_ENUM)
def test_bad_enum_values_are_refused_before_network(cli, tmp_path, monkeypatch, gate, who, argv):
    # значения вне перечисления отказаны: argparse кодом 2 или bad_request, сети нет
    root = signed(cli, tmp_path, "enum", gate.svc.url, who)
    calls = block_network(monkeypatch)
    expect_refused(cli(*argv, *where(root, DEAD_URL)))
    assert calls == []


# тикеты владельца

def test_ticket_list_has_only_own_tickets_newest_first(cli, tmp_path, gate):
    # список показывает только свои тикеты и идёт от новых к старым
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "list_ann")
    bob = signed(cli, tmp_path, "list_bob", gate.svc.url, BOB)
    mine = [submit(cli, ann, gate.svc, uniq("mine")) for _ in range(2)]
    foreign = submit(cli, bob, gate.svc, uniq("foreign"))
    body = expect_ok(cli("ticket", "list", *where(ann, gate.svc.url)))
    listed = [t["id"] for t in records(body, "title")]
    assert set(mine) <= set(listed) and foreign not in listed
    assert listed == sorted(listed, reverse=True)


def test_ticket_show_returns_own_ticket_with_owner_comment(cli, tmp_path, gate):
    # показ своего тикета отдаёт поля и комментарий владельца с его id и без is_admin
    ann, _, ann_uid = fresh_owner(cli, tmp_path, gate, "show_ann")
    title = uniq("show")
    tid = submit(cli, ann, gate.svc, title)
    expect_ok(cli("ticket", "comment", "--id", str(tid), "--body", "need help",
                  *where(ann, gate.svc.url)))
    res = cli("ticket", "show", "--id", str(tid), *where(ann, gate.svc.url))
    ticket = records(expect_ok(res), "title")[0]
    assert (ticket["title"], ticket["body"], ticket["status"]) == (title, "details", "open")
    comments = comments_of(res.body)
    assert [c["body"] for c in comments] == ["need help"]
    assert comments[0]["author"] == ann_uid and not comments[0]["is_admin"]
    assert "closed_by" not in res.out


@pytest.mark.parametrize("sub", ["show", "comment"])
@pytest.mark.parametrize("target", ["foreign", "missing"])
def test_foreign_and_missing_ticket_ids_are_not_found(cli, tmp_path, gate, sub, target):
    # чужой и несуществующий id дают not_found и для показа, и для комментария; записи нет
    bob = signed(cli, tmp_path, "nf_bob", gate.svc.url, BOB)
    ann = signed(cli, tmp_path, "nf_ann", gate.svc.url)
    tid = submit(cli, bob, gate.svc, uniq("bobs")) if target == "foreign" else 999999
    expect_reason(cli(*ticket_argv(sub, tid), *where(ann, gate.svc.url)), "not_found")
    assert comment_count(gate.svc, tid) == 0


def test_comment_on_a_closed_ticket_is_conflict_and_saves_nothing(cli, tmp_path, gate):
    # владелец не пишет в закрытый тикет: причина conflict, комментарий не сохраняется
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "closed_ann")
    boss = signed(cli, tmp_path, "closed_boss", gate.svc.url, BOSS)
    tid = submit(cli, ann, gate.svc, uniq("closed"))
    expect_ok(cli("admin", "ticket-status", "--id", str(tid), "--status", "closed",
                  *where(boss, gate.svc.url)))
    res = cli("ticket", "comment", "--id", str(tid), "--body", "one more",
              *where(ann, gate.svc.url))
    expect_reason(res, "conflict")
    assert comment_count(gate.svc, tid) == 0


@pytest.mark.parametrize(("who", "argv"), [
    pytest.param(LOGIN, ["ticket", "list"], id="ticket-list"),
    pytest.param(BOSS, ["admin", "users"], id="admin-users"),
])
def test_killed_session_is_unauthorized(cli, tmp_path, gate, who, argv):
    # сессия, погашенная на сервере, даёт код шлюза unauthorized как причину
    root = signed(cli, tmp_path, "killed", gate.svc.url, who)
    assert gate.svc.post("/v1/auth/logout", token=session_of(root)).status_code == 200
    expect_reason(cli(*argv, *where(root, gate.svc.url)), "unauthorized")


# админ: чтение

def test_admin_users_lists_each_account_without_password_hashes(cli, tmp_path, gate):
    # список пользователей несёт логины и роли, хэшей паролей в ответе нет
    boss = signed(cli, tmp_path, "users_boss", gate.svc.url, BOSS)
    res = cli("admin", "users", *where(boss, gate.svc.url))
    users = {u["login"]: u for u in records(expect_ok(res), "login")}
    assert {LOGIN, BOB, BOSS} <= set(users)
    assert users[BOSS]["role"] == "admin" and users[LOGIN]["role"] == "user"
    assert "scrypt" not in res.out and "pw_hash" not in res.out


def test_admin_tickets_filter_by_kind_and_status(cli, tmp_path, gate):
    # фильтры kind и status режут список отдельно и вместе, поле фильтра у каждого элемента верное
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "filt_ann")
    boss = signed(cli, tmp_path, "filt_boss", gate.svc.url, BOSS)
    question = submit(cli, ann, gate.svc, uniq("q"), kind="question")
    bug = submit(cli, ann, gate.svc, uniq("bug"))
    expect_ok(cli("admin", "ticket-status", "--id", str(bug), "--status", "closed",
                  *where(boss, gate.svc.url)))

    def listed(*filters: str) -> dict[int, dict]:
        # элементы админского списка по id для заданных фильтров
        body = expect_ok(cli("admin", "tickets", *filters, "--limit", "200",
                             *where(boss, gate.svc.url)))
        return {t["id"]: t for t in records(body, "title")}

    questions = listed("--kind", "question")
    assert question in questions and all(t["kind"] == "question" for t in questions.values())
    closed = listed("--status", "closed")
    assert bug in closed and all(t["status"] == "closed" for t in closed.values())
    open_bugs = listed("--status", "open", "--kind", "bug")
    assert bug not in open_bugs and question not in open_bugs
    assert all(t["status"] == "open" and t["kind"] == "bug" for t in open_bugs.values())


def test_admin_tickets_limit_and_offset_split_without_gaps_or_overlap(cli, tmp_path, gate):
    # limit и offset режут список на страницы: склейка страниц совпадает с началом полного списка
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "page_ann")
    boss = signed(cli, tmp_path, "page_boss", gate.svc.url, BOSS)
    for _ in range(5):
        submit(cli, ann, gate.svc, uniq("page"))

    def page(limit: int, offset: int) -> list[int]:
        # id тикетов на одной странице админского списка
        body = expect_ok(cli("admin", "tickets", "--limit", str(limit),
                             "--offset", str(offset), *where(boss, gate.svc.url)))
        return [t["id"] for t in records(body, "title")]

    full_body = expect_ok(cli("admin", "tickets", "--limit", "200", *where(boss, gate.svc.url)))
    full = [t["id"] for t in records(full_body, "title")]
    pages = page(2, 0) + page(2, 2) + page(2, 4)
    assert len(pages) == 6 and len(set(pages)) == 6
    assert pages == full[:6]


def test_admin_ticket_shows_owner_id_and_comments_of_any_user(cli, tmp_path, gate):
    # админ читает чужой тикет с user_id владельца и его комментариями
    ann, ann_login, ann_uid = fresh_owner(cli, tmp_path, gate, "adm_ann")
    boss = signed(cli, tmp_path, "adm_boss", gate.svc.url, BOSS)
    tid = submit(cli, ann, gate.svc, uniq("adm"))
    expect_ok(cli("ticket", "comment", "--id", str(tid), "--body", "help",
                  *where(ann, gate.svc.url)))
    body = expect_ok(cli("admin", "ticket", "--id", str(tid), *where(boss, gate.svc.url)))
    ticket = records(body, "title")[0]
    assert ticket["user_id"] == ann_uid and ticket["login"] == ann_login
    assert [c["body"] for c in comments_of(body)] == ["help"]


def test_admin_ticket_with_missing_id_is_not_found(cli, tmp_path, gate):
    # несуществующий тикет у админа даёт not_found
    boss = signed(cli, tmp_path, "miss_boss", gate.svc.url, BOSS)
    expect_reason(cli("admin", "ticket", "--id", "999999", *where(boss, gate.svc.url)),
                  "not_found")


# админ: ответы и статусы

def test_admin_reply_reaches_owner_as_support_without_admin_id(cli, tmp_path, gate):
    # ответ админа владелец видит как support с is_admin, id админа в его ответе не попадает
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "reply_ann")
    boss = signed(cli, tmp_path, "reply_boss", gate.svc.url, BOSS)
    tid = submit(cli, ann, gate.svc, uniq("reply"))
    expect_ok(cli("admin", "ticket-comment", "--id", str(tid), "--body", "we see it",
                  *where(boss, gate.svc.url)))
    res = cli("ticket", "show", "--id", str(tid), *where(ann, gate.svc.url))
    comments = comments_of(expect_ok(res))
    assert len(comments) == 1 and comments[0]["author"] == "support"
    assert comments[0]["is_admin"]
    assert gate.boss not in res.out


def test_admin_status_changes_reach_owner_and_closed_by_stays_admin_only(cli, tmp_path, gate):
    # смена статуса видна владельцу, closed_by видит только админ и очищается при переоткрытии
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "status_ann")
    boss = signed(cli, tmp_path, "status_boss", gate.svc.url, BOSS)
    tid = submit(cli, ann, gate.svc, uniq("status"))
    url = gate.svc.url
    expect_ok(cli("admin", "ticket-status", "--id", str(tid), "--status", "in_progress",
                  *where(boss, url)))
    shown = expect_ok(cli("ticket", "show", "--id", str(tid), *where(ann, url)))
    assert records(shown, "title")[0]["status"] == "in_progress"
    expect_ok(cli("admin", "ticket-status", "--id", str(tid), "--status", "closed",
                  *where(boss, url)))
    owner = cli("ticket", "show", "--id", str(tid), *where(ann, url))
    assert records(expect_ok(owner), "title")[0]["status"] == "closed"
    assert "closed_by" not in owner.out
    admin_view = expect_ok(cli("admin", "ticket", "--id", str(tid), *where(boss, url)))
    assert records(admin_view, "title")[0]["closed_by"] == gate.boss
    expect_ok(cli("admin", "ticket-status", "--id", str(tid), "--status", "open",
                  *where(boss, url)))
    reopened = expect_ok(cli("admin", "ticket", "--id", str(tid), *where(boss, url)))
    assert not records(reopened, "title")[0]["closed_by"]


# админ: роли, блокировка, сброс

def test_admin_role_promotes_and_demotes_a_user(cli, tmp_path, gate):
    # роль меняется в базе в обе стороны
    uid = gate.svc.store.create_user("role_cli", PASSWORD)
    boss = signed(cli, tmp_path, "role_boss", gate.svc.url, BOSS)
    for role in ("admin", "user"):
        expect_ok(cli("admin", "role", "--id", uid, "--role", role, *where(boss, gate.svc.url)))
        assert db_rows(gate.svc.db, "SELECT role FROM users WHERE id = ?", uid) == [(role,)]


def test_admin_disable_blocks_login_and_enable_restores_it(cli, tmp_path, gate):
    # блокировка закрывает вход с верным паролем, снятие блокировки возвращает вход
    uid = gate.svc.store.create_user("disable_cli", PASSWORD)
    boss = signed(cli, tmp_path, "dis_boss", gate.svc.url, BOSS)
    expect_ok(cli("admin", "disable", "--id", uid, *where(boss, gate.svc.url)))
    assert db_rows(gate.svc.db, "SELECT disabled FROM users WHERE id = ?", uid) == [(1,)]
    fresh = new_root(tmp_path, "dis_user_root")
    login = cli("account", "login", *where(fresh, gate.svc.url), "--login", "disable_cli",
                "--password-stdin", stdin=PASSWORD + "\n")
    expect_reason(login, "invalid_credentials")
    expect_ok(cli("admin", "disable", "--id", uid, "--enable", *where(boss, gate.svc.url)))
    assert db_rows(gate.svc.db, "SELECT disabled FROM users WHERE id = ?", uid) == [(0,)]
    sign_in(cli, fresh, gate.svc.url, "disable_cli")


def test_admin_cannot_disable_themselves(cli, tmp_path, gate):
    # самоблокировка отказана как forbidden, админ остаётся рабочим
    boss = signed(cli, tmp_path, "self_boss", gate.svc.url, BOSS)
    expect_reason(cli("admin", "disable", "--id", gate.boss, *where(boss, gate.svc.url)),
                  "forbidden")
    expect_ok(cli("admin", "users", *where(boss, gate.svc.url)))


def test_admin_reset_password_temp_is_16_chars_and_stays_out_of_files_and_stderr(
        cli, tmp_path, gate):
    # временный пароль из 16 символов виден в ответе, но не попадает в файлы под корнем и в stderr
    uid = gate.svc.store.create_user("reset_cli", PASSWORD)
    user = signed(cli, tmp_path, "reset_user_root", gate.svc.url, "reset_cli")
    boss = signed(cli, tmp_path, "reset_boss", gate.svc.url, BOSS)
    res = cli("admin", "reset-password", "--id", uid, *where(boss, gate.svc.url))
    temp = expect_ok(res)["temp_password"]
    assert len(temp) == 16
    assert temp not in res.err
    for root in (user, boss):
        for path in root.rglob("*"):
            assert path.is_dir() or temp.encode() not in path.read_bytes(), path.name


def test_admin_reset_kills_the_users_session_and_the_old_password(cli, tmp_path, gate):
    # сброс гасит сессию пользователя: его команды дают unauthorized, старый пароль не входит
    uid = gate.svc.store.create_user("kill_cli", PASSWORD)
    user = signed(cli, tmp_path, "kill_user_root", gate.svc.url, "kill_cli")
    session = session_of(user)
    boss = signed(cli, tmp_path, "kill_boss", gate.svc.url, BOSS)
    expect_ok(cli("admin", "reset-password", "--id", uid, *where(boss, gate.svc.url)))
    expect_reason(cli("ticket", "list", *where(user, gate.svc.url)), "unauthorized")
    assert gate.svc.me(session).status_code == 401
    assert gate.svc.login("kill_cli", PASSWORD).status_code == 401


# обычный пользователь не трогает админку

@pytest.mark.parametrize("name", ADMIN_NAMES)
def test_normal_user_gets_forbidden_on_every_admin_command_and_state_stays(
        cli, tmp_path, gate, name):
    # обычный пользователь получает forbidden на каждой админской команде, база не меняется
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "denied")
    tid = submit(cli, ann, gate.svc, uniq("denied"))
    before = state(gate.svc)
    expect_reason(cli(*admin_argv(name, gate.bob, str(tid)), *where(ann, gate.svc.url)),
                  "forbidden")
    assert state(gate.svc) == before


# безопасность

def test_session_tokens_never_reach_stdout_or_stderr(cli, tmp_path, gate):
    # ни одна команда, успешная или отказная, не печатает сессию ни в stdout, ни в stderr
    url = gate.svc.url
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "leak_ann")
    boss = signed(cli, tmp_path, "leak_boss", url, BOSS)
    tokens = [session_of(ann), session_of(boss)]
    tid = submit(cli, ann, gate.svc, uniq("leak"))
    runs = [
        cli("ticket", "list", *where(ann, url)),
        cli("ticket", "show", "--id", str(tid), *where(ann, url)),
        cli("ticket", "show", "--id", "999999", *where(ann, url)),
        cli("ticket", "comment", "--id", str(tid), "--body", "hi", *where(ann, url)),
        cli("admin", "users", *where(ann, url)),
        cli("admin", "users", *where(boss, url)),
        cli("admin", "tickets", "--limit", "5", *where(boss, url)),
        cli("admin", "ticket", "--id", str(tid), *where(boss, url)),
        cli("admin", "ticket-comment", "--id", str(tid), "--body", "ok", *where(boss, url)),
        cli("admin", "ticket-status", "--id", str(tid), "--status", "in_progress",
            *where(boss, url)),
    ]
    for res in runs:
        for token in tokens:
            assert token not in res.out + res.err


@pytest.mark.parametrize(("who", "argv"), [
    pytest.param(LOGIN, ["ticket", "list"], id="ticket-list"),
    pytest.param(BOSS, ["admin", "users"], id="admin-users"),
    pytest.param(None, ["ticket", "submit", "--kind", "password_reset", "--title", "t",
                        "--body", "b", "--contact", "@x", "--login", LOGIN],
                 id="anonymous-reset"),
])
def test_plain_http_to_a_remote_host_is_insecure_url_unless_insecure_flag(
        cli, tmp_path, monkeypatch, gate, who, argv):
    # чужой http отказывает insecure_url до сети, --insecure пускает запрос до сетевого слоя
    root = new_root(tmp_path, "http")
    if who is not None:
        sign_in(cli, root, gate.svc.url, who)
    calls = block_network(monkeypatch)
    expect_reason(cli(*argv, *where(root, REMOTE)), "insecure_url", code=2)
    assert calls == []
    expect_reason(cli(*argv, *where(root, REMOTE), "--insecure"), "unreachable")
    assert calls


def test_text_with_quotes_newlines_unicode_and_script_survives_submit_and_admin_read(
        cli, tmp_path, gate):
    # кавычки, перевод строки, юникод и script доходят до админа без изменений
    url = gate.svc.url
    title = '<script>alert("x")</script> «ёж» \'q\''
    body_text = 'первая строка\nвторая "кавычки" & <b>'
    contact = "@ann 'tg'"
    comment = '</script><b>x</b> "q"'
    ann, _, _ = fresh_owner(cli, tmp_path, gate, "rt_ann")
    boss = signed(cli, tmp_path, "rt_boss", url, BOSS)
    expect_ok(cli("ticket", "submit", *where(ann, url), "--kind", "bug", "--title", title,
                  "--body", body_text, "--contact", contact))
    tid = ticket_id(gate.svc, title)
    expect_ok(cli("ticket", "comment", "--id", str(tid), "--body", comment, *where(ann, url)))
    owner = records(expect_ok(cli("ticket", "show", "--id", str(tid), *where(ann, url))),
                    "title")[0]
    assert (owner["title"], owner["body"], owner["contact"]) == (title, body_text, contact)
    shown = expect_ok(cli("admin", "ticket", "--id", str(tid), *where(boss, url)))
    ticket = records(shown, "title")[0]
    assert (ticket["title"], ticket["body"], ticket["contact"]) == (title, body_text, contact)
    assert [c["body"] for c in comments_of(shown)] == [comment]


def test_sixth_anonymous_reset_from_one_address_is_rate_limited(cli, tmp_path, make_service):
    # при лимите по умолчанию пять анонимных сбросов с адреса проходят, шестой даёт rate_limited
    svc = make_service()
    root = new_root(tmp_path, "flood")

    def reset(i: int) -> Run:
        # анонимный сброс с уникальным логином на каждый вызов
        return cli("ticket", "submit", *where(root, svc.url), "--kind", "password_reset",
                   "--title", f"reset {i}", "--body", "help", "--contact", "@x",
                   "--login", f"flood_user_{i}")

    for i in range(5):
        expect_ok(reset(i))
    expect_reason(reset(5), "rate_limited")
    assert db_rows(svc.db, "SELECT count(*) FROM tickets")[0][0] == 5


# сквозной сценарий

def test_password_reset_end_to_end_through_the_cli(cli, tmp_path, make_service):
    # анонимный сброс, админ видит тикет открытым, сбрасывает пароль и закрывает, вход временным
    svc = make_service()
    uid = svc.store.create_user("flow_cli", PASSWORD)
    boss_uid = svc.store.create_user("flow_boss", PASSWORD, role="admin")
    title = uniq("lost access")
    anon = new_root(tmp_path, "flow_anon")
    expect_ok(cli("ticket", "submit", *where(anon, svc.url), "--kind", "password_reset",
                  "--title", title, "--body", "cannot log in", "--contact", "@flow_tg",
                  "--login", "flow_cli"))
    boss = signed(cli, tmp_path, "flow_boss_root", svc.url, "flow_boss")
    listed = expect_ok(cli("admin", "tickets", "--status", "open", "--kind", "password_reset",
                           "--limit", "200", *where(boss, svc.url)))
    mine = [t for t in records(listed, "title") if t["title"] == title]
    assert len(mine) == 1 and mine[0]["user_id"] == uid and mine[0]["contact"] == "@flow_tg"
    tid = str(mine[0]["id"])
    temp = expect_ok(cli("admin", "reset-password", "--id", uid,
                         *where(boss, svc.url)))["temp_password"]
    assert len(temp) == 16
    expect_ok(cli("admin", "ticket-status", "--id", tid, "--status", "closed",
                  *where(boss, svc.url)))
    closed = records(expect_ok(cli("admin", "ticket", "--id", tid, *where(boss, svc.url))),
                     "title")[0]
    assert closed["status"] == "closed" and closed["closed_by"] == boss_uid
    fresh = new_root(tmp_path, "flow_user_root")
    body = expect_ok(cli("account", "login", *where(fresh, svc.url), "--login", "flow_cli",
                         "--password-stdin", stdin=temp + "\n"))
    assert body["must_change_password"] is True
