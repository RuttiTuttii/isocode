<div align="center">

<img src="docs/assets/brand/logo.svg" alt="isocode/" width="420">

**платформа оркестрации изолированных мультиагентных систем**

агенты работают в отдельных git worktree и в песочнице, а слияние в main всегда за тобой

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshots/workspace-run-dark.png">
  <img src="docs/assets/screenshots/workspace-run-light.png" alt="рабочее место: задача, исполнитель, терминал и изменения" width="860">
</picture>

</div>

> **официальная тема вкр (согласовано с комиссией):** «разработка платформы оркестрации изолированных мультиагентных систем»
> *(специальность 09.02.07 «информационные системы и программирование»)*

---

## что это

isocode переосмысляет агентные среды разработки. Claude Code, Cursor, Aider и OpenCode вслепую меняют рабочее дерево на хосте или предлагают громоздкие веб-чаты. здесь работа устроена как в инженерной команде: один вопрос за раз, отдельная ветка и worktree на каждую задачу, исполнитель в песочнице, ревьюер до слияния.

ядро на python, десктопное приложение на tauri и svelte. с оркестратором говоришь ты, а он создаёт задачи, раздаёт их субагентам и зовёт mcp-инструменты. статус рисует не модель, а события ядра, поэтому его нельзя выдумать.

> **стадия:** ранняя альфа. встроенная песочница умеет только python и pytest, для других языков нужен docker или podman. установщик windows собирает github actions и он не подписан, при первом запуске система ругнётся. гостевой режим и аккаунты ещё не реализованы, это серверная часть впереди.

---

## ключевые возможности

* **один вопрос за раз:** уточнение адаптируется после каждого ответа и останавливается само, когда контекста хватает. на выходе `SPEC.md` и граф задач `task_tree.json`.
* **git worktree и локальный pr:** задача = ветка `task/<id>-<slug>` + worktree, атомарные коммиты с метаданными, ревью вторым агентом перед слиянием. слияние решаешь ты.
* **изоляция без установки:** во встроенной песочнице (cpython в webassembly под wasmtime, около 44 мб) команды видят только папку задачи, без сети и подпроцессов, с лимитом времени и памяти. если есть docker или podman, берётся он.
* **провайдеры без привязки:** протоколы openai и anthropic, свой сервер (ollama, vllm), предел параллельных запросов общий для всех процессов через lock-файлы. ключи лежат в `.harness/secrets.env` с правами 0600, а не в git.
* **проверка машины перед работой:** `harness preflight` смотрит платформу, git, диск, sha256 файлов песочницы, интернет с прокси, часы и провайдеров. критическая ошибка видна и в cli, и отдельным экраном в приложении.
* **события вместо угадывания:** `harness stream --json` отдаёт ndjson: команды, терминал, попытки исправления, diff, вердикт ревью, токены.
* **mcp-сайдкары за предохранителем:** `graphify`, `gost-standardizer`, `ida-pro-mcp`. упал инструмент, ядро работает дальше на встроенном fallback.
* **самовосстановление:** упавшая попытка откатывается к HEAD, невалидный json от модели исправляется диалогом (до 3 попыток), ошибки сети повторяются с паузами 2, 4, 8 секунд.

---

## как работает

```
  пользователь
      │
      ▼
  оркестратор ──► уточнение (по одному вопросу) ──► SPEC.md + task_tree.json
      │
      ▼
  задача = ветка task/<id> + git worktree
      │
      ▼
  исполнитель ── план (json) ──► проверка путей и команд ──► песочница ──► атомарный коммит
      ▲                                   │                                      │
      └──── диалоговое исправление ◄──────┘ (ошибка формата, политика, тесты)    │
                                                                                 ▼
  ревьюер (правила → mcp → модель) ──► вердикт ──► слияние в main решает человек
```

ядро пишет факты в таблицу `execution_events`, а `harness stream` превращает их в события для интерфейса. подробности в [docs/UI_EVENTS.md](docs/UI_EVENTS.md).

---

## экраны

первый запуск начинается с проверки компьютера и настройки, а не с главной страницы:

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshots/setup-system-dark.png">
  <img src="docs/assets/screenshots/setup-system-light.png" alt="шаг система: проверка компьютера" width="860">
</picture>

_проверка системы: платформа, git, диск, хеши файлов песочницы, интернет, часы_

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshots/setup-model-dark.png">
  <img src="docs/assets/screenshots/setup-model-light.png" alt="шаг модель: четыре карточки провайдера" width="860">
</picture>

_провайдер: два протокола, свой сервер или гость с бесплатной квотой_

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshots/setup-critical-dark.png">
  <img src="docs/assets/screenshots/setup-critical-light.png" alt="критическая ошибка при запуске" width="860">
</picture>

_если приложение не может работать, оно говорит почему и что сделать, а отчёт копируется одной кнопкой_

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshots/workspace-recovery-dark.png">
  <img src="docs/assets/screenshots/workspace-recovery-light.png" alt="прогон с исправлением ошибок модели" width="860">
</picture>

_формат ответа нарушен, потом упал тест, и обе ошибки исправлены без участия человека_

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/screenshots/workspace-review-dark.png">
  <img src="docs/assets/screenshots/workspace-review-light.png" alt="вердикт ревьюера и кнопка слияния" width="860">
</picture>

_ревью закончено, слить в main может только человек_

</div>

---

## типографика

засечки несут бренд и заголовки, всё остальное набрано системным шрифтом. шрифты не подключаются из сети, поэтому приложение выглядит одинаково без интернета.

<div align="center">

<img src="docs/assets/screenshots/typography.png" alt="образец типографики isocode" width="860">

</div>

| роль | шрифт | токен |
|---|---|---|
| бренд и заголовки | Iowan Old Style → Palatino → Georgia | `--font-display` |
| рабочий текст | системный sans (SF, Segoe UI, Inter) | `--font-sans` |
| код и числа | SF Mono → Menlo → Consolas | `--font-mono` |
| масштаб | коэффициент 1.2, от `0.6875rem` до `6.5rem` | `--fs-2xs` … `--fs-display` |
| трекинг | `-0.045em` у заголовков, `0.08em` у меток | `--tracking-*` |

палитра, обе темы и токены движения собраны на одном листе: [docs/design/board.html](docs/design/board.html). светлая тема бумажная, тёмная тёплый уголь, акцент один: розовый `#bd9291`.

---

## архитектура

```
src/harness/
├── cli.py              точка входа, команды harness
├── config.py           config.yaml, {env:NAME}, secrets.env
├── preflight.py        проверки машины перед первой задачей
├── stream.py           события для интерфейса (ndjson)
├── clarifier/          последовательное уточнение, SPEC.md
├── gitbus/             ветки, worktree, атомарные коммиты
├── sandbox/            воркер, docker, встроенная песочница (wasi)
├── providers/          openai, anthropic, ollama, пул и слоты запросов
├── reviewer/           правила, вердикт, структурные проверки
├── pr/                 локальный pull request и слияние
└── mcp/                сайдкары за предохранителем

ui/                     tauri 2 + svelte 5
├── src/lib/            events, setup, live, api, sidecar
├── src/components/     мастер настройки, рабочее место, чат
└── src-tauri/          оболочка, иконки, права на запуск ядра
```

правила архитектуры: [MANIFESTO.md](MANIFESTO.md). компоненты и протоколы: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## установка и сборка

нужны python 3.11+, git. для приложения ещё node 22 и rust.

```bash
# ядро и зависимости (wasmtime встроен в зависимости)
pip install -e ".[dev]"

# файлы встроенной песочницы, один раз (проверяются по sha256)
python scripts/fetch_wasi_assets.py

# проверь, что на этой машине всё в порядке
harness preflight --root .
```

```bash
# интерфейс в браузере: ядра нет, вместо него записанные прогоны
cd ui && npm ci && npm run dev

# десктопное приложение: ядро как sidecar, затем tauri
python scripts/build_sidecar.py
cd ui && npx tauri build
```

установщики windows x64, macos (arm64 и intel) и linux x64 (AppImage и deb) собирает github actions (`release.yml`): запусти workflow вручную или поставь тег `v0.1.0`. установка и автообновление на linux: [docs/LINUX.md](docs/LINUX.md).

---

## использование

```bash
# создать конфигурацию и базу в проекте
harness init --root .

# сохранить провайдера, ключ читается из stdin и в argv не попадает
echo "$KEY" | harness provider add --root . --name openai --base-url https://api.openai.com --model <id модели> --key-stdin

# уточнение требований и ветка задачи
harness clarify --root . --title "refresh токена"
harness gitbus checkout --root . --task <id>

# исполнитель, затем ревью и слияние
harness worker run --root . --task <id>
harness review run --root . --task <id>
harness pr merge --root . --task <id>

# события задачи в реальном времени
harness stream --root . --task <id> --follow --json
```

---

## конфигурация

| настройка | по умолчанию | описание |
|---|---|---|
| `sandbox.backend` | `auto` | docker или podman, иначе встроенная песочница, иначе ошибка. значения: `wasi`, `docker`, `local` |
| `sandbox.image` | `isocode/sandbox:0.1` | образ для docker |
| `sandbox.image_url` | пусто | откуда `harness sandbox image pull` берёт манифест |
| `sandbox.image_sha256` | пусто | закреплённый хеш архива образа |
| `sandbox.cpus` | `2` | ядра: `--cpus` у docker, vcpu у vm (округление вверх); встроенная песочница однопоточная |
| `sandbox.memory_mb` | `1024` | память: `--memory` без свопа у docker, ОЗУ гостя у vm (не меньше 512), куча встроенной песочницы |
| `sandbox.pids` | `256` | процессы: `--pids-limit` у docker |
| `sandbox.wasi_pip` | `true` | `pip install` чистых пакетов с PyPI во встроенной песочнице |
| `providers[].max_concurrency` | `3` | параллельных запросов к провайдеру, общий предел для всех процессов |
| `providers[].default_model` | пусто | модель при `--model default` |
| `concurrency.default_limit` | `3` | предел, если у провайдера не задан свой |
| `cloud.url` | пусто | адрес сервиса isocode для гостевого режима |
| `api_key: "{env:NAME}"` | | ключ из переменной окружения или из `.harness/secrets.env` |
| `HARNESS_WASI_DIR` | авто | где искать файлы встроенной песочницы |

---

## тесты

```bash
python -m pytest -q
```

```
127 passed, 1 skipped in 35.64s
```

```bash
cd ui && npm run check && npm run test:events
```

```
COMPLETED 168 FILES 0 ERRORS 0 WARNINGS
ℹ pass 12
```

на каждый пуш в main и в pull request `ci.yml` гоняет тесты на ubuntu, windows и macos, а интерфейс проверяет отдельной задачей.

---

## ограничения

* **встроенная песочница:** только python и чистые python-зависимости (нет numpy и нативных расширений, нет git и shell внутри), cpython 3.12.0. для остального docker или podman.
* **подпись:** установщики не подписаны и не нотаризованы. на linux подписан только файл обновления (ключ updater), пакет deb не подписан.
* **гость и аккаунты:** интерфейс готов, серверной части (квоты, регистрация, админка) пока нет.
* **арм и windows:** собираются в github actions, локально проверялась только сборка под macos intel.

---

## документация

* [MANIFESTO.md](MANIFESTO.md) — архитектурные правила
* [docs/VISION.md](docs/VISION.md) — идея и отличия от существующих систем
* [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — подсистемы и протоколы
* [docs/LIFECYCLE.md](docs/LIFECYCLE.md) — путь задачи от промпта до слияния
* [docs/DATA_SCHEMA.md](docs/DATA_SCHEMA.md) — база данных, аудит, граф задач
* [docs/API_CONTRACT.md](docs/API_CONTRACT.md) — контракт cli и интерфейса
* [docs/UI_EVENTS.md](docs/UI_EVENTS.md) — события ядра и блоки чата
* [docs/AGENT_POLICY.md](docs/AGENT_POLICY.md) — что агентам можно
* [docs/SANDBOX_WASI.md](docs/SANDBOX_WASI.md) и [docs/SANDBOX_IMAGES.md](docs/SANDBOX_IMAGES.md) — изоляция команд
* [docs/SETUP.md](docs/SETUP.md) — что вводить при первой настройке
* [docs/ROADMAP.md](docs/ROADMAP.md) — дорожная карта mvp
* [docs/design/STYLE.md](docs/design/STYLE.md) — как оформляются репозитории

---

## лицензия

лицензия пока не выбрана, репозиторий закрытый.
