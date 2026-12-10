"""модели и провайдеры: честный список, проверка без сохранения, pull ollama, правка конфига.

ответы серверов недоверенные: id и тексты очищаются через clean_text и scrub, ключ не выходит
из функций модуля, сеть только через httpx с таймаутами. на диск пишет только stage_config,
и то во временный файл рядом с конфигом; замену делает вызывающий после load_config.
"""

from __future__ import annotations

import ipaddress
import json
import math
import re
import threading
import time
import unicodedata
import urllib.parse
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import yaml
from pydantic import ValidationError

from harness.config import HarnessConfig, ProviderConfig, load_config, resolve_multiplier
from harness.providers.base import ChatMessage, ChatRequest, ProviderError
from harness.providers.gateway import Gateway
from harness.providers.openai import api_url
from harness.providers.openai import model_id as strip_models_prefix
from harness.providers.scraper import family_hints

# границы из docs/MODELS.md
MODEL_ID_MAX = 200
MODEL_COUNT_MAX = 500
TEST_IDS_MAX = 50
ERROR_MAX = 300
# provider test: таймаут каждого запроса к провайдеру, секунды
TEST_TIMEOUT_S = 10.0
# pull: прогресс не чаще PULL_TICK_S (4 строки в секунду), тишина дольше PULL_IDLE_S это timeout
PULL_TICK_S = 0.25
PULL_IDLE_S = 60.0
# имя модели для pull, как в спеке
PULL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
# поля окна контекста в объектах модели, берём первое целое
WINDOW_KEYS = ("context_length", "context_window", "max_context_length")
# адреса, которые считаем локальными: петля, частные сети, ula ipv6
_LOCAL_NETS = tuple(
    ipaddress.ip_network(net)
    for net in (
        "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7",
    )
)
# категории юникода, которые режем из строк сервера: управляющие, невидимые, разделители строк
_DROP = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
_ENV_REF = re.compile(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}")
# версия api для заголовка anthropic, как в providers/anthropic.py
_ANTHROPIC_VERSION = "2023-06-01"
# короткие тексты причин, ни одного слова от сервера
_REASON_TEXT = {
    "unreachable": "service did not answer",
    "timeout": "no answer in time",
    "unauthorized": "key refused",
    "bad_response": "answer is not a model list",
}
_NO_ANSWER = ("unreachable", "timeout")


class ModelsError(Exception):
    # отказ с кодом для reason; сообщение без значений из ввода и без ключей
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def clean_text(value: str, limit: int) -> str:
    # строка от сервера: переводы строк и табы становятся пробелами, прочие управляющие и невидимые режем
    spaced = "".join(" " if ch in "\t\n\r" else ch for ch in value)
    text = "".join(ch for ch in spaced if unicodedata.category(ch) not in _DROP)
    return text.strip()[:limit]


def scrub(text: object, secrets: Iterable[str] = ()) -> str:
    # последний фильтр перед выводом: ключ сырой и url-кодированный, query у ссылок
    out = str(text)
    for secret in secrets:
        if secret:
            for form in {secret, urllib.parse.quote(secret, safe="")}:
                out = out.replace(form, "***")
    out = re.sub(r"(https?://[^\s\"'<>]*?)\?[^\s\"'<>]*", r"\1?***", out)
    return clean_text(out, ERROR_MAX)


def check_url(url: str) -> str:
    # адрес только http или https с хостом; пустая строка значит, что адрес годится
    try:
        parts = urlsplit(url)
        _ = parts.port  # порт вне диапазона бросает ValueError
    except ValueError:
        return "address is malformed"
    if parts.scheme not in ("http", "https"):
        return "address must start with http:// or https://"
    if not parts.hostname:
        return "address has no host"
    return ""


def is_local(protocol: str, base_url: str) -> bool:
    # ollama всегда локальный протокол, для остальных смотрим на хост адреса
    if protocol == "ollama":
        return True
    try:
        host = (urlsplit(base_url).hostname or "").lower()
    except ValueError:
        return False
    if host == "localhost":
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return any(address in net for net in _LOCAL_NETS)


def coerce_model_id(raw: str) -> str | None:
    # id после очистки не пустой и не длиннее лимита, иначе модель пропускаем целиком
    text = clean_text(raw, MODEL_ID_MAX + 1)
    return text if text and len(text) <= MODEL_ID_MAX else None


def coerce_window(item: dict) -> int | None:
    # окно контекста только положительным целым, bool сюда не относим
    for key in WINDOW_KEYS:
        value = item.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
    return None


def coerce_count(value: object) -> int:
    # байты pull: только неотрицательные целые, всё остальное ноль
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return 0


def coerce_positive_int(value: object) -> int | None:
    # положительное целое без bool
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def coerce_multiplier(item: dict) -> float | None:
    # коэффициент стоимости токенов из cost_multiplier или multiplier
    raw = item.get("cost_multiplier")
    if raw is None:
        raw = item.get("multiplier")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        value = float(raw)
        if math.isfinite(value) and 0 < value <= 100:
            return value
    return None


def coerce_efforts(item: dict) -> list[str]:
    # допустимые уровни рассуждения модели, без дублей и управляющих символов
    raw = item.get("reasoning_efforts")
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for entry in raw[:12]:
        if isinstance(entry, str):
            text = clean_text(entry, 24)
            if text and text not in out:
                out.append(text)
    return out


@dataclass
class ModelEntry:
    # одна модель: id уже очищен, window и метаданные каталога из ответа сервера или None
    id: str
    window: int | None = None
    cost_multiplier: float | None = None
    max_output_tokens: int | None = None
    supports_reasoning: bool = False
    reasoning_efforts: list[str] = field(default_factory=list)


@dataclass
class Discovery:
    # честный итог обхода: source live (список от сервера), hint (подсказки), none (отказ с reason)
    models: list[ModelEntry] = field(default_factory=list)
    source: str = "none"
    reason: str = ""
    error: str = ""
    reachable: bool = False


@dataclass
class _Answer:
    # ответ одного маршрута: статус и разобранный json, либо причина, если до сервера не дошли
    status: int = 0
    data: object = None
    reason: str = ""


def _none(reason: str, detail: str = "") -> Discovery:
    # отказ: reachable только когда сервер хоть что-то ответил
    error = _REASON_TEXT[reason] + (f" ({detail})" if detail else "")
    return Discovery(source="none", reason=reason, error=error, reachable=reason not in _NO_ANSWER)


def _hint(protocol: str) -> Discovery:
    # сервер ответил без списка: встроенные подсказки, source hint говорит, что это подсказки
    names = family_hints(protocol)
    return Discovery(models=[ModelEntry(id=name) for name in names], source="hint", reachable=True)


def _chatgpt_token() -> str:
    # access token of the chatgpt sign-in, empty when not signed in or the refresh failed
    from harness.chatgpt_auth import AuthError, Store

    try:
        return Store().access_token(timeout=TEST_TIMEOUT_S)
    except AuthError:
        return ""


def _auth_headers(protocol: str, api_key: str) -> dict[str, str]:
    # заголовки как у адаптеров: anthropic берёт x-api-key, openai bearer, ollama без ключа
    if protocol == "anthropic":
        return {"x-api-key": api_key, "anthropic-version": _ANTHROPIC_VERSION}
    if protocol in ("openai", "openai-responses", "chatgpt") and api_key:
        return {"Authorization": f"Bearer {api_key}"}
    return {}


def _get(url: str, headers: dict[str, str], deadline: float) -> _Answer:
    # один GET с остатком общего срока; текст исключения не берём, в нём бывает адрес с query
    left = max(deadline - time.monotonic(), 0.1)
    try:
        resp = httpx.get(url, headers=headers, timeout=left)
    except httpx.TimeoutException:
        return _Answer(reason="timeout")
    except (httpx.HTTPError, httpx.InvalidURL):
        return _Answer(reason="unreachable")
    try:
        data: object = resp.json()
    except ValueError:
        data = None
    return _Answer(status=resp.status_code, data=data)


def _items(data: object) -> list | None:
    # список моделей лежит в data (openai, anthropic) или в models (ollama и некоторые прокси)
    if isinstance(data, dict):
        for key in ("data", "models"):
            if isinstance(data.get(key), list):
                return data[key]
    return None


def _first_str(item: dict, keys: tuple[str, ...]) -> str:
    # первое строковое поле из перечня, иначе пусто
    for key in keys:
        if isinstance(item.get(key), str):
            return item[key]
    return ""


def _entries(items: list, keys: tuple[str, ...]) -> list[ModelEntry]:
    # id чистим, дубликаты и записи без id отбрасываем, список режем по количеству
    found: dict[str, ModelEntry] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        # the plan sign-in marks models it does not offer with another visibility
        if item.get("visibility", "list") != "list":
            continue
        raw = _first_str(item, keys)
        model_id = coerce_model_id(strip_models_prefix(raw) if isinstance(raw, str) else raw)
        if model_id is None or model_id in found:
            continue
        found[model_id] = ModelEntry(
            id=model_id,
            window=coerce_window(item),
            cost_multiplier=coerce_multiplier(item),
            max_output_tokens=coerce_positive_int(item.get("max_output_tokens")),
            supports_reasoning=item.get("supports_reasoning") is True,
            reasoning_efforts=coerce_efforts(item),
        )
        if len(found) >= MODEL_COUNT_MAX:
            break
    return sorted(found.values(), key=lambda entry: entry.id)


def discover(protocol: str, base_url: str, api_key: str, timeout_s: float) -> Discovery:
    # один обход маршрутов моделей: по статусу решаем, список это, подсказки или отказ
    refusal = check_url(base_url)
    if refusal:
        return _none("unreachable", refusal)
    if protocol == "chatgpt":
        # no key is stored: the access token of the sign-in, refreshed when needed
        api_key = _chatgpt_token()
        if not api_key:
            return _none("unauthorized", "not signed in with ChatGPT")
    headers = _auth_headers(protocol, api_key)
    deadline = time.monotonic() + timeout_s
    base = base_url.rstrip("/")
    # ollama сначала спрашиваем свой список, openai-совместимый маршрут нужен, когда нативного нет;
    # база с версией в пути (gemini: /v1beta/openai, responses: /v1) не получает второй /v1
    routes = [(base + "/api/tags", ("name", "model")), (api_url(base, "/models"), ("id", "slug"))]
    if protocol != "ollama":
        routes = routes[1:]
    for url, keys in routes:
        answer = _get(url, headers, deadline)
        if answer.reason:
            return _none(answer.reason)
        if answer.status in (401, 403):
            return _none("unauthorized", f"http {answer.status}")
        if answer.status >= 500:
            return _none("bad_response", f"http {answer.status}")
        if 200 <= answer.status < 300:
            items = _items(answer.data)
            if items is None:
                return _none("bad_response", "no model list in the answer")
            found = _entries(items, keys)
            if found:
                return Discovery(models=found, source="live", reachable=True)
            return _hint(protocol)
        # маршрута нет на этом сервере (404 и подобное): пробуем следующий
    return _hint(protocol)


def _run_parallel(providers: list[ProviderConfig], timeout_s: float) -> list[Discovery]:
    # поток на провайдера, общий срок timeout_s; демонские потоки не держат процесс на выходе
    slots: list[Discovery | None] = [None] * len(providers)

    def _work(index: int, provider: ProviderConfig) -> None:
        # поломка одного провайдера становится его строкой, соседей она не задевает
        try:
            slots[index] = discover(
                provider.protocol_type, provider.base_url, provider.api_key, timeout_s
            )
        except Exception:
            slots[index] = _none("unreachable", "probe failed")

    threads = [
        threading.Thread(target=_work, args=(i, p), daemon=True) for i, p in enumerate(providers)
    ]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + timeout_s
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))
    return [slot if slot is not None else _none("timeout", f"{timeout_s:g} s") for slot in slots]


def _model_row(provider: ProviderConfig, m: ModelEntry, local: bool) -> dict:
    # базовый контракт модели всегда один; поля каталога добавляем только когда они есть у провайдера или в конфиге
    row: dict = {
        "id": m.id,
        "window": m.window,
        "local": local,
        "default": m.id == provider.default_model,
    }
    multiplier = resolve_multiplier(provider.model_multipliers, m.id, 0.0) or m.cost_multiplier
    if multiplier is not None:
        row["cost_multiplier"] = multiplier
    if m.max_output_tokens is not None:
        row["max_output_tokens"] = m.max_output_tokens
    if m.supports_reasoning:
        row["supports_reasoning"] = True
    if m.reasoning_efforts:
        row["reasoning_efforts"] = m.reasoning_efforts
    return row


def list_rows(
    config: HarnessConfig, providers: list[ProviderConfig], timeout_s: float
) -> list[dict]:
    # строки для models list: один параллельный обход, ключ вычищается из текстов ошибок
    found = _run_parallel(providers, timeout_s)
    primary = next((p.name for p in config.providers if p.is_active), "")
    rows: list[dict] = []
    for provider, result in zip(providers, found, strict=True):
        local = is_local(provider.protocol_type, provider.base_url)
        rows.append({
            "name": provider.name,
            "protocol": provider.protocol_type,
            "active": provider.is_active,
            "primary": provider.name == primary,
            "reachable": result.reachable,
            "source": result.source,
            "error": scrub(result.error, [provider.api_key]),
            "reason": result.reason,
            "models": [_model_row(provider, m, local) for m in result.models],
        })
    return rows


def _probe(protocol: str, base_url: str, api_key: str, name: str, model: str) -> dict:
    # один короткий запрос тем же адаптером, что у гейтвея; текст ошибки свой, ответ не эхаем
    started = time.monotonic()
    request = ChatRequest(
        messages=[ChatMessage(role="user", content="ping")], model=model, max_tokens=8
    )
    try:
        adapter = Gateway._build(protocol, name, base_url, api_key)
        reply = adapter.chat(request, timeout_s=TEST_TIMEOUT_S)
    except ProviderError as exc:
        error = f"http {exc.status}" if exc.status else "no usable answer"
    except Exception:
        # адаптер не должен уронить проверку, его текст наружу не идёт
        error = "probe failed"
    else:
        error = "" if reply.text else "empty answer"
    ms = int((time.monotonic() - started) * 1000)
    return {"ok": not error, "ms": ms, "error": scrub(error, [api_key])}


def provider_test(
    protocol: str, base_url: str, api_key: str, name: str, model: str, probe: bool
) -> dict:
    # проверка без сохранения: список моделей и, по запросу, один короткий ответ модели
    refusal = check_url(base_url)
    if refusal:
        return {"ok": False, "reason": "bad_url", "error": refusal}
    started = time.monotonic()
    found = discover(protocol, base_url, api_key, TEST_TIMEOUT_S)
    if found.source == "none":
        return {"ok": False, "reason": found.reason, "error": scrub(found.error, [api_key])}
    ids = [entry.id for entry in found.models]
    result = {
        "ok": True,
        "reachable": True,
        "latency_ms": int((time.monotonic() - started) * 1000),
        "source": found.source,
        "models_count": len(ids),
        "models": ids[:TEST_IDS_MAX],
    }
    if probe:
        # без --model берём первую модель списка, а подсказку для пробы не используем
        chosen = model or (ids[0] if found.source == "live" else "default")
        result["probe"] = _probe(protocol, base_url, api_key, name, chosen)
    return result


def _server_text(value: object) -> str:
    # текст от сервера: не строка даёт пусто, строка проходит очистку и scrub
    return scrub(value) if isinstance(value, str) else ""


def _parse_line(raw: str) -> dict | None:
    # одна строка ndjson: мусор и не-объекты пропускаем
    try:
        event = json.loads(raw)
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def _pull_error(resp: httpx.Response) -> str:
    # ошибка pull: текст сервера, если он есть, иначе код ответа
    try:
        data = resp.json()
    except ValueError:
        data = None
    text = _server_text(data.get("error")) if isinstance(data, dict) else ""
    return text or f"http {resp.status_code}"


def pull_model(base_url: str, model: str, emit: Callable[[dict], None]) -> dict:
    # потоковый pull ollama: прогресс уходит в emit не чаще PULL_TICK_S, итог возвращаем конвертом
    url = base_url.rstrip("/") + "/api/pull"
    # таймаут чтения это и есть «нет данных столько-то секунд», он срабатывает на каждую порцию
    timeout = httpx.Timeout(10.0, read=PULL_IDLE_S)
    body = {"model": model, "stream": True}
    last: float | None = None
    # событие, которое тикер пропустил: уходит перед конвертом, а не теряется
    pending: dict | None = None
    failure: dict | None = None
    done = False
    try:
        with httpx.stream("POST", url, json=body, timeout=timeout) as resp:
            if resp.status_code >= 400:
                resp.read()
                return {"ok": False, "reason": "pull_failed", "error": _pull_error(resp)}
            for raw in resp.iter_lines():
                event = _parse_line(raw)
                if event is None:
                    continue
                # ошибка от сервера приходит строкой с полем error
                if "error" in event:
                    text = _server_text(event["error"]) or "pull failed"
                    failure = {"ok": False, "reason": "pull_failed", "error": text}
                    break
                status = _server_text(event.get("status"))
                if status == "success":
                    done = True
                    continue
                if not status:
                    continue
                item = {
                    "event": "progress",
                    "status": status,
                    "completed": coerce_count(event.get("completed")),
                    "total": coerce_count(event.get("total")),
                }
                now = time.monotonic()
                if last is None or now - last >= PULL_TICK_S:
                    emit(item)
                    last = now
                    pending = None
                else:
                    pending = item
    except httpx.TimeoutException:
        return {"ok": False, "reason": "timeout", "error": "no data from the server for 60 seconds"}
    except (httpx.ConnectError, httpx.InvalidURL):
        return {"ok": False, "reason": "unreachable", "error": "service did not answer"}
    except httpx.HTTPError:
        return {"ok": False, "reason": "pull_failed", "error": "stream broke before the end"}
    if pending is not None and last is not None:
        # пропущенное последнее событие уходит после паузы, чтобы строки не шли чаще PULL_TICK_S
        time.sleep(max(0.0, last + PULL_TICK_S - time.monotonic()))
        emit(pending)
    if failure is not None:
        return failure
    if not done:
        return {"ok": False, "reason": "pull_failed", "error": "stream ended before success"}
    return {"ok": True, "model": model}


def env_refs(api_key: object) -> list[str]:
    # имена переменных из ссылок {env:NAME} в поле api_key
    return _ENV_REF.findall(api_key) if isinstance(api_key, str) else []


def entry_env_refs(entry: object) -> list[str]:
    # то же для записи провайдера из yaml
    return env_refs(entry.get("api_key")) if isinstance(entry, dict) else []


def default_env_name(name: str) -> str:
    # имя переменной для ключа по имени провайдера, как у provider add, но только латиница и цифры
    base = re.sub(r"[^A-Za-z0-9]", "_", name).upper()
    if not base or base[0].isdigit():
        base = "P" + base
    return base + "_API_KEY"


def provider_index(providers: list, name: str) -> int:
    # позиция провайдера по имени, неизвестное имя даёт unknown_provider
    for index, entry in enumerate(providers):
        if isinstance(entry, dict) and entry.get("name") == name:
            return index
    raise ModelsError("unknown_provider", f"no provider named {name!r} in config")


def key_env_for(providers: list, index: int, name: str) -> str:
    # ключ пишем в переменную, которую провайдер уже использует, если её не делит другой
    others = {
        ref for i, entry in enumerate(providers) if i != index for ref in entry_env_refs(entry)
    }
    own = entry_env_refs(providers[index])
    if own and own[0] not in others:
        return own[0]
    base = default_env_name(name)
    candidate, number = base, 2
    while candidate in others:
        candidate = f"{base}_{number}"
        number += 1
    return candidate


def reaches(links: dict[str, str], start: str, target: str) -> bool:
    # идём по цепочке fallback от start; повтор в цепочке останавливает обход
    seen: set[str] = set()
    current = start
    while current and current not in seen:
        if current == target:
            return True
        seen.add(current)
        current = links.get(current, "")
    return False


def edit_provider(
    providers: list,
    name: str,
    *,
    model: str | None = None,
    active: bool | None = None,
    primary: bool = False,
    max_concurrency: int | None = None,
    fallback: str | None = None,
    no_fallback: bool = False,
    base_url: str | None = None,
    key: bool = False,
) -> str:
    # меняет запись на месте, только переданные поля; вызывающий проверит конфиг до замены файла
    index = provider_index(providers, name)
    if primary and active is False:
        raise ModelsError("bad_request", "--primary needs an active provider, drop --inactive")
    if max_concurrency is not None and not 1 <= max_concurrency <= 32:
        raise ModelsError("bad_request", "--max-concurrency must be from 1 to 32")
    if model is not None and (
        len(model) > MODEL_ID_MAX or clean_text(model, MODEL_ID_MAX + 1) != model
    ):
        raise ModelsError("bad_request", f"--model: up to {MODEL_ID_MAX} chars, no control chars")
    if base_url is not None:
        refusal = check_url(base_url)
        if refusal:
            raise ModelsError("bad_url", refusal)
    if fallback is not None:
        if not fallback:
            raise ModelsError("bad_request", "--fallback needs a name, --no-fallback clears it")
        if fallback == name:
            raise ModelsError("bad_request", "a provider cannot fall back to itself")
        provider_index(providers, fallback)
        # карта переходов с новой связью: если от нового fallback можно вернуться к name, это цикл
        links = {
            str(e.get("name")): str(e.get("fallback") or "")
            for e in providers
            if isinstance(e, dict)
        }
        links[name] = fallback
        if reaches(links, fallback, name):
            raise ModelsError("bad_request", f"fallback cycle: {fallback} leads back to {name}")
    # имя переменной считаем по старой записи, до изменений
    env_name = key_env_for(providers, index, name) if key else ""
    entry = providers[index]
    if active is not None:
        entry["is_active"] = active
    if model is not None:
        entry["default_model"] = model
    if max_concurrency is not None:
        entry["max_concurrency"] = max_concurrency
    if base_url is not None:
        entry["base_url"] = base_url.rstrip("/")
    if fallback is not None:
        entry["fallback"] = fallback
    if no_fallback:
        entry["fallback"] = ""
    if key:
        entry["api_key"] = "{env:" + env_name + "}"
    # primary это первый активный в списке, поэтому переносим запись в начало и включаем
    if primary:
        entry["is_active"] = True
        providers.insert(0, providers.pop(index))
    return env_name


def remove_provider(providers: list, name: str) -> tuple[dict, list[str]]:
    # убирает запись, переходы на неё очищаются; возвращаем удалённую запись и имена очищенных
    removed = providers.pop(provider_index(providers, name))
    cleared: list[str] = []
    for entry in providers:
        if isinstance(entry, dict) and entry.get("fallback") == name:
            entry["fallback"] = ""
            cleared.append(str(entry.get("name")))
    return removed, cleared


def unused_env_refs(providers: list, removed: dict) -> list[str]:
    # переменные удалённой записи, на которые больше никто не ссылается: их секреты можно стереть
    still = {ref for entry in providers for ref in entry_env_refs(entry)}
    return [ref for ref in entry_env_refs(removed) if ref not in still]


def load_for_cli(path: Path) -> HarnessConfig:
    # конфиг или пустой набор; ошибку разбора отдаём без текста файла, там бывают ключи
    if not path.is_file():
        return HarnessConfig()
    try:
        return load_config(path)
    except (ValueError, yaml.YAMLError):
        raise ModelsError("bad_config", "config.yaml is not valid, fix it by hand") from None


def _describe(exc: ValueError) -> str:
    # имена полей и сообщения без введённых значений: в тексте pydantic они бывают
    if isinstance(exc, ValidationError):
        parts = [f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()]
        return "; ".join(parts)
    return "the value is not valid"


def stage_config(path: Path, data: dict) -> tuple[Path, HarnessConfig]:
    # новый конфиг во временный файл рядом с исходным, проверка тем же load_config, что при старте
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    try:
        config = load_config(tmp)
    except ValueError as exc:
        tmp.unlink(missing_ok=True)
        raise ModelsError("bad_request", f"config would be invalid: {_describe(exc)}") from None
    return tmp, config
