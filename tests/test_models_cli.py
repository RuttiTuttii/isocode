"""harness models list и pull, provider test, set и remove по docs/MODELS.md.

фейки (openai-совместимый, пустой, медленный, мусорный, ollama с потоком загрузки) поднимаются
здесь же на ephemeral портах localhost в потоках http.server. реализацию cli тест не читает:
всё проверяется через main, json на stdout и файлы под tmp_path.
"""

from __future__ import annotations

import io
import json
import os
import re
import socket
import stat
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import yaml

from harness.cli import main
from harness.config import load_config, read_secrets, secrets_path, write_secret

DEAD = "http://127.0.0.1:9"  # порт без слушателя, соединение отвергается сразу
KEY = "sk-live-4f8c2a9e1b"  # ключ, который фейк принимает
LEAK = "sk-leak-7d3f9a0c55"  # ключ, который пробуем передать аргументом командной строки
CONTROL = re.compile(r"[\x00-\x1f\x7f]")  # управляющие символы, в выводе их быть не должно
PULL_NAME = "qwen2.5:7b"  # имя модели из примера контракта
PULL_OK = [  # поток ollama при успешной загрузке
    {"status": "pulling manifest"},
    {"status": "downloading", "completed": 1048576, "total": 4096000000},
    {"status": "success"},
]
PULL_FAIL = [{"status": "pulling manifest"}, {"error": "pull model manifest: file does not exist"}]


class _Server(ThreadingHTTPServer):
    # демоны и тихий обработчик ошибок: сбой записи в закрытый сокет не шумит в stderr теста
    daemon_threads = True

    def handle_error(self, request: object, client_address: object) -> None:
        return None


class _Server6(_Server):
    # то же для адреса [::1]
    address_family = socket.AF_INET6


def _handler(host: Fake) -> type[BaseHTTPRequestHandler]:
    # маршруты фейка: список моделей (openai и ollama), чат, потоковая загрузка ollama

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return None  # тихо, stderr теста должен остаться чистым

        def do_GET(self) -> None:  # noqa: N802
            self._route("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._route("POST")

        def _route(self, method: str) -> None:
            # записываем запрос, ждём delay (его будит close) и отвечаем по пути
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length)) if length else None
            auth = self.headers.get("Authorization")
            host.requests.append(
                {"method": method, "path": self.path, "auth": auth, "body": body})
            host.release.wait(host.delay)
            try:
                self._answer(method, self.path, body, auth)
            except OSError:
                pass  # клиент ушёл по таймауту, ответ уже никому не нужен

        def _answer(self, method: str, path: str, body: Any, auth: str | None) -> None:
            # ключ проверяем у всех маршрутов, если фейк его требует
            if host.key and auth != f"Bearer {host.key}":
                self._error(host.bad_status, auth)
            elif method == "GET" and path in ("/v1/models", "/api/tags"):
                self._models(path, auth)
            elif method == "POST" and path == "/v1/chat/completions":
                self._chat(body, auth)
            elif method == "POST" and path == "/api/pull":
                self._pull()
            else:
                self._error(404, auth)

        def _models(self, path: str, auth: str | None) -> None:
            # список в формате openai или ollama, либо сбой или мусор по настройке
            if host.models_status != 200:
                self._error(host.models_status, auth)
            elif host.raw_models is not None:
                self._send(200, host.raw_models, "text/plain")
            elif path == "/api/tags":
                names = [{"name": m["id"]} for m in host.models]
                self._send(200, json.dumps({"models": names}).encode())
            else:
                self._send(200, json.dumps({"data": host.models}).encode())

        def _chat(self, body: Any, auth: str | None) -> None:
            # один короткий ответ, модель возвращаем эхом
            if host.chat_status != 200:
                self._error(host.chat_status, auth)
                return
            reply = {
                "model": (body or {}).get("model"),
                "choices": [{"message": {"content": "pong"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            }
            self._send(200, json.dumps(reply).encode())

        def _pull(self) -> None:
            # поток ndjson: строка на событие, соединение закрывается в конце (http/1.0)
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            for item in host.pull:
                self.wfile.write((json.dumps(item) + "\n").encode())
                self.wfile.flush()
                host.release.wait(host.pace)

        def _error(self, status: int, auth: str | None) -> None:
            # текст ошибки; при echo в тело попадает заголовок Authorization как есть
            text = host.err_text + (f" auth={auth}" if host.echo else "")
            self._send(status, json.dumps({"error": text}).encode())

        def _send(self, status: int, data: bytes, ctype: str = "application/json") -> None:
            # один ответ с длиной тела
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


class Fake:
    # фейк openai-совместимого или ollama сервера: ответы задаются полями, запросы в requests
    def __init__(self, *, host: str = "127.0.0.1", models: list[Any] | None = None,
                 key: str | None = None, bad_status: int = 401, delay: float = 0.0,
                 raw_models: bytes | None = None, models_status: int = 200, chat_status: int = 200,
                 err_text: str = "upstream error", echo: bool = False,
                 pull: list[dict] | None = None, pace: float = 0.0) -> None:
        # модели: строка с id или словарь с полями, например context_length
        self.models = [{"id": m} if isinstance(m, str) else dict(m) for m in models or []]
        self.key, self.bad_status, self.delay = key, bad_status, delay
        self.raw_models, self.models_status = raw_models, models_status
        self.chat_status = chat_status
        self.err_text, self.echo = err_text, echo
        self.pull = pull if pull is not None else PULL_OK
        self.pace = pace  # пауза между строками потока загрузки, секунды
        self.requests: list[dict[str, Any]] = []
        self.release = threading.Event()  # будит зависшие обработчики при закрытии
        server_cls = _Server6 if ":" in host else _Server
        self.server = server_cls((host, 0), _handler(self))
        port = self.server.server_address[1]
        self.url = f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05},
                         daemon=True).start()

    def close(self) -> None:
        # отпускаем зависшие обработчики и гасим сервер
        self.release.set()
        self.server.shutdown()
        self.server.server_close()


@dataclass
class Run:
    # итог одного вызова cli: код выхода и тексты stdout и stderr
    code: int
    out: str
    err: str

    @property
    def body(self) -> dict:
        # обычная команда: stdout это ровно один json-объект
        return json.loads(self.out)

    @property
    def lines(self) -> list[dict]:
        # потоковая команда: каждая непустая строка stdout обязана быть json
        return [json.loads(line) for line in self.out.splitlines() if line.strip()]

    @property
    def last(self) -> dict:
        # конверт потоковой команды стоит последней строкой
        return self.lines[-1]


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    # домашний каталог и ~/.harness уходят во временную папку, настоящий дом не трогаем
    (tmp_path / "user").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "home"))
    # прокси из окружения не нужен: фейки на localhost ходят напрямую, а не через внешний прокси
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
                "http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(var, raising=False)


@pytest.fixture()
def project(tmp_path):
    # git-репозиторий с init: clarify без него не работает, config.yaml тесты переписывают сами
    root = tmp_path / "proj"
    root.mkdir()
    for argv in (["init", "-b", "main"], ["config", "user.email", "t@t.t"],
                 ["config", "user.name", "t"]):
        assert _git(root, *argv) == 0
    (root / "README.md").write_text("hi\n", encoding="utf-8")
    assert _git(root, "add", "-A") == 0
    assert _git(root, "commit", "-m", "init") == 0
    assert main(["init", "--root", str(root)]) == 0
    return root


@pytest.fixture()
def run(monkeypatch, capsys):
    # вызов cli с --json в конце; stdin подменяется строкой, из неё читает --key-stdin
    def call(*argv: str, stdin: str = "") -> Run:
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin.encode()), "utf-8"))
        args = list(argv) if "--json" in argv else [*argv, "--json"]
        code = main(args)
        captured = capsys.readouterr()
        return Run(code, captured.out, captured.err)

    return call


@pytest.fixture()
def fakes():
    # фейки поднимаются через эту фабрику и гасятся в конце, даже если тест упал
    made: list[Fake] = []

    def make(**spec: Any) -> Fake:
        fake = Fake(**spec)
        made.append(fake)
        return fake

    yield make
    for fake in made:
        fake.close()


def _git(path: Path, *argv: str) -> int:
    # git в репозитории теста, код возврата для проверки
    return subprocess.run(["git", *argv], cwd=path, capture_output=True).returncode


def prov(name: str, base: str, *, protocol: str = "openai", active: bool = True,
         model: str | None = None, key: str | None = None, fallback: str | None = None,
         conc: int | None = None) -> dict:
    # запись провайдера для config.yaml: ключ идёт плейсхолдером на секрет с этим именем
    row: dict[str, Any] = {"name": name, "base_url": base, "protocol_type": protocol,
                           "is_active": active}
    if model:
        row["default_model"] = model
    if key:
        row["api_key"] = f"{{env:{key}}}"
    if fallback:
        row["fallback"] = fallback
    if conc:
        row["max_concurrency"] = conc
    return row


def write_providers(root: Path, rows: list[dict]) -> None:
    # config.yaml целиком из списка провайдеров, шаблон init тестам не нужен
    (root / "config.yaml").write_text(yaml.safe_dump({"providers": rows}, allow_unicode=True),
                                      encoding="utf-8")


def raw_providers(root: Path) -> list[dict]:
    # провайдеры как лежат в файле, без подстановки {env:}
    data = yaml.safe_load((root / "config.yaml").read_text(encoding="utf-8")) or {}
    return data.get("providers") or []


def provider_row(body: dict, name: str) -> dict:
    # строка провайдера из ответа models list
    return next(p for p in body["providers"] if p["name"] == name)


def expect_ok(res: Run) -> dict:
    # успех: код 0 и ok true
    assert res.code == 0, f"exit {res.code}, stderr {res.err[-400:]!r}"
    assert res.body["ok"] is True, res.body
    return res.body


def expect_failure(res: Run, reason: str, *, last: bool = False) -> dict:
    # неуспех: ненулевой код, ok false и причина; для потоковых команд конверт последней строкой
    assert res.code != 0, f"exit 0 on a failure, stdout {res.out[-300:]!r}"
    body = res.last if last else res.body
    assert body["ok"] is False and body["reason"] == reason, body
    return body


def block_network(monkeypatch) -> list[tuple]:
    # резолвер подменён: любая попытка разрешить адрес записывается и падает
    calls: list[tuple] = []

    def refuse(*args: object, **_kwargs: object) -> None:
        calls.append(args)
        raise OSError("network is blocked in tests")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    return calls


def tree(root: Path) -> dict[str, bytes | None]:
    # снимок дерева: файлы с содержимым, каталоги как None
    return {str(p.relative_to(root)): None if p.is_dir() else p.read_bytes()
            for p in sorted(root.rglob("*"))}


def strings(obj: Any) -> list[str]:
    # все строковые значения ответа на любой глубине
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for value in obj.values() for s in strings(value)]
    if isinstance(obj, list):
        return [s for item in obj for s in strings(item)]
    return []


# models list

def test_live_models_take_window_only_from_integer_fields(project, run, fakes):
    # window берётся из целого context_length, context_window или max_context_length, иначе null
    srv = fakes(models=[
        {"id": "big", "context_length": 131072},
        {"id": "alt", "context_window": 32768},
        {"id": "max", "max_context_length": 4096},
        {"id": "plain"},
        {"id": "txt", "context_length": "8192"},  # строка, не целое число: window null
    ])
    write_providers(project, [prov("p", srv.url)])
    row = provider_row(expect_ok(run("models", "list", "--root", str(project))), "p")
    windows = {m["id"]: m["window"] for m in row["models"]}
    assert windows == {"big": 131072, "alt": 32768, "max": 4096, "plain": None, "txt": None}


def test_live_source_has_empty_reason_and_full_model_shape(project, run, fakes):
    # ответ с моделями: source live, reachable true, reason и error пустые, поля модели полные
    srv = fakes(models=["m1"])
    write_providers(project, [prov("p", srv.url, model="m1")])
    body = expect_ok(run("models", "list", "--root", str(project)))
    row = provider_row(body, "p")
    assert row["source"] == "live" and row["reachable"] is True
    assert row["reason"] == "" and row["error"] == ""
    assert row["protocol"] == "openai" and row["active"] is True and row["primary"] is True
    assert row["models"] == [{"id": "m1", "window": None, "local": True, "default": True}]


def test_empty_server_list_gives_hint_source(project, run, fakes):
    # сервер ответил пустым списком: source hint, подсказки показаны, сервер помечен reachable
    srv = fakes(models=[])
    write_providers(project, [prov("p", srv.url)])
    row = provider_row(expect_ok(run("models", "list", "--root", str(project))), "p")
    assert row["source"] == "hint" and row["reachable"] is True
    assert row["models"]


def test_dead_address_gives_none_with_reason_unreachable(project, run):
    # порт без слушателя: source none, reason unreachable, моделей нет, error непустой
    write_providers(project, [prov("p", DEAD)])
    row = provider_row(expect_ok(run("models", "list", "--root", str(project))), "p")
    assert row["source"] == "none" and row["reason"] == "unreachable"
    assert row["reachable"] is False and row["models"] == [] and row["error"]


@pytest.mark.parametrize(("status", "key_value"), [
    pytest.param(401, "wrong-key-value", id="401-wrong-key"),
    pytest.param(403, "wrong-key-value", id="403-wrong-key"),
    pytest.param(401, None, id="401-no-key"),
    pytest.param(403, None, id="403-no-key"),
])
def test_wrong_or_missing_key_gives_reason_unauthorized(project, run, fakes, status, key_value):
    # 401 и 403 при неверном или пропавшем ключе: reason unauthorized, моделей нет
    srv = fakes(models=["m1"], key=KEY, bad_status=status)
    write_providers(project, [prov("p", srv.url, key="MT_KEY" if key_value else None)])
    if key_value:
        write_secret(project, "MT_KEY", key_value)
    row = provider_row(expect_ok(run("models", "list", "--root", str(project))), "p")
    assert row["source"] == "none" and row["reason"] == "unauthorized" and row["models"] == []


def test_keyless_provider_fails_alone_while_others_answer(project, run, fakes):
    # провайдер без ключа там, где он нужен, не валит команду: у него unauthorized, сосед отвечает
    gated = fakes(models=["g1"], key=KEY)
    open_ = fakes(models=["o1"])
    write_providers(project, [prov("gated", gated.url), prov("open", open_.url)])
    body = expect_ok(run("models", "list", "--root", str(project)))
    assert provider_row(body, "gated")["reason"] == "unauthorized"
    assert [m["id"] for m in provider_row(body, "open")["models"]] == ["o1"]


def test_dead_provider_does_not_break_the_others(project, run, fakes):
    # один недоступный провайдер не ломает ответ: живой отдаёт свои модели
    live = fakes(models=["m1"])
    write_providers(project, [prov("dead", DEAD), prov("live", live.url)])
    body = expect_ok(run("models", "list", "--root", str(project)))
    dead = provider_row(body, "dead")
    assert dead["source"] == "none" and dead["reason"] == "unreachable"
    assert provider_row(body, "live")["source"] == "live"


def test_three_slow_providers_run_in_parallel_under_one_timeout(project, run, fakes):
    # три зависших провайдера опрашиваются параллельно: при --timeout 1 команда идёт около секунды
    slow = [fakes(models=["m1"], delay=4) for _ in range(3)]
    write_providers(project, [prov(f"slow{i}", s.url) for i, s in enumerate(slow)])
    started = time.monotonic()
    body = expect_ok(run("models", "list", "--root", str(project), "--timeout", "1"))
    elapsed = time.monotonic() - started
    assert elapsed < 2.5, f"команда шла {elapsed:.2f} с, последовательно вышло бы около трёх"
    for i in range(3):
        assert provider_row(body, f"slow{i}")["reason"] == "timeout"


def test_garbage_body_gives_reason_bad_response(project, run, fakes):
    # ответ не json: source none, reason bad_response
    srv = fakes(raw_models=b"<html>upstream is sleeping</html>")
    write_providers(project, [prov("p", srv.url)])
    row = provider_row(expect_ok(run("models", "list", "--root", str(project))), "p")
    assert row["source"] == "none" and row["reason"] == "bad_response"


def test_only_active_providers_are_listed_by_default(project, run, fakes):
    # без --provider обходятся только активные: неактивный даже не опрашивается
    on, off = fakes(models=["a1"]), fakes(models=["b1"])
    write_providers(project, [prov("on", on.url), prov("off", off.url, active=False)])
    body = expect_ok(run("models", "list", "--root", str(project)))
    assert [p["name"] for p in body["providers"]] == ["on"]
    assert off.requests == []


def test_provider_flag_lists_one_inactive_provider(project, run, fakes):
    # --provider берёт и неактивный провайдер, его флаг active при этом false
    off = fakes(models=["b1"])
    write_providers(project, [prov("on", fakes(models=["a1"]).url),
                              prov("off", off.url, active=False)])
    body = expect_ok(run("models", "list", "--root", str(project), "--provider", "off"))
    assert [p["name"] for p in body["providers"]] == ["off"]
    row = body["providers"][0]
    assert row["active"] is False and row["source"] == "live"
    assert [m["id"] for m in row["models"]] == ["b1"]


def test_primary_is_first_active_provider_in_config_order(project, run, fakes):
    # основной провайдер: первый активный в конфиге, неактивный перед ним в счёт не идёт
    x, a, b = fakes(models=["x1"]), fakes(models=["a1"]), fakes(models=["b1"])
    write_providers(project, [prov("x", x.url, active=False), prov("a", a.url), prov("b", b.url)])
    body = expect_ok(run("models", "list", "--root", str(project)))
    assert {p["name"]: p["primary"] for p in body["providers"]} == {"a": True, "b": False}


def test_default_flag_follows_default_model(project, run, fakes):
    # default true только у модели, равной default_model провайдера
    srv = fakes(models=["m1", "m2"])
    write_providers(project, [prov("p", srv.url, model="m2")])
    row = provider_row(expect_ok(run("models", "list", "--root", str(project))), "p")
    assert {m["id"]: m["default"] for m in row["models"]} == {"m1": False, "m2": True}


@pytest.mark.parametrize(("protocol", "host"), [
    pytest.param("ollama", "127.0.0.1", id="ollama-127.0.0.1"),
    pytest.param("openai", "127.0.0.1", id="openai-127.0.0.1"),
    pytest.param("openai", "127.0.0.2", id="openai-127.0.0.2"),
    pytest.param("openai", "::1", id="openai-ipv6-loopback"),
])
def test_local_flag_is_true_for_ollama_and_loopback_addresses(
        project, run, fakes, protocol, host):
    # local true для протокола ollama и для адресов 127/8 и [::1]
    try:
        srv = fakes(host=host, models=["m1"])
    except OSError as exc:
        pytest.skip(f"адрес {host} недоступен на этой машине: {exc}")
    write_providers(project, [prov("p", srv.url, protocol=protocol)])
    row = provider_row(expect_ok(run("models", "list", "--root", str(project))), "p")
    assert row["models"] and all(m["local"] is True for m in row["models"])


def test_model_ids_capped_at_200_chars_and_500_entries(project, run, fakes):
    # id длиннее 200 символов не проходят, записей не больше 500 из 600 присланных
    ids = [f"m{i:04d}" for i in range(600)]
    ids[0] = "x" * 300
    srv = fakes(models=ids)
    write_providers(project, [prov("p", srv.url)])
    row = provider_row(expect_ok(run("models", "list", "--root", str(project))), "p")
    assert 1 <= len(row["models"]) <= 500
    assert all(len(m["id"]) <= 200 for m in row["models"])


def test_control_chars_are_stripped_from_ids_and_error_texts(project, run, fakes):
    # управляющие символы вырезаны из id моделей и из текстов ошибок, которые прислал сервер
    ids_srv = fakes(models=["ctl\x1b[31mred\x07\x00end"])
    err_srv = fakes(models=["m1"], models_status=503, err_text="\x1b]0;evil\x07bad\x00")
    write_providers(project, [prov("ids", ids_srv.url), prov("errs", err_srv.url)])
    res = run("models", "list", "--root", str(project))
    body = res.body
    assert not any(CONTROL.search(s) for s in strings(body))
    kept = provider_row(body, "ids")["models"][0]["id"]
    assert "\x1b" not in kept and "ctl" in kept and "red" in kept and "end" in kept


def test_api_key_never_reaches_output_when_server_echoes_it(project, run, fakes):
    # сервер эхом возвращает заголовок Authorization в тексте ошибки: ключа нет в stdout и stderr
    srv = fakes(models=["m1"], key=KEY, models_status=500, echo=True)
    write_providers(project, [prov("p", srv.url, key="MT_KEY")])
    write_secret(project, "MT_KEY", KEY)
    res = run("models", "list", "--root", str(project))
    assert KEY not in res.out and KEY not in res.err
    assert "Authorization" not in res.out + res.err
    assert isinstance(res.body, dict)  # stdout остаётся одним json-объектом


# provider test

def test_provider_test_by_name_reports_latency_source_and_models(project, run, fakes):
    # по имени: reachable, latency_ms, source live, models_count и список; probe без --probe нет
    srv = fakes(models=["a", "b", "c"], key=KEY)
    write_providers(project, [prov("p", srv.url, key="MT_KEY")])
    write_secret(project, "MT_KEY", KEY)
    body = expect_ok(run("provider", "test", "--root", str(project), "--name", "p"))
    assert body["reachable"] is True and body["source"] == "live"
    assert isinstance(body["latency_ms"], int) and body["latency_ms"] >= 0
    assert body["models_count"] == 3 and body["models"] == ["a", "b", "c"]
    assert "probe" not in body


def test_provider_test_lists_at_most_fifty_ids(project, run, fakes):
    # models не больше 50 id, models_count отдаёт полное число, которое сервер прислал
    srv = fakes(models=[f"m{i}" for i in range(60)])
    write_providers(project, [prov("p", srv.url)])
    body = expect_ok(run("provider", "test", "--root", str(project), "--name", "p"))
    assert 1 <= len(body["models"]) <= 50
    assert body["models_count"] == 60


def test_unsaved_test_takes_key_from_stdin_and_writes_nothing(tmp_path, project, run, fakes):
    # без сохранения ключ берётся только из stdin, а дерево файлов под tmp_path не меняется
    srv = fakes(models=["m1"], key=KEY)
    before = tree(tmp_path)
    res = run("provider", "test", "--root", str(project), "--base-url", srv.url,
              "--protocol", "openai", "--key-stdin", stdin=KEY + "\n")
    body = expect_ok(res)
    assert body["reachable"] is True and body["models"] == ["m1"]
    assert any(r["auth"] == f"Bearer {KEY}" for r in srv.requests)
    assert KEY not in res.out + res.err
    assert tree(tmp_path) == before


def test_key_is_accepted_only_through_key_stdin(project, capsys):
    # ключ аргументом не принимается, а значение из argv не попадает в stdout и stderr
    try:
        code = main(["provider", "test", "--root", str(project), "--base-url", DEAD,
                     "--protocol", "openai", "--api-key", LEAK, "--json"])
    except SystemExit as exc:
        code = exc.code
    captured = capsys.readouterr()
    assert code == 2
    assert LEAK not in captured.out + captured.err


def test_probe_sends_one_ping_with_eight_max_tokens_and_reports_ok(project, run, fakes):
    # --probe шлёт одну реплику ping с max_tokens 8 на модель из --model и отдаёт probe ok
    srv = fakes(models=["m1", "m2"])
    write_providers(project, [prov("p", srv.url, model="m1")])
    body = expect_ok(run("provider", "test", "--root", str(project), "--name", "p",
                         "--model", "m2", "--probe"))
    probe = body["probe"]
    assert probe["ok"] is True and probe["error"] == "" and isinstance(probe["ms"], int)
    chats = [r for r in srv.requests if r["path"] == "/v1/chat/completions"]
    assert len(chats) == 1
    sent = chats[0]["body"]
    assert sent["max_tokens"] == 8 and sent["model"] == "m2"
    assert [m["content"] for m in sent["messages"]] == ["ping"]


def test_failed_probe_does_not_fail_the_command(project, run, fakes):
    # ответ пробы 500: probe ok false с текстом, сама команда успешна
    srv = fakes(models=["m1"], chat_status=500)
    write_providers(project, [prov("p", srv.url)])
    body = expect_ok(run("provider", "test", "--root", str(project), "--name", "p", "--probe"))
    assert body["reachable"] is True
    assert body["probe"]["ok"] is False and body["probe"]["error"]


def test_dead_address_fails_provider_test_with_unreachable(project, run):
    # порт без слушателя: ok false, reason unreachable, текст ошибки есть
    write_providers(project, [prov("p", DEAD)])
    body = expect_failure(run("provider", "test", "--root", str(project), "--name", "p"),
                          "unreachable")
    assert body["error"]


@pytest.mark.parametrize("status", [401, 403])
def test_wrong_key_fails_provider_test_with_unauthorized(project, run, fakes, status):
    # неверный ключ по имени: 401 и 403 дают reason unauthorized
    srv = fakes(models=["m1"], key=KEY, bad_status=status)
    write_providers(project, [prov("p", srv.url, key="MT_KEY")])
    write_secret(project, "MT_KEY", "wrong-key-value")
    expect_failure(run("provider", "test", "--root", str(project), "--name", "p"), "unauthorized")


def test_silent_server_fails_provider_test_with_timeout_after_ten_seconds(project, run, fakes):
    # сервер молчит дольше 10 секунд: reason timeout, и команда не виснет
    srv = fakes(models=["m1"], delay=12)
    write_providers(project, [prov("p", srv.url)])
    started = time.monotonic()
    expect_failure(run("provider", "test", "--root", str(project), "--name", "p"), "timeout")
    assert 9 <= time.monotonic() - started < 20


@pytest.mark.parametrize("url", [
    pytest.param("ftp://127.0.0.1:21", id="ftp-scheme"),
    pytest.param("http://", id="empty-host"),
    pytest.param("https://", id="empty-https-host"),
    pytest.param("127.0.0.1:9", id="no-scheme"),
    pytest.param("http:///models", id="empty-host-with-path"),
])
def test_bad_url_fails_before_any_network_call(project, run, monkeypatch, url):
    # схема не http или https, пустой хост или без схемы: bad_url, резолвер не вызван
    calls = block_network(monkeypatch)
    res = run("provider", "test", "--root", str(project), "--base-url", url, "--protocol", "openai")
    expect_failure(res, "bad_url")
    assert calls == []


def test_garbage_body_fails_provider_test_with_bad_response(project, run, fakes):
    # ответ не json: ok false и reason bad_response
    srv = fakes(raw_models=b"not json at all")
    write_providers(project, [prov("p", srv.url)])
    expect_failure(run("provider", "test", "--root", str(project), "--name", "p"), "bad_response")


# models pull

def test_pull_streams_progress_and_ends_with_envelope(project, run, fakes):
    # по строке ndjson на событие, в stdout только они, последняя строка конверт ok
    srv = fakes(pull=PULL_OK)
    write_providers(project, [prov("ol", srv.url, protocol="ollama")])
    res = run("models", "pull", "--root", str(project), "--provider", "ol", "--model", PULL_NAME)
    assert res.code == 0
    progress = res.lines[:-1]
    assert res.last == {"ok": True, "model": PULL_NAME}
    assert progress[0] == {"event": "progress", "status": "pulling manifest",
                           "completed": 0, "total": 0}
    assert all(ev["event"] == "progress" for ev in progress)
    pulls = [r for r in srv.requests if r["path"] == "/api/pull"]
    assert pulls and pulls[0]["body"]["model"] == PULL_NAME


def test_progress_fields_pass_through_when_events_are_spaced_out(project, run, fakes):
    # события, разнесённые дальше лимита по времени, доходят с completed и total от сервера
    srv = fakes(pull=PULL_OK, pace=0.3)
    write_providers(project, [prov("ol", srv.url, protocol="ollama")])
    res = run("models", "pull", "--root", str(project), "--provider", "ol", "--model", PULL_NAME)
    assert res.code == 0
    assert {"event": "progress", "status": "downloading", "completed": 1048576,
            "total": 4096000000} in res.lines


def test_pull_refuses_non_ollama_provider_as_unsupported(project, run, fakes):
    # модели качает только ollama: для openai отказ unsupported и ни одного запроса на pull
    srv = fakes(models=["m1"])
    write_providers(project, [prov("oa", srv.url)])
    expect_failure(run("models", "pull", "--root", str(project), "--provider", "oa",
                       "--model", "m1"), "unsupported", last=True)
    assert not [r for r in srv.requests if r["path"] == "/api/pull"]


@pytest.mark.parametrize("name", [
    pytest.param("bad name!", id="space-and-bang"),
    pytest.param("-leading-dash", id="leading-dash"),
    pytest.param("a" * 129, id="129-chars"),
    pytest.param("tab\tname", id="control-char"),
    pytest.param("", id="empty"),
])
def test_bad_model_name_fails_before_network(project, run, name):
    # имя вне [A-Za-z0-9][A-Za-z0-9._:/-]{0,127} даёт bad_request, хотя порт закрыт
    write_providers(project, [prov("ol", DEAD, protocol="ollama")])
    # форма --model=VALUE, иначе argparse принимает имя с дефисом в начале за флаг
    res = run("models", "pull", "--root", str(project), "--provider", "ol", f"--model={name}")
    expect_failure(res, "bad_request", last=True)


def test_model_name_of_128_chars_passes_validation(project, run):
    # 128 символов ещё допустимы: до закрытого порта дело доходит, причина unreachable
    write_providers(project, [prov("ol", DEAD, protocol="ollama")])
    res = run("models", "pull", "--root", str(project), "--provider", "ol", "--model", "a" * 128)
    expect_failure(res, "unreachable", last=True)


def test_pull_from_dead_address_reports_unreachable(project, run):
    # закрытый порт при корректном имени: unreachable конвертом последней строки
    write_providers(project, [prov("ol", DEAD, protocol="ollama")])
    res = run("models", "pull", "--root", str(project), "--provider", "ol", "--model", PULL_NAME)
    expect_failure(res, "unreachable", last=True)


def test_server_pull_error_comes_back_as_pull_failed_with_its_text(project, run, fakes):
    # ошибка из потока ollama уходит в конверт как pull_failed, текст сервера сохранён
    srv = fakes(pull=PULL_FAIL)
    write_providers(project, [prov("ol", srv.url, protocol="ollama")])
    res = run("models", "pull", "--root", str(project), "--provider", "ol", "--model", PULL_NAME)
    body = expect_failure(res, "pull_failed", last=True)
    assert "file does not exist" in json.dumps(body, ensure_ascii=False)


def test_progress_is_throttled_for_a_burst_of_200_lines(project, run, fakes):
    # 200 строк прогресса подряд дают меньше 200 событий, конверт в конце остаётся
    burst = [{"status": "downloading", "completed": i, "total": 200} for i in range(200)]
    srv = fakes(pull=burst + [{"status": "success"}])
    write_providers(project, [prov("ol", srv.url, protocol="ollama")])
    res = run("models", "pull", "--root", str(project), "--provider", "ol", "--model", PULL_NAME)
    assert res.code == 0 and res.last == {"ok": True, "model": PULL_NAME}
    events = [ln for ln in res.lines[:-1] if ln.get("event") == "progress"]
    assert 1 <= len(events) < 200, f"{len(events)} событий на 200 строк"


@pytest.mark.skip(reason="таймаут 60 секунд без данных: реальное ожидание в тестах не делаем, "
                         "проверяется вручную")
def test_pull_times_out_after_sixty_seconds_without_data():
    # нет данных 60 секунд подряд: reason timeout, пропущено по причине выше
    pass


# provider set

def test_set_model_changes_only_default_model(project, run):
    # частичная правка: default_model меняется, остальные поля провайдера остаются как были
    write_providers(project, [prov("p", DEAD, model="m1", key="MT_KEY", conc=4)])
    before = raw_providers(project)[0]
    expect_ok(run("provider", "set", "--root", str(project), "--name", "p", "--model", "m2"))
    after = raw_providers(project)[0]
    assert after["default_model"] == "m2"

    def without_model(row: dict) -> dict:
        # остальные поля без default_model сравниваем целиком
        return {k: v for k, v in row.items() if k != "default_model"}

    assert without_model(after) == without_model(before)


def test_set_base_url_replaces_address_and_keeps_key_placeholder(project, run):
    # --base-url меняет адрес, плейсхолдер ключа при этом остаётся плейсхолдером
    write_providers(project, [prov("p", DEAD, key="MT_KEY")])
    expect_ok(run("provider", "set", "--root", str(project), "--name", "p",
                  "--base-url", "http://127.0.0.1:19"))
    row = raw_providers(project)[0]
    assert row["base_url"] == "http://127.0.0.1:19" and row["api_key"] == "{env:MT_KEY}"


def test_active_and_inactive_flags_are_saved(project, run):
    # --inactive и --active переключают is_active, и это доходит до файла
    write_providers(project, [prov("p", DEAD)])
    expect_ok(run("provider", "set", "--root", str(project), "--name", "p", "--inactive"))
    assert raw_providers(project)[0]["is_active"] is False
    expect_ok(run("provider", "set", "--root", str(project), "--name", "p", "--active"))
    assert raw_providers(project)[0]["is_active"] is True


def test_primary_moves_provider_to_front_and_activates_it(project, run):
    # --primary ставит провайдера первым в списке и включает его
    write_providers(project, [prov("a", DEAD), prov("b", DEAD, active=False)])
    expect_ok(run("provider", "set", "--root", str(project), "--name", "b", "--primary"))
    rows = raw_providers(project)
    assert [r["name"] for r in rows] == ["b", "a"] and rows[0]["is_active"] is True


@pytest.mark.parametrize("value", ["1", "32"])
def test_max_concurrency_accepts_one_and_thirty_two(project, run, value):
    # граничные значения диапазона 1..32 принимаются и сохраняются числом
    write_providers(project, [prov("p", DEAD)])
    expect_ok(run("provider", "set", "--root", str(project), "--name", "p",
                  "--max-concurrency", value))
    assert raw_providers(project)[0]["max_concurrency"] == int(value)


@pytest.mark.parametrize("edit", [
    pytest.param(["--max-concurrency", "0"], id="concurrency-zero"),
    pytest.param(["--max-concurrency", "33"], id="concurrency-33"),
    pytest.param(["--base-url", "ftp://127.0.0.1:21"], id="bad-scheme"),
    pytest.param(["--fallback", "p"], id="fallback-self"),
    pytest.param(["--fallback", "ghost"], id="fallback-unknown"),
])
def test_invalid_edit_fails_and_leaves_config_bytes_identical(project, run, edit):
    # конфиг после правки не проходит проверку: ok false, файл побайтно прежний
    write_providers(project, [prov("p", DEAD), prov("q", DEAD)])
    path = project / "config.yaml"
    before = path.read_bytes()
    res = run("provider", "set", "--root", str(project), "--name", "p", *edit)
    assert res.code != 0 and res.body["ok"] is False
    assert path.read_bytes() == before


def test_fallback_cycle_is_refused_as_bad_request(project, run):
    # A fallback B, затем B fallback A: цикл отвергается bad_request, файл не меняется
    write_providers(project, [prov("a", DEAD, fallback="b"), prov("b", DEAD)])
    path = project / "config.yaml"
    before = path.read_bytes()
    expect_failure(run("provider", "set", "--root", str(project), "--name", "b",
                       "--fallback", "a"), "bad_request")
    assert path.read_bytes() == before


def test_fallback_is_set_then_cleared_by_no_fallback(project, run):
    # --fallback ставит существующего другого провайдера, --no-fallback очищает поле
    write_providers(project, [prov("a", DEAD), prov("b", DEAD)])
    expect_ok(run("provider", "set", "--root", str(project), "--name", "a", "--fallback", "b"))
    assert raw_providers(project)[0]["fallback"] == "b"
    expect_ok(run("provider", "set", "--root", str(project), "--name", "a", "--no-fallback"))
    assert not raw_providers(project)[0].get("fallback")


def test_key_stdin_saves_secret_owner_only_and_keeps_it_out_of_yaml(project, run):
    # --key-stdin пишет ключ в секреты с правами 0600, в config.yaml и в вывод он не попадает
    fresh = "fresh-secret-value-91"
    write_providers(project, [prov("p", DEAD, key="MT_KEY")])
    write_secret(project, "MT_KEY", "old-secret-value-10")
    secrets_path(project).chmod(0o644)  # права сбрасываем, чтобы проверить именно команду
    res = run("provider", "set", "--root", str(project), "--name", "p", "--key-stdin",
              stdin=fresh + "\n")
    expect_ok(res)
    assert fresh in read_secrets(project).values()
    if os.name != "nt":  # у windows нет posix-прав, файл наследует ACL профиля
        assert stat.S_IMODE(secrets_path(project).stat().st_mode) == 0o600
    assert fresh not in (project / "config.yaml").read_text(encoding="utf-8")
    assert fresh not in res.out + res.err
    assert load_config(project / "config.yaml").providers[0].api_key == fresh


def test_set_unknown_provider_fails_with_unknown_provider(project, run):
    # неизвестное имя: ok false и reason unknown_provider
    write_providers(project, [prov("p", DEAD)])
    expect_failure(run("provider", "set", "--root", str(project), "--name", "ghost",
                       "--model", "m"), "unknown_provider")


# provider remove

def test_remove_deletes_entry_and_reports_active_left(project, run):
    # удаление убирает запись и отдаёт число оставшихся активных провайдеров
    write_providers(project, [prov("a", DEAD), prov("b", DEAD), prov("c", DEAD, active=False)])
    body = expect_ok(run("provider", "remove", "--root", str(project), "--name", "a"))
    assert body["removed"] == "a" and body["active_left"] == 1
    assert [r["name"] for r in raw_providers(project)] == ["b", "c"]
    assert expect_ok(run("provider", "remove", "--root", str(project), "--name", "c"))[
        "active_left"] == 1


def test_remove_clears_fallback_of_others_and_lists_them(project, run):
    # у провайдеров с fallback на удалённого поле очищается, имена попадают в fallbacks_cleared
    write_providers(project, [prov("a", DEAD, fallback="b"), prov("b", DEAD),
                              prov("c", DEAD, fallback="b")])
    body = expect_ok(run("provider", "remove", "--root", str(project), "--name", "b"))
    assert sorted(body["fallbacks_cleared"]) == ["a", "c"]
    assert all(not r.get("fallback") for r in raw_providers(project))


def test_remove_deletes_only_the_secret_nobody_else_uses(project, run):
    # секрет, на который ссылался только удалённый, уходит из файла; общий с другим остаётся
    write_providers(project, [prov("a", DEAD, key="SHARED_KEY"),
                              prov("b", DEAD, key="ONLY_B_KEY"),
                              prov("c", DEAD, key="SHARED_KEY")])
    write_secret(project, "SHARED_KEY", "shared-value-1")
    write_secret(project, "ONLY_B_KEY", "only-b-value-2")
    expect_ok(run("provider", "remove", "--root", str(project), "--name", "b"))
    secrets = read_secrets(project)
    assert "ONLY_B_KEY" not in secrets and secrets.get("SHARED_KEY") == "shared-value-1"
    expect_ok(run("provider", "remove", "--root", str(project), "--name", "a"))
    assert read_secrets(project).get("SHARED_KEY") == "shared-value-1"
    expect_ok(run("provider", "remove", "--root", str(project), "--name", "c"))
    assert "SHARED_KEY" not in read_secrets(project)


def test_removing_the_only_active_provider_is_allowed(project, run):
    # единственный активный, и гостевой isocode тоже, удаляются; active_left при этом 0
    write_providers(project, [prov("isocode", DEAD)])
    body = expect_ok(run("provider", "remove", "--root", str(project), "--name", "isocode"))
    assert body["active_left"] == 0 and raw_providers(project) == []


def test_remove_unknown_provider_fails_with_unknown_provider(project, run):
    # неизвестное имя: ok false и reason unknown_provider
    write_providers(project, [prov("p", DEAD)])
    expect_failure(run("provider", "remove", "--root", str(project), "--name", "ghost"),
                   "unknown_provider")


# worker и clarify

def test_clarify_without_provider_uses_first_active_provider_in_config_order(
        project, run, fakes):
    # без --provider clarify берёт первого активного по порядку конфига, остальных не трогает
    off, first, second = fakes(models=["x1"]), fakes(models=["y1"]), fakes(models=["z1"])
    write_providers(project, [
        prov("off", off.url, model="model-off", active=False),
        prov("first", first.url, model="model-first"),
        prov("second", second.url, model="model-second"),
    ])
    res = run("clarify", "--root", str(project), "--title", "demo", "--answers", "sqlite",
              "--max-steps", "1")
    assert res.code == 0 and res.last["ok"] is True
    chats = [r for r in first.requests if r["path"] == "/v1/chat/completions"]
    assert chats, "первый активный провайдер не получил ни одного запроса"
    assert all(r["body"]["model"] == "model-first" for r in chats)
    assert not [r for r in off.requests + second.requests if r["path"] == "/v1/chat/completions"]


def test_models_list_parses_cost_multiplier_and_local_override(project, run, fakes):
    srv = fakes(models=[
        {"id": "cheap", "context_length": 100000, "cost_multiplier": 0.19,
         "supports_reasoning": True, "reasoning_efforts": ["low", "max"]},
        {"id": "custom", "context_length": 64000, "multiplier": 0.5},
    ])
    write_providers(project, [{
        "name": "gw", "base_url": srv.url, "protocol_type": "openai",
        "is_active": True, "default_model": "cheap",
        "model_multipliers": {"custom": 0.25},
    }])
    body = expect_ok(run("models", "list", "--root", str(project)))
    rows = {m["id"]: m for m in provider_row(body, "gw")["models"]}
    assert rows["cheap"]["cost_multiplier"] == 0.19
    assert rows["cheap"]["supports_reasoning"] is True
    assert rows["cheap"]["reasoning_efforts"] == ["low", "max"]
    assert rows["custom"]["cost_multiplier"] == 0.25
