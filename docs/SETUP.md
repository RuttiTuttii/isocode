# Установка и первая настройка: что вводить

Приложение: `ui/src-tauri/target/release/bundle/macos/IsoCode.app` (Intel x86_64, без подписи: при первом открытии правый клик, «Открыть»). Внутри лежит ядро `harness`, ставить Python не нужно. Нужен git и, для изоляции, Docker или Podman.

## Мастер, шаг за шагом

| Шаг | Поле | Значение |
|---|---|---|
| Проект | Путь к проекту | абсолютный путь к git-репозиторию, например `/Users/you/work/myapp` (должен быть репозиторий с коммитом) |
| Модель | Провайдер | `Другой, OpenAI-совместимый` (для прокси вроде вашего) или OpenAI, Anthropic, Ollama |
| Модель | Адрес API | для своего прокси `https://ru.cheapvibecode.ru` (без `/v1`, ядро добавляет сам); у OpenAI и Anthropic адрес по умолчанию уже стоит и его можно заменить |
| Модель | Модель | например `deepseek-v4.1-flash` (дёшево, контекст 1M) |
| Модель | Параллельных запросов | `3` (прокси такого типа не держат больше; предел общий для всех процессов харнеса, хранится в `.harness/slots`) |
| Модель | Ключ | ваш `sk-cvc-…` (уходит в `.harness/secrets.env`, права 0600, в `config.yaml` и в git не попадает) |
| Среда | проверка | нужен контейнерный исполнитель и ответ провайдера |
| Песочница | образ | `isocode/sandbox:0.1`, кнопка «Загрузить» качает с `https://fragmentzal.store/isocode/sandbox/manifest.json` |

Другие провайдеры в списке: OpenAI (`https://api.openai.com`), Anthropic (`https://api.anthropic.com`), Ollama (`http://localhost:11434`, ключ не нужен).

## Что появится в проекте
- `config.yaml` (в `.gitignore`): провайдер с `api_key: "{env:CHEAPVIBECODE_API_KEY}"`, `default_model`, блок `sandbox`.
- `.harness/harness.db` и `.harness/secrets.env` (всё под `.harness/`, оно в `.gitignore`).
- Worktree задач в `.harness/worktrees/<id>`.

## Та же настройка без интерфейса
```bash
harness init --root . --json
echo "$CHEAPVIBECODE_API_KEY" | harness provider add --root . --name cheapvibecode \
  --base-url https://ru.cheapvibecode.ru --model deepseek-v4.1-flash --max-concurrency 3 --key-stdin
harness doctor --root . --json
harness sandbox image pull --root .
```

## Образ песочницы: что нужно сделать вам один раз
1. Собрать на машине с Docker: `scripts/build-sandbox-image.sh arm64 amd64` (минимальный Alpine, ≈100 МБ на диске, ≈26 МБ при загрузке).
2. Выложить на VPS: `scripts/publish-sandbox-image.sh` (сухой прогон), затем `--yes`. Параметры по умолчанию: хост `msk`, каталог `/var/www/fragmentzal.store/isocode/sandbox`.
3. На VPS отдавать каталог статикой по https (nginx-фрагмент в `docs/SANDBOX_IMAGES.md`). Проверка: `curl -fsSL https://fragmentzal.store/isocode/sandbox/manifest.json`.
4. Для защиты от подмены впишите дайджест архива в `sandbox.image_sha256` (его печатает скрипт сборки).

## Сборка приложения заново
```bash
python3 -m venv .venv && .venv/bin/pip install -e . pyinstaller   # один раз
scripts/build-binary.sh                                             # ядро -> ui/src-tauri/binaries/harness-<triple>
cd ui && npm ci && npx tauri build --bundles app                    # нужен Rust (rustup)
```
Для Apple Silicon добавьте цель: `rustup target add aarch64-apple-darwin`, `TARGET_TRIPLE=aarch64-apple-darwin scripts/build-binary.sh` на arm-машине, `npx tauri build --target aarch64-apple-darwin`.

## Ключ из чата
Ключ, который вы передали, использовался только для тестового прогона через переменную окружения и нигде не записан. Если он больше не нужен, отзовите его в кабинете провайдера.
