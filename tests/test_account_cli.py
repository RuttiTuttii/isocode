"""harness account: register, login, logout, whoami и password против реального шлюза.

шлюз и фейковый апстрим берутся из test_accounts, контракт из docs/ACCOUNTS.md и API_CONTRACT.md.
тесты проверяют поведение по спецификации, реализацию cli они не читают.
"""

from __future__ import annotations

import io
import json
import logging
import os
import socket
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from harness.cli import main
from harness.config import load_config, read_secrets, secrets_path

# фикстуры шлюза и хелперы берутся из test_accounts, сам тот файл не меняем
from test_accounts import (  # noqa: F401
    Service,
    admin_reset,
    admin_session,
    leaves,
    make_service,
    svc,
    upstream,
)

LOGIN = "ann_cli"  # логин тестов cli, в test_accounts свой
PASSWORD = "correct-horse-42"  # проходит политику: 16 символов, не логин и не частый пароль
NEW = "brand-new-pass-55"  # пароль после смены
WRONG = "wrong-password-77"  # неверный пароль для проверки отказов
UNICODE_OLD = "Пароль с пробелами 42 ё"  # пробелы внутри и кириллица
UNICODE_NEW = "Новый пароль с пробелами 55 ё"  # то же для смены пароля
SPACED = "  spaced pass 42  "  # пробелы по краям: из stdin снимается только перевод строки
DEAD_URL = "http://127.0.0.1:9"  # порт без слушателя, соединение отвергается сразу


@dataclass
class Run:
    # итог одного вызова cli: код выхода и тексты stdout и stderr
    code: int
    out: str
    err: str

    @property
    def body(self) -> dict:
        # stdout по контракту ровно один json-объект, без строк лога
        return json.loads(self.out)


def where(project: Path, url: str) -> list[str]:
    # общие флаги: каталог проекта и адрес шлюза
    return ["--root", str(project), "--url", url]


def auth(run, sub: str, project: Path, url: str, password: str, login: str = LOGIN) -> Run:
    # register или login с паролем в stdin: одна строка, перевод строки снимает cli
    return run("account", sub, *where(project, url), "--login", login,
               "--password-stdin", stdin=password + "\n")


def expect_ok(res: Run) -> dict:
    # успех: код 0 и ok true
    assert res.code == 0, f"exit {res.code}, reason {res.body.get('reason')!r}"
    assert res.body["ok"] is True
    return res.body


def expect_failure(res: Run, reason: str, code: int = 1) -> dict:
    # неуспех: ok false, текст ошибки и причина, равная коду шлюза; код 1 у сбоев, 2 у отказов
    body = res.body
    assert res.code == code and body["ok"] is False and body["error"]
    assert body["reason"] == reason, f"reason {body.get('reason')!r}, want {reason!r}"
    return body


def provider(project: Path, name: str):
    # провайдер из config.yaml, ключ уже подставлен из секретов проекта
    return {p.name: p for p in load_config(project / "config.yaml").providers}.get(name)


def gateway_token(srv: Service) -> str:
    # шлюзовой токен пользователя: вход отдаёт тот же токен, он выводится от user_id
    return srv.login(LOGIN, PASSWORD).json()["gateway_token"]


def block_network(monkeypatch) -> list[tuple]:
    # резолвер подменён: любая попытка открыть соединение записывается и падает
    calls: list[tuple] = []

    def refuse(*args: object, **_kwargs: object) -> None:
        calls.append(args)
        raise OSError("network is blocked in tests")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    return calls


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    # домашний каталог и ~/.harness уходят во временную папку, настоящий дом не трогаем
    (tmp_path / "user").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "home"))


@pytest.fixture()
def project(tmp_path):
    # проект с config.yaml и базой, как в test_guest
    root = tmp_path / "proj"
    root.mkdir()
    assert main(["init", "--root", str(root)]) == 0
    return root


@pytest.fixture()
def run(monkeypatch, capsys):
    # вызов cli с --json; stdin подменяется текстом, из него читает --password-stdin
    def call(*argv: str, stdin: str = "") -> Run:
        # TextIOWrapper отдаёт и readline, и buffer, так что чтение работает любым способом
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin.encode()), "utf-8"))
        code = main([*argv, "--json"])
        captured = capsys.readouterr()
        return Run(code, captured.out, captured.err)

    return call


# регистрация

def test_register_json_has_login_role_and_flag_but_no_tokens(svc, project, run):
    # успешный json несёт логин, роль и флаг, а сессия и шлюзовой токен в stdout не попадают
    res = auth(run, "register", project, svc.url, PASSWORD)
    body = expect_ok(res)
    assert body["login"] == LOGIN and body["role"] == "user"
    assert body["must_change_password"] is False
    assert read_secrets(project)["ISOCODE_SESSION"] not in res.out
    assert gateway_token(svc) not in res.out


def test_register_stores_session_under_isocode_session_with_mode_0600(svc, project, run):
    # сессия лежит в секретах под ISOCODE_SESSION, файл секретов с правами 0600, сессия рабочая
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    session = read_secrets(project)["ISOCODE_SESSION"]
    assert session.startswith("isu_")
    if os.name != "nt":  # у windows нет posix-прав, файл наследует ACL профиля
        assert stat.S_IMODE(secrets_path(project).stat().st_mode) == 0o600
    assert svc.me(session).status_code == 200


def test_register_saves_gateway_token_as_isocode_cloud_provider(svc, project, run):
    # шлюзовой токен сохранён секретом, провайдер isocode-cloud активен и держит тот же токен
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    token = gateway_token(svc)
    mine = provider(project, "isocode-cloud")
    assert token.startswith("isc_") and token in read_secrets(project).values()
    assert mine.is_active and mine.api_key == token


def test_register_after_guest_login_activates_cloud_and_guest_still_works(svc, project, run):
    # после регистрации провайдер isocode-cloud активен, а гостевой вход по-прежнему проходит
    expect_ok(run("guest", "login", *where(project, svc.url)))
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    assert provider(project, "isocode-cloud").is_active
    expect_ok(run("guest", "login", *where(project, svc.url)))


def test_register_twice_with_same_login_fails_login_taken(svc, project, run):
    # повторная регистрация занятого логина даёт причину login_taken
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    expect_failure(auth(run, "register", project, svc.url, "another-pass-12"), "login_taken")


def test_register_with_short_password_fails_weak_password_and_saves_nothing(svc, project, run):
    # девять символов дают weak_password, и локальная сессия не записывается
    expect_failure(auth(run, "register", project, svc.url, "abcdEFGH1"), "weak_password")
    assert "ISOCODE_SESSION" not in read_secrets(project)


@pytest.mark.parametrize("login", ["ab", "ann smith"])
def test_bad_login_format_fails_bad_login(svc, project, run, login):
    # логин вне формата [a-z0-9][a-z0-9_.-]{2,31} отклоняется кодом bad_login
    expect_failure(auth(run, "register", project, svc.url, PASSWORD, login), "bad_login")


def test_third_register_from_one_address_fails_rate_limited(make_service, project, run):
    # при signups_per_ip_day=2 третья регистрация с этого адреса получает rate_limited
    gate = make_service(signups_per_ip_day=2)
    expect_ok(auth(run, "register", project, gate.url, PASSWORD, "first_cli"))
    expect_ok(auth(run, "register", project, gate.url, PASSWORD, "second_cli"))
    third = auth(run, "register", project, gate.url, PASSWORD, "third_cli")
    expect_failure(third, "rate_limited")


def test_password_with_spaces_and_non_ascii_survives_register_and_change(svc, project, run):
    # пароль с пробелами и кириллицей доходит до шлюза без искажений при регистрации и смене
    expect_ok(auth(run, "register", project, svc.url, UNICODE_OLD))
    assert svc.login(LOGIN, UNICODE_OLD).status_code == 200
    expect_ok(run("account", "password", *where(project, svc.url), "--password-stdin",
                  stdin=f"{UNICODE_OLD}\n{UNICODE_NEW}\n"))
    assert svc.login(LOGIN, UNICODE_NEW).status_code == 200
    assert svc.login(LOGIN, UNICODE_OLD).status_code == 401


def test_only_the_trailing_newline_is_stripped_from_stdin(svc, project, run):
    # из stdin снимается только перевод строки: пробелы по краям пароля остаются
    expect_ok(auth(run, "register", project, svc.url, SPACED))
    assert svc.login(LOGIN, SPACED).status_code == 200
    assert svc.login(LOGIN, SPACED.strip()).status_code == 401


# вход

def test_login_saves_session_and_gateway_provider_for_existing_user(svc, project, run):
    # вход существующего пользователя сохраняет сессию и провайдер так же, как регистрация
    svc.store.create_user(LOGIN, PASSWORD)
    body = expect_ok(auth(run, "login", project, svc.url, PASSWORD))
    assert body["login"] == LOGIN and body["role"] == "user"
    assert body["must_change_password"] is False
    assert svc.me(read_secrets(project)["ISOCODE_SESSION"]).status_code == 200
    mine = provider(project, "isocode-cloud")
    assert mine.is_active and mine.api_key == gateway_token(svc)


def test_login_with_temp_password_after_admin_reset_reports_must_change(svc, project, run):
    # вход с временным паролем после сброса отдаёт must_change_password true и сохраняет сессию
    uid = svc.store.create_user(LOGIN, PASSWORD)
    _, admin = admin_session(svc)
    temp = admin_reset(svc, admin, uid)
    body = expect_ok(auth(run, "login", project, svc.url, temp))
    assert body["must_change_password"] is True
    session = read_secrets(project)["ISOCODE_SESSION"]
    assert svc.me(session).json()["must_change_password"] is True


@pytest.mark.parametrize(("login", "password"), [(LOGIN, WRONG), ("nobody_cli", PASSWORD)],
                         ids=["wrong-password", "unknown-login"])
def test_wrong_password_and_unknown_login_both_fail_invalid_credentials(
        svc, project, run, login, password):
    # неверный пароль и неизвестный логин дают одну причину и не сохраняют сессию
    svc.store.create_user(LOGIN, PASSWORD)
    expect_failure(auth(run, "login", project, svc.url, password, login), "invalid_credentials")
    assert "ISOCODE_SESSION" not in read_secrets(project)


def test_five_wrong_logins_lock_the_pair_and_cli_reports_locked_with_retry_after(
        svc, project, run):
    # после пяти неудач пара закрыта: cli получает locked с retry_after, верный пароль тоже
    svc.store.create_user(LOGIN, PASSWORD)
    for _ in range(5):
        assert svc.login(LOGIN, WRONG).status_code == 401
    body = expect_failure(auth(run, "login", project, svc.url, WRONG), "locked")
    assert 0 < body["retry_after"] <= 900
    expect_failure(auth(run, "login", project, svc.url, PASSWORD), "locked")


# выход

def test_logout_ends_server_session_and_deletes_only_the_local_session(svc, project, run):
    # выход гасит сессию на сервере и удаляет только ISOCODE_SESSION, токен и провайдер остаются
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    session = read_secrets(project)["ISOCODE_SESSION"]
    token = gateway_token(svc)
    expect_ok(run("account", "logout", *where(project, svc.url)))
    assert svc.me(session).status_code == 401
    assert "ISOCODE_SESSION" not in read_secrets(project)
    assert token in read_secrets(project).values()
    assert provider(project, "isocode-cloud").api_key == token


def test_logout_with_server_down_deletes_local_session_and_warns(svc, project, run):
    # шлюз недоступен: локальная сессия всё равно удаляется, ответ ok с полем warning
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    token = gateway_token(svc)
    body = expect_ok(run("account", "logout", *where(project, DEAD_URL)))
    assert body["warning"]
    assert "ISOCODE_SESSION" not in read_secrets(project)
    assert token in read_secrets(project).values()


def test_logout_with_session_already_dead_deletes_local_session_and_warns(svc, project, run):
    # сессия уже погашена на сервере: выход всё равно ok с warning и удаляет локальный ключ
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    session = read_secrets(project)["ISOCODE_SESSION"]
    assert svc.post("/v1/auth/logout", token=session).status_code == 200
    body = expect_ok(run("account", "logout", *where(project, svc.url)))
    assert body["warning"]
    assert "ISOCODE_SESSION" not in read_secrets(project)


# кто я

def test_whoami_reports_login_role_flag_and_default_quota(svc, project, run):
    # whoami отдаёт логин, роль, флаг смены пароля и квоту user по умолчанию
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    body = expect_ok(run("account", "whoami", *where(project, svc.url)))
    assert body["login"] == LOGIN and body["role"] == "user"
    assert body["must_change_password"] is False
    assert 2_000_000 in leaves(body["quota"]) and 500_000 in leaves(body["quota"])


def test_whoami_for_must_change_session_works_and_reports_the_flag(svc, project, run):
    # сессия со сменой пароля может вызвать whoami, и тот показывает must_change_password true
    uid = svc.store.create_user(LOGIN, PASSWORD)
    _, admin = admin_session(svc)
    temp = admin_reset(svc, admin, uid)
    expect_ok(auth(run, "login", project, svc.url, temp))
    body = expect_ok(run("account", "whoami", *where(project, svc.url)))
    assert body["must_change_password"] is True


def test_whoami_without_saved_session_fails_no_session(svc, project, run):
    # без сохранённой сессии whoami отвечает причиной no_session
    expect_failure(run("account", "whoami", *where(project, svc.url)), "no_session", code=2)


def test_whoami_with_session_dead_on_server_fails_unauthorized(svc, project, run):
    # сессия, погашенная на сервере, даёт код шлюза unauthorized как причину
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    session = read_secrets(project)["ISOCODE_SESSION"]
    assert svc.post("/v1/auth/logout", token=session).status_code == 200
    expect_failure(run("account", "whoami", *where(project, svc.url)), "unauthorized")


# смена пароля

def test_password_reads_old_then_new_from_stdin_and_keeps_our_session(svc, project, run):
    # по строкам stdin читаются старый и новый пароль: старый перестаёт входить, наша сессия жива
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    session = read_secrets(project)["ISOCODE_SESSION"]
    expect_ok(run("account", "password", *where(project, svc.url), "--password-stdin",
                  stdin=f"{PASSWORD}\n{NEW}\n"))
    assert svc.login(LOGIN, PASSWORD).status_code == 401
    assert svc.login(LOGIN, NEW).status_code == 200
    assert svc.me(session).status_code == 200


def test_wrong_old_password_fails_invalid_credentials_and_changes_nothing(svc, project, run):
    # неверный старый пароль даёт invalid_credentials, пароль остаётся прежним
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    res = run("account", "password", *where(project, svc.url), "--password-stdin",
              stdin=f"{WRONG}\n{NEW}\n")
    expect_failure(res, "invalid_credentials")
    assert svc.login(LOGIN, PASSWORD).status_code == 200
    assert svc.login(LOGIN, NEW).status_code == 401


def test_weak_new_password_fails_weak_password_and_changes_nothing(svc, project, run):
    # слабый новый пароль даёт weak_password, старый пароль продолжает работать
    expect_ok(auth(run, "register", project, svc.url, PASSWORD))
    res = run("account", "password", *where(project, svc.url), "--password-stdin",
              stdin=f"{PASSWORD}\nabcdEFGH1\n")
    expect_failure(res, "weak_password")
    assert svc.login(LOGIN, PASSWORD).status_code == 200


# безопасность

@pytest.mark.parametrize(("sub", "tail"), [
    pytest.param("register", ["--login", LOGIN, "--password", PASSWORD], id="register-space"),
    pytest.param("register", ["--login", LOGIN, f"--password={PASSWORD}"], id="register-equals"),
    pytest.param("login", ["--login", LOGIN, "--password", PASSWORD], id="login-space"),
    pytest.param("password", ["--password", PASSWORD], id="password-space"),
])
def test_password_flag_is_refused_by_argparse_and_never_echoed(project, capsys, sub, tail):
    # флаг --password отвергает argparse через SystemExit, и пароль не попадает в вывод
    with pytest.raises(SystemExit) as exc:
        main(["account", sub, *where(project, DEAD_URL), *tail])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert "invalid choice" not in captured.err  # отказ именно из-за флага, команда распознана
    assert PASSWORD not in captured.out + captured.err


def test_password_never_reaches_stdout_stderr_log_or_any_file(svc, project, run, caplog):
    # пароли не попадают ни в stdout, ни в stderr, ни в журнал, ни в один файл под tmp-корнем
    caplog.set_level(logging.DEBUG)
    register = auth(run, "register", project, svc.url, PASSWORD)
    wrong = auth(run, "login", project, svc.url, WRONG)
    change = run("account", "password", *where(project, svc.url), "--password-stdin",
                 stdin=f"{PASSWORD}\n{NEW}\n")
    again = auth(run, "login", project, svc.url, NEW)
    expect_ok(register)
    expect_failure(wrong, "invalid_credentials")
    expect_ok(change)
    expect_ok(again)
    seen = "".join(res.out + res.err for res in (register, wrong, change, again)) + caplog.text
    for secret in (PASSWORD, WRONG, NEW):
        assert secret not in seen
        # tmp_path это проект, домашний каталог и база шлюза: пароля в файлах быть не должно
        for path in project.parent.rglob("*"):
            assert path.is_dir() or secret.encode() not in path.read_bytes(), path.name


@pytest.mark.parametrize("sub", ["register", "login"])
def test_plain_http_to_remote_host_fails_insecure_url_before_network(
        project, run, monkeypatch, sub):
    # http на чужой хост отказывает раньше сети: резолвер не вызван, причина insecure_url
    calls = block_network(monkeypatch)
    res = auth(run, sub, project, "http://gateway.invalid:9", PASSWORD)
    expect_failure(res, "insecure_url", code=2)
    assert calls == []


def test_insecure_flag_lets_plain_http_reach_the_network_layer(project, run, monkeypatch):
    # --insecure снимает отказ: запрос доходит до сетевого слоя и падает там как unreachable
    calls = block_network(monkeypatch)
    res = run("account", "register", "--root", str(project), "--url", "http://gateway.invalid:9",
              "--insecure", "--login", LOGIN, "--password-stdin", stdin=PASSWORD + "\n")
    expect_failure(res, "unreachable")
    assert calls


@pytest.mark.parametrize("sub", ["register", "login"])
def test_unreachable_gateway_reports_reason_without_url_credentials_or_password(
        project, run, sub):
    # сетевая ошибка даёт unreachable, в выводе нет логина и пароля из url и пароля аккаунта
    res = auth(run, sub, project, "http://gateuser:gatepass@127.0.0.1:9", PASSWORD)
    expect_failure(res, "unreachable")
    for secret in ("gateuser", "gatepass", PASSWORD):
        assert secret not in res.out + res.err
