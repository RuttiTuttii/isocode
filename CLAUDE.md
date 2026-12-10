# isocode: заметки для claude

рабочий файл проекта. обновляй его в конце каждой сессии: что сделано, что сломано, что дальше. план релиза 0.2 лежит в [docs/PLAN_0.2.md](docs/PLAN_0.2.md).

## что это

платформа оркестрации изолированных мультиагентных систем (тема вкр). ядро на python (`src/harness`, cli `harness`), десктоп на tauri + svelte (`ui/`), облачный шлюз на stdlib + sqlite (`server/isocode_cloud.py`).

## карта

```
src/harness/      ядро: cli.py, config, providers/gateway, clarifier, gitbus, sandbox, reviewer, projects, preflight, stream
ui/src/           svelte: Root, components/, lib/ (api.ts зовёт sidecar), mocks/ (фикстуры для браузера)
ui/src-tauri/     оболочка tauri (main.rs, 26 строк)
server/           isocode_cloud.py (гостевой шлюз, обновления, ассеты), deploy/*.sh
sql/schema.sql    схема sqlite проекта
tests/            pytest, 254 теста
docs/             API_CONTRACT, ARCHITECTURE, ROADMAP, PLAN_0.2 и др.
graphify-out/     граф кода (graphify update ., без llm); в git не нужен
```

## окружение

* исходники: `/home/eegor/Проекты/isocode`. копия на маке (`/mnt/mac/Users/glutinosa/Documents/4projects/isocode`) совпадает с этим репозиторием по HEAD, копировать оттуда нечего
* `.venv` в репозитории собран на маке и на linux не работает. тесты гоняй из своего venv:

```bash
# venv вне репозитория
uv venv /tmp/isocode-venv && uv pip install --python /tmp/isocode-venv/bin/python -e '.[dev]'
# тесты без vm e2e: 254 passed, 6 skipped
cd /home/eegor/Проекты/isocode && /tmp/isocode-venv/bin/python -m pytest -q --ignore=tests/test_vm_e2e.py
```

* серверы по ssh: `msk` (10.77.0.1, шлюз isocode-cloud, статика и обновления, caddy), `frankfurt` (13.143.128.114, docker, vpn). статику и обновления раздаём через msk
* публичный адрес шлюза: `https://moscow.fragmentzal.store/isocode/api`, `/healthz` отвечает 200
* на msk шлюз слушает `10.77.0.1:8787`, релизы в `/opt/isocode-cloud/releases/<ts>-<name>`, симлинки `current` и `previous`, данные в `/var/lib/isocode-cloud`, env в `/etc/isocode-cloud/env` (ключи не читать и не печатать)

## правила работы

* `.env` и `/etc/isocode-cloud/env` не открывать
* на продовый шлюз выкатывать только после зелёных тестов и через `server/deploy/deploy.sh` (держит `previous` для отката)
* релиз = тег `v*`, версия приложения берётся из тега (`.github/workflows/release.yml`)
* выпуск одной командой из чистого `main`: `scripts/ship.sh vX.Y.Z` (проверяет, что HEAD = origin/main и ci зелёный, бэкап базы, шлюз через `deploy.sh`, потом тег приложений). `--gateway-only` только шлюз, `--no-gateway` только тег. прод шлюза теперь из `main`, отдельных прод-веток нет
* коммиты conventional, строчные, без эмодзи
* документацию обновляй вместе с кодом: контракт cli в `docs/API_CONTRACT.md`

## журнал

### 2026-10-28

* HEAD `5edd18d` = тег `v0.1.7`, дерево чистое
* аудит и план 0.2: [docs/PLAN_0.2.md](docs/PLAN_0.2.md)
* тесты на linux проходят (254 passed, 6 skipped, без `test_vm_e2e.py`)
* состояние шлюза на msk проверено, работает, гостевая регистрация открыта (`ISOCODE_OPEN_SIGNUP=1`)
* срез 2 (аккаунты и роли на шлюзе) готов локально: `server/isocode_cloud.py`, `tests/test_accounts.py`, спека [docs/ACCOUNTS.md](docs/ACCOUNTS.md). 310 passed, 6 skipped. на msk НЕ выкачен, не закоммичен
* решение по продукту: почт нет, вход по логину, восстановление пароля только через админа (тикет `password_reset`, сброс, временный пароль, `must_change`)
* срез 2b (тикеты и баг-репорты на шлюзе) и `harness account register|login|logout|whoami|password` в ядре готовы локально. **408 passed, 6 skipped** (без `test_vm_e2e.py`). не закоммичено, на msk не выкачено
* **выкачено на msk**: релиз `20261028-accounts` (только `isocode_cloud.py`), `previous` = `20261021184028-chunks`. перед выкаткой снят бэкап базы `/root/isocode-backups/cloud-1793147447.db` на msk, миграция проверена на копии. публичный smoke: healthz 200, `/v1/auth/*` и `/v1/tickets` отвечают по спеке, гостевой `/v1/models` 200. первый админ ещё не создан (пароль вводит сам владелец)
* откат: `ssh msk 'ln -sfn $(readlink /opt/isocode-cloud/previous) /opt/isocode-cloud/current && systemctl restart isocode-cloud'`; новые таблицы в базе откату не мешают
* готово и закоммичено: `harness ticket` и `harness admin` (482 passed, 6 skipped), экраны входа, регистрации, восстановления и смены пароля в ui (`npm run check` 0 ошибок, `test:events` 123 теста, сборка проходит, живой прогон в браузере: сдвиг по фокусу, ошибка, восстановление). описание экранов и флагов превью: [docs/design/AUTH_SCREENS.md](docs/design/AUTH_SCREENS.md)
* на linux `ui/node_modules` пересобран под linux-x64 (rollup и esbuild), на маке нужен `npm ci`. `.claude/launch.json` лежит в репозитории: dev-сервер из другого cwd запускай через `npm run dev` в `ui/` и открывай по url, kill по pid
* не проверено: экраны не гонялись в собранном tauri и против живого шлюза, `ticket submit` из формы восстановления закодирован по контракту
* срез 3 (модели) готов и закоммичен: `harness models list|pull`, `provider test|set|remove` (спека [docs/MODELS.md](docs/MODELS.md)), пикер и экран провайдеров в ui ([docs/design/MODELS_SCREENS.md](docs/design/MODELS_SCREENS.md)). выбор из чата идёт в `worker run --provider --model`, `offline` только без активных провайдеров. 554 passed, 7 skipped, ui: check 0 ошибок, 165 тестов
* парсер без эха значений (`_AccountParser`) стоит на всём дереве cli: неизвестный флаг не печатает свой аргумент, сокращения флагов (`--prov`) отключены, вызывай полными именами
* провайдеры правятся в конфиге открытого проекта; новый проект берёт стартовый конфиг из user_root, поэтому провайдер, добавленный в настройках, в новые проекты не переносится (решение владельца ещё не принято). при открытии раздела «Модель» ядро пингует каждого активного провайдера один раз
* не проверено: против настоящих ollama и openai, в собранном tauri
* **PR #3** (https://github.com/RuttiTuttii/isocode/pull/3, `feat/design-system` -> `main`) открыт, ветка запушена. windows-джоба CI упала на двух тестах прав `0600` (на Windows `stat` отдаёт `0o666`): проверка теперь только при `os.name != "nt"` (`0c11ac0`). Auto-fix включён, приложение само разбудит при падении CI, конфликтах и комментариях. версия `v0.1.8` не выпущена, для релиза нужен тег `v*`
* мак-копия отстаёт: там нужен `git pull`, затем `npm ci` в `ui/` (здесь `node_modules` пересобран под linux-x64)
* открытые решения и хвосты: провайдеры из настроек пишутся только в конфиг проекта (не в `user_root`); панель админа (экран в приложении и страница на msk) не начата; бэкенд для неё готов (`harness admin ...`, `/v1/admin/*`); первый админ на msk не создан (пароль вводит владелец, команда `create-admin` в ACCOUNTS.md); на windows тесты идут 13 минут из-за scrypt в тестах аккаунтов
* известный баг (не починен): повторный `guest login` после `account login` ставит провайдер `isocode-cloud` в `is_active=false` и стирает fallback у гостя
* дальше: экраны входа, регистрации, восстановления и панель админа (приложение и страница на msk), команды `harness admin ...` для панели, реальный список моделей. референс экрана: [docs/design/AUTH_REFERENCE.md](docs/design/AUTH_REFERENCE.md)

### 2026-10-31

* сроки сдвинулись: защита через ~2 недели, нужен минимально рабочий tool-loop, mcp и скиллы. план: [docs/PLAN_TOOLS.md](docs/PLAN_TOOLS.md)
* проверено в коде: у провайдеров нет tool calls (`ChatMessage` это текст), `worker.py` работает через JSON-план. tool-loop пишем текстовым протоколом поверх `Gateway`, адаптеры не трогаем
* срез 1 готов локально, не закоммичен: `src/harness/tools/store.py` (хранилище вывода: заглушки, номера строк с hash, tail, grep, редакция, ANSI), `tests/test_tools_store.py`, 9 тестов
* в план добавлены память (две области, источник и цитата у записи, экран в настройках), поиск по прошлым чатам и раздел «что берём из pi и opencode» (оба MIT, читались выборочно)
* срез 2 частично готов и закоммичен на ветке `feat/tool-loop` (от `feat/design-system`, не запушена): `tools/protocol.py`, `registry.py`, `fs.py` (read, write, edit, grep, glob, list), `shell.py` (run, read_output), `loop.py`, `harness chat` с режимами strict и direct. 622 passed, 7 skipped. не сделано: `show_user`, `ask_user`, `remember`, `recall`, `todo`, git-тулы, `checkpoint`, фоновые `job_*`, `web_fetch`, события в таймлайн, compact
* `chat` ни разу не гонялся против настоящей модели, только на скриптовом шлюзе. LocalSandbox режет каждый поток до 8000 символов, полный вывод в хранилище пока не попадает
* добавлено и закоммичено: `show_user` (копия на стороне ядра, с `kind`, ANSI и sha файла), `ask_user`, `todo_write`, `remember` (цитата принимается как слова пользователя только если она точный кусок его сообщения), `recall`, память в двух областях (`$HARNESS_HOME/memory/global.json`, `<проект>/.harness/memory/project.json`), блок памяти в системном промпте, `harness memory list|add|edit|on|off|rm`. 652 passed, 7 skipped
* не сделано из P0: git-тулы, `checkpoint`, фоновые `job_*`, `web_fetch`, события в таймлайн, compact, `chat_search`. экрана памяти в UI нет, есть только cli
* **первый прогон на настоящих моделях** (2026-10-31, провайдер cheapvibecode, ключ только через `{env:...}`, strict в docker `python:3.12-slim`, сеть none): `deepseek-v4.1-flash` починила баг в тестовом проекте (run, show_user по ссылке, list_dir, read, edit, run, show_user, итог), `gemini-3.8-flash` записала память с проверенной цитатой, сделала recall и todo. по одному прогону на модель
* найдено и исправлено на прогоне: deepseek на втором шаге выдала вызов в нативном формате DSML, цикл принял это за финальный ответ. теперь чужой синтаксис это ошибка формата (`protocol._FOREIGN`), модели возвращается подсказка. `chat` печатает строки `> tool args` по ходу работы
* не проверено: `ask_user` на живой модели, режим direct (классификатор Claude Code заблокировал его прогон, нужен явный запуск владельцем), длинные сессии, слабые локальные модели. нативный tool calling не сделан
* **нативный tool calling** готов и закоммичен: `ToolCallRequest`/`ToolSpec` в `providers/base.py`, перевод истории и схем в openai и anthropic (`wire_messages`, `wire_tools`), ollama отказывает с 400, `Registry.specs()`, ветка `native` в `ChatLoop`, флаг `harness chat --tools auto|native|text`. 670 passed, 7 skipped. на живых моделях (deepseek-v4.1-flash и gemini-3.8-flash через cheapvibecode, strict в docker) задача про баг в тесте прошла в обоих. по одному прогону на модель. anthropic-адаптер проверен только тестами проводки, настоящего anthropic-эндпоинта не было
* **срез 3 (mcp) готов и закоммичен**: `mcp/client.py` (stdio json-rpc, handshake, paging, таймауты, закрытие stdin, SIGTERM, SIGKILL по группе процессов, потолок кадра 16 МБ, хвост stderr в ошибке), `mcp/servers.py` (`$HARNESS_HOME/mcp.json`, ленивый менеджер через Hub, `probe_servers`), `tools/mcp_tools.py` (`tool_search`, `mcp_call`, `mcp_servers`), mcp в `chat` и в `doctor` (массив `mcp`, не влияет на ok). описание: [docs/MCP.md](docs/MCP.md). проверено на `tests/fake_mcp_server.py`. **на настоящем rea проверено владельцем (2026-10-31)**: `harness mcp check` -> `rea: ok, 207 tools` (handshake и paging работают). вызовы `tool_search` и `mcp_call` на rea не гонялись, классификатор Claude Code блокирует запуск `npx` из сессии агента. rea у владельца подключён в `~/.claude.json` командой `npx -y rea-agents@6.5.0 mcp`
* **срез 2 доделан** (все P0-тулы из плана): `tools/git.py` (status, diff, log, commit по явным путям без hooks и без секретов, `checkpoint`/`restore` через ref `refs/isocode/checkpoints/cpN` и временный индекс, restore сначала сохраняет текущее состояние), `tools/jobs.py` (`job_start/status/tail/wait/kill`, живой вывод в `OutputStore.open/append/finish`, `spawn` у `LocalSandbox` и `DockerSandbox`), `tools/web.py` (`web_fetch`, защита от ssrf по ответу dns и на каждом редиректе, флаг `chat --web auto|on|off`, в strict при `network: none` выключен)
* найдено при проверке на настоящем docker: убийство фонового задания убивало только оболочку, `sleep` внутри контейнера оставался. исправлено обходом дерева через `/proc/<pid>/task/<pid>/children` на чистом sh (в `python:slim` нет ни `ps`, ни нужды в `setsid`), тест `test_docker_job_stream_and_kill_reach_the_whole_process_tree` пропускается без docker
* не сделано: `chat_search`, события в таймлайн, compact, счётчик контекста, экран памяти, скиллы (срез 4), UI-сниппеты (срез 5), `job_send` (stdin), `web_search`. dns rebinding в `web_fetch` не закрыт полностью
* **срез 4 (скиллы) готов и закоммичен**: `skills.py` (формат SKILL.md, проверка, статусы on/off/invalid/shadowed, проектный скилл перекрывает пользовательский, блок в промпте под бюджетом 3000 символов, `skill_load` с файлами внутри папки скилла), `tools/inputs.py` (`/skill:имя`, `/команда`, `@файл`), `harness skill list|check|show|on|off`. описание: [docs/SKILLS.md](docs/SKILLS.md). цитаты для `remember` проверяются только по напечатанному, приложенные файлы и скиллы в проверку не входят
* живой прогон скиллов: `/skill:` и `@file` сработали на gemini-3.8-flash. автовыбор: после усиления заголовка блока gemini подгрузила скилл сама, deepseek-v4.1-flash нет (по одному прогону, без базового сравнения для gemini). надёжный способ `/skill:имя`
* не сделано: счётчик контекста по сегментам, compact, `chat_search`, события в таймлайн, экран скиллов и памяти в UI, плашки и сворачиваемые сниппеты (срез 5)
* **счётчик контекста и compact готовы и закоммичены**: `tools/context.py` (сегменты, резерв, оценка символы / 4, `mcp deferred`), `tools/compact.py` (точка разреза без разделения вызова тула и результата, резюме по структуре, списки файлов из вызовов, обновление прошлого резюме), в `ChatLoop`: `context_report`, `compact`, авто-compact перед запросом, откат по ошибке переполнения у провайдера, `usage_log` по видам вызовов (chat и compaction). в `chat`: `/context`, `/compact`, `/compact-model`, `--context-window`, `--auto-compact`, поле `context_window` у провайдера. описание: [docs/CONTEXT.md](docs/CONTEXT.md)
* живой прогон (deepseek-v4.1-flash, окно 4200): авто-compact сработал дважды, факт из первого сообщения пережил резюме (ответ `PLUM-7, deploy host msk`), оценка 3.6k против измеренных 3.7k, compact посчитан отдельной строкой. по одному прогону
* не сделано: плашка выбора модели в приложении (есть терминальная), сегменты и кольцо в UI, кэширование промпта, `chat_search`, события в таймлайн, экран скиллов и памяти, сворачиваемые сниппеты (срез 5). резюме пишет модель того же провайдера, что и чат
* **прошлые чаты готовы и закоммичены**: `tools/chats.py` (чаты пишутся в таблицу `messages` базы проекта с `session_id = chat:xxxxxxxx` и `agent_role = CHAT`, секреты вычищаются, запись до 6000 символов, поиск fts5 по словам как альтернативам, максимум два попадания из чата), тулы `chat_search` и `chat_open` (регистрируются, когда в проекте есть другой сохранённый чат), `harness chats list|search|show|rm`, флаг `chat --history on|off`. описание: [docs/CHATS.md](docs/CHATS.md). живой прогон: новый чат на deepseek-v4.1-flash нашёл факт из предыдущего (`chat_search`, `recall`, `chat_open`), один прогон
* не сделано: `--resume` (продолжить чат), поиск по чатам других проектов, векторный поиск, события в таймлайн, UI (экраны чатов, памяти, скиллов, сегменты контекста, плашка compact, сворачиваемые сниппеты)
* дальше: UI (срез 5), срез 3 (mcp stdio, rea внешним сервером), срез 4 (скиллы), срез 5 (ui)

### 2026-12-06

* PR #6 (tool calls через гостевой шлюз) и PR #7 (base url с версией, `thought_signature` Gemini) слиты в `main`
* ключ cheapvibecode кончился, гостевая квота на msk на нём же, поэтому гостевой режим сейчас отвечает ошибкой апстрима, хотя `healthz` говорит `upstream_configured: true` (проверяется только наличие ключа). шлюз не трогали
* живые прогоны теперь на бесплатном ключе Google AI Studio (проект isocode). лимиты free tier: `gemini-3.5-flash-lite` и `gemini-3.1-flash-lite` 15 rpm и 500 запросов в день, `gemini-4-hydrogen` и `gemini-3.8-flash` 5 rpm и 20 в день. для прогонов брать `gemini-3.5-flash-lite`. провайдер: `--protocol openai --base-url https://generativelanguage.googleapis.com/v1beta/openai`
* ветка `feat/agent-ecosystem`, собрана из трёх веток субагентов (sonnet) и фикса #7:
  * вход через ChatGPT (`harness chatgpt login|logout|status|models`, протоколы `chatgpt` и `openai-responses`), порт из microsoft/FreeHand (MIT), описание [docs/CHATGPT.md](docs/CHATGPT.md). это официальный self-serve флоу OpenAI для опенсорс-приложений, isocode регистрируется своим приложением. **вживую не проверялся**: у владельца нет подписки ChatGPT
  * mcp: streamable http, формат записи Claude Code (`type`, `url`, `headers`, `${VAR:-default}`), `mcp import claude|codex`, `mcp trust|untrust` для проектного `.mcp.json`, серверы включённых плагинов. старый транспорт sse не поддержан. [docs/MCP.md](docs/MCP.md)
  * скиллы ищутся в `~/.claude/skills`, `~/.agents/skills`, `~/.codex/skills` и проектных `.claude/skills`, `.agents/skills`, корни выключаются `harness skill roots off ID`. проектные корни включены по умолчанию, как в Claude Code
  * плагины и маркетплейсы в формате Claude Code и Codex: `harness plugin marketplace add|list|update|remove`, `plugin install|uninstall|enable|disable|show|list`, `plugin import claude`. из плагина берутся скиллы, команды и mcp-серверы, хуки и агенты нет. [docs/PLUGINS.md](docs/PLUGINS.md)
* живые прогоны на `gemini-3.5-flash-lite` (по одному): `write_file` и `read_file` в direct, `tool_search` и `mcp_call` к DeepWiki по http, `/skill:game-design-constraints` из `~/.claude/skills`. `mcp import claude|codex --dry-run` на настоящих конфигах владельца: 5 и 2 сервера
* тесты: 978 passed, 7 skipped (без `test_vm_e2e.py`). ui: check 0 ошибок, `test:events` 205, сборка проходит
* не проверено: вход через ChatGPT и `/responses` на настоящем OpenAI, маркетплейсы с настоящего GitHub (тесты на локальных git-репозиториях), ui для плагинов и входа через ChatGPT (экранов нет, есть только cli и контракт)
* openrouter (бесплатный ключ, free tier): из 14 бесплатных моделей с тулами 10 вызвали тул правильно, `stealth/tinsel-alpha` 403, `liquid/lfm-3-1.7b` и обе gemma 4 отказали 429 у апстрима. задачу «deepwiki по http, запись notes.md, чтение» целиком сделали `nvidia/nemotron-3-ultra-550b-a55b:free` (21 с, 4 вызова), `nvidia/nemotron-3.5-lightning:free` (28 с) и `openrouter/free` (52 с, роутер выбрал модель Nvidia). провайдер: `--protocol openai --base-url https://openrouter.ai/api/v1`
* `mcp_call` принимает имя тула с префиксом своего сервера (`deepwiki.ask_wiki_question`): так его печатает `tool_search`, и модель за `openrouter/free` передала имя целиком

### 2026-12-07

* релиз **v0.2.0** (PR #10, тег на `ce717d8`): каталог готовых mcp-серверов (playwright для browser use, chrome-devtools, deepwiki, context7, github) в cli (`mcp catalog`, `mcp add --from-catalog ID`) и в настройках, http-форма и импорт из Claude Code и Codex в панели mcp, экран плагинов и маркетплейсов, сборка linux x64 (AppImage и deb на ubuntu-22.04) с апдейтами `linux-x86_64`
* ошибка тула (mcp `isError`) больше не открывает breaker сервера, отказ провайдера (429 и т.п.) завершает ход без падения
* release-прогон: ci и сборки на 4 платформах зелёные, релиз на GitHub (pre-release) с exe, portable zip, двумя dmg, AppImage и deb. шлюз на msk отдаёт 0.2.0 клиенту 0.1.8 для windows, darwin aarch64 и x86_64, linux x86_64
* смоук AppImage из release-артефакта без gui: вшитый sidecar отвечает, `mcp add --from-catalog playwright` и `deepwiki`, `mcp check`: playwright 25 тулов через npx, deepwiki 3 тула по http
* не проверено: живой чат на моделях после сборки (ключи AI Studio и OpenRouter лежали в /tmp и пропали после перезагрузки), запуск gui AppImage, установка deb, гостевой режим и регистрация (апстрим шлюза без денег до пополнения)

### 2026-12-07, проверка windows-релиза

* `.github/workflows/verify-windows-release.yml` и `scripts/check_app.mjs`: опубликованный релиз (по умолчанию последний) скачивается с GitHub и гоняется на чистых windows-2022 и windows-2025. решает portable zip (пользователь: «нужно чтобы работала именно portable сборка»), установщик, апгрейд с прошлого релиза и предложение обновления на шлюзе информационные (`continue-on-error`). запуск: `gh workflow run verify-windows-release -f tag=v0.2.0`
* проверка окна: webview2 открывается с портом отладки (переменная окружения и политика `HKCU\Software\Policies\Microsoft\Edge\WebView2\AdditionalBrowserArguments`), через порт читается первый экран, `plugin:app|version` и вызов ядра через `plugin:shell|execute` (`--help`, `init`). на windows-2025 (webview2 158) порт не открывается ни так, ни так: там проверка смотрит, что окно само запустило `harness.exe` дочерним процессом, а версию берёт из exe
* v0.2.0: portable на обоих раннерах поднимается, версия 0.2.0, ядро отвечает; апгрейд 0.1.8 -> 0.2.0 установщиком и чистая установка проходят, шлюз предлагает 0.2.0 клиенту 0.1.8. на настоящей windows 10 и без webview2 не проверялось (раннеров windows 10 нет)

### 2026-12-07, квота гостя и одна модель

* гостевой токен `guest:626aeec3` упёрся в дневные 50 000 токенов: 15 запросов за сегодня = 54 215 токенов, при этом апстрим clodex списал всего 0.068 ₽. лимиты подняты в `/etc/isocode-cloud/env`: `ISOCODE_SIGNUP_QUOTA=10000000`, `ISOCODE_SIGNUP_DAILY=1000000`; у существующих гостевых токенов в базе `quota_total` и `daily_limit` обновлены теми же значениями (8 строк). бэкапы env: `env.bak-20261207143609` и `env.bak-quota-*`, сервис перезапущен
* в `ISOCODE_MODELS` оставлена одна модель `deepseek-v4.1-flash-1017` (просьба из оборванного чата): на clodex отвечает `pong` и делает tool call `read_file`. публичная проверка `https://moscow.fragmentzal.store/isocode/api`: новый гость получает 10 000 000 / 1 000 000, `/v1/models` отдаёт только её, чат отвечает 200
* расхождение в учёте: у `guest:626aeec3` `tokens.used=79 254`, а сумма `usage_log` 297 580 (у `guest:7b570266` — 0 против 132 216). дневной `day_used` при этом сходится с логами. не чинил, причина не найдена
* дефолты в коде не менял: `docs/GATEWAY.md` и `docs/ACCOUNTS.md` всё ещё описывают 200 000 / 50 000; для новых установок нужен отдельный PR

### 2026-12-09, субагенты в чате

* ветка `feat/chat-subagents`: тул `agent_run` (`explore` и `general`), параллельный запуск нескольких вызовов из одного ответа с лимитом `agents.max_parallel` / `--max-agents` (1..16, по умолчанию 3), токены дочерних в `usage_log` видом `agent`, события `agent_started` и `agent_finished` и `agent_id` у событий дочернего, блок агента в ui, настройка «Агенты одновременно». описание: [docs/AGENTS.md](docs/AGENTS.md)
* проверено только на скриптовом шлюзе, живых прогонов на моделях не было. лимит агентов сверху ограничен пулом шлюза (`concurrency.default_limit`, `max_concurrency` провайдера)

### 2026-12-09, расширенный набор тулов

* ветка `worktree-agent-af7dda22fa316b54e` от `feat/demo-ready` (`ImagePart` пришёл из `feat/chat-attachments`, уже слитой в demo-ready; рабочее дерево сначала стояло на main и было переставлено на demo-ready). новые тулы, полный список с лимитами в [docs/TOOLS.md](docs/TOOLS.md): `multi_edit` (все правки проверяются до записи, ошибка с номером), `apply_patch` (свой разбор unified diff, без бинаря `patch`, создание, удаление, правка, полная проверка перед записью), `move_path` и `delete_path` (`.git`, `.harness`, секреты защищены, каталог только с `recursive=true`, симлинк двигается и удаляется сам), `diagnostics` (ruff или проверка синтаксиса через `ast`, tsc, go vet, cargo check через runner чата), `web_search` (html DuckDuckGo, без ключей, один запрос без повторов, те же правила и флаг `--web`, что у `web_fetch`), `todo_read`
* `read_file`: `offset` и `limit`, картинки (png, jpeg, gif, webp, до 5 МБ, 4 за шаг) уходят модели отдельным сообщением после результатов тулов (`ToolContext.images`, цикл забирает их сам), при отказе провайдера про изображения подставляется текстовая заглушка с размером и ход продолжается; pdf как текст при установленном `pypdf` (extra `pdf`), иначе понятный отказ
* `explore` получает `web_search`, `diagnostics` и `read_output` (без него вывод диагностики было бы нечем читать), правящих тулов нет; у дочерних `todo_read` тоже закрыт
* иконки и метка «читает» в ui для новых тулов, тест в `ui/scripts/chat.test.ts`
* тесты: 1139 passed, 9 skipped (без `test_vm_e2e.py`). ui: check 0 ошибок, `test:events` 249
* проверено живьём: `web_search` против настоящего html.duckduckgo.com (парсер дал 3 результата с заголовками, url и сниппетами), `diagnostics` через `LocalSandbox` на этом репозитории (ruff). картинка и pdf только на фикстурах: на настоящих моделях с vision `read_file` по картинке не гонялся, anthropic-путь (user-сообщение с картинкой после tool_result) проверен только по коду адаптера, `pypdf` в окружении не стоит (тест на подмене модуля)
* не проверено: прогон новых тулов на живой модели, `diagnostics` в docker и wasi (в wasi нет `ruff`, но есть `python`, ожидается синтаксическая проверка), `web_search` при блокировке DuckDuckGo (ветки 202 и капчи только на фикстурах)

### 2026-12-09, код-режим чата

* ветка от `feat/demo-ready`: `run_script` (python-скрипт зовёт тулы как функции), включается только переключателем (`chat.code_mode`, `--code-mode on|off`, `/code-mode`, настройки -> Контекст), по умолчанию выключен и ничего не меняет в тулах и промпте. описание и модель угроз: [docs/CODE_MODE.md](docs/CODE_MODE.md)
* скрипт идёт в отдельном процессе с пустым окружением, мост json-строк по stdin и stdout, каждый вызов тула возвращается в ядро через тот же `Registry`. в docker это `docker exec -i` в контейнере сессии; во встроенной wasm-песочнице и в direct это CPython в wasmtime без проекта, мост на fifo (`os.mkfifo`, свой `Engine` на скрипт, замены asyncio и потоков без потоков в госте); запасной локальный `python -I` только без файлов wasm, а упакованный sidecar запускает скрытую команду `harness codemode-worker`. vm и Windows без docker отказывают с причиной
* код: `tools/codemode.py`, `StdioProcess` и `spawn_stdio` в `sandbox/runner.py`, `ChatLoop.set_code_mode`, `observed_call`, события `script_started`, `script_finished`, `code_mode_changed`, `script_id` у вызовов; ui: `ScriptBlock`, метка «код» в композере, демо по слову «скрипт»
* проверено: тесты моста, ошибок, таймаута, потолка вызовов, стопа, пустого окружения, выключенного режима, docker (файл вне проекта недоступен, нет сети, после таймаута в контейнере не остаётся дочерних процессов); ui check и test:events
* проверено на настоящем wasmtime (linux): изоляция гостя, остановка fifo без взаимной блокировки, параллельная пачка. не проверено: Windows (именованные каналы через `_winapi` не пробовал, там честный отказ), сборка PyInstaller с `codemode-worker` (проверен запуск через `python -m harness`), живые модели (native и text), `--mode strict` с настоящим образом isocode, подтверждение direct в собранном приложении, поведение `stop` во время долгого `run` внутри скрипта
* в слэш-палитру событий добавлен builtin `code-mode`, тест списка builtin обновлён
### 2026-12-09, к защите: лимиты шлюза и живые прогоны

* шлюз на msk под показы (просьба владельца «чтобы хватило на 20 тестов показов»): `ISOCODE_CONCURRENCY=12`, `ISOCODE_SIGNUP_QUOTA=30000000`, `ISOCODE_SIGNUP_DAILY=10000000`, `ISOCODE_GUEST_IP_DAILY=15000000`, `ISOCODE_GLOBAL_DAILY=20000000` (общий дневной пул гостей был 3 000 000 и резал квоту нового гостя до 3M). гостям в базе (`tokens.kind='guest'`, 10 строк) подняты `quota_total` и `daily_limit`. бэкап базы `/root/isocode-backups/cloud-1796792043-demo-quota.db`, бэкапы env `env.bak-*-demo`, `env.bak-*-pools`
* clodex: 15 одновременных запросов на ключ проходят, с 16-го ответ 429 `Too many concurrent requests` (замер пачками 1/4/8/16/24), отсюда 12 слотов шлюза. `deepseek-v4.1-flash-1017` часто держит первый запрос 45-60 с, следующие 2-3 с; таймаут ответа модели в ядре поднят с 60 до 180 с (`CHAT_TIMEOUT_S`), иначе падали субагенты и финальный ответ
* PR #14 (markdown) и PR #15 (мини-шелл и pip во wasi, лимиты ресурсов, субагенты, `send_file`, вложения) слиты
* живые прогоны через гостевой шлюз (deepseek-v4.1-flash-1017, direct, по одному): два explore-агента параллельно, починка бага, `send_file` с карточкой (222 с); новые тулы `multi_edit`, `delete_path`, `web_search`, `diagnostics` (27 с); code mode в wasm: шесть правок одним скриптом из 14 вызовов. после первого прогона code mode в описание `run_script` добавлено, что у скрипта нет файлов проекта и что функции возвращают одну строку, `read_output` принимает заглушку `run` целиком
* `harness files open` не открывает файлы с битом +x (macOS `open` запустил бы их в Terminal), mime в `send_file` из встроенной таблицы, а не из реестра windows

### 2026-12-10, qa-проход и терминальный чат

* восемь haiku-агентов прогнали зоны чёрным ящиком (тулы, фичи чата, cli, песочницы, ui и события, шлюз локально, терминал, базовые механики). итог и список того, что не работает: [docs/STATUS.md](docs/STATUS.md)
* ветка `fix/qa-pass`: терминальный чат (`tools/repl.py`, [docs/REPL.md](docs/REPL.md)), стоп без ожидания ответа модели (`ChatLoop._ask_model`), пометка остановленного запроса в истории, `sandbox/guard.py` (возврат `config.yaml`, `secrets.env`, `.git/config`, хуков после команд wasm и docker), защищённые пути в мини-шелле wasm, docker от uid владельца и tmpfs поверх `.harness`, маскировка значений `.env` в выводе тулов (`tools/secretmask.py`), проверка содержимого в `git_commit`, починка `checkpoint` после `harness init`, шлюз (последнее значение `X-Forwarded-For`, закрытие соединения при непрочитанном теле, json 500)
* тесты: 1246 passed, 8 skipped (без `test_vm_e2e.py`, с `HARNESS_WASI_DIR=build/wasi-assets` для worktree)
* вложения и `send_file` не входят в `v0.2.0`: владелец их не видел в приложении. нужен релиз после слияния
* шлюз на msk не трогали; правки шлюза надо переносить поверх `feat/model-multipliers` перед выкаткой
* **выкачено на msk**: релиз `20261210-qa-hardening` из ветки `fix/gateway-qa-prod` (`fix/gateway-model-fallback`, на которой был прод, плюс cherry-pick 98b87f5: последнее значение `X-Forwarded-For`, закрытие соединения при непрочитанном теле, json 500). `previous` = `20261207-model-fallback`. бэкап базы `/root/isocode-backups/cloud-1796866943-qa.db`. перед выкаткой 892 passed на этой ветке. смоук: healthz 200, updates 200, 401 без токена и следующий запрос в том же соединении 200, гостевой `harness guest login` и чат через прод ответили
* тег `v0.3.0` на `d6e4042` (main после #17 и #18): вложения, `send_file`, терминальный чат, правки qa
* `feat/model-multipliers`, `fix/gateway-model-fallback` и `fix/gateway-qa-prod` слиты в main (множители моделей и reasoning effort вместе с вложениями, субагентами и code mode). при слиянии субагенты получили effort и цены родителя, их токены теперь взвешиваются множителем модели
* в worktree editable-установка venv смотрит в основной checkout: `python -c` из worktree берёт код основного дерева, pytest берёт `src` worktree через `pythonpath`

## как работаю с субагентами

* бэкенд делают haiku 5.5 на xhigh, код и тесты пишут разные агенты: тестовый не читает реализацию, кодовый не читает тесты
* результат проверяю сам: прогон тестов, чтение security-мест, граф (`graphify update .`)
* тяжёлый фронтенд по стилю можно отдать Gemini Argon через скилл agy-subagent (без доступа к коду, только скриншоты и описание), картинки через gemini-image, чаты не удалять
* осторожно с `pkill -f` в bash-вызове: шаблон совпадает с самой командой и убивает оболочку, убивать по pid
