# установка и первая настройка: что вводить

приложение: `ui/src-tauri/target/release/bundle/macos/IsoCode.app` (Intel x86_64, без подписи: при первом открытии сделай правый клик и выбери «Открыть»). внутри лежит ядро `harness`, ставить Python не нужно. нужен git и, для изоляции, Docker или Podman.

---

## мастер, шаг за шагом

| шаг | поле | значение |
|---|---|---|
| проект | путь к проекту | абсолютный путь к git-репозиторию, например `/Users/you/work/myapp` (должен быть репозиторий с коммитом) |
| модель | провайдер | `Другой, OpenAI-совместимый` (для прокси вроде твоего) или OpenAI, Anthropic, Ollama |
| модель | адрес api | для своего прокси `https://ru.cheapvibecode.ru` (без `/v1`, ядро добавляет сам); у OpenAI и Anthropic адрес по умолчанию уже стоит и его можно заменить |
| модель | модель | например `deepseek-v4.1-flash` (дёшево, контекст 1M) |
| модель | параллельных запросов | `3` (прокси такого типа не держат больше; предел общий для всех процессов харнеса, хранится в `.harness/slots`) |
| модель | ключ | твой `sk-cvc-…` (уходит в `.harness/secrets.env`, права 0600, в `config.yaml` и в git не попадает) |
| среда | проверка | нужен контейнерный исполнитель и ответ провайдера |
| песочница | образ | `isocode/sandbox:0.1`, кнопка «Загрузить» качает с `https://fragmentzal.store/isocode/sandbox/manifest.json` |

другие провайдеры в списке: OpenAI (`https://api.openai.com`), Anthropic (`https://api.anthropic.com`), Ollama (`http://localhost:11434`, ключ не нужен).

---

## что появится в проекте
- **`config.yaml` (в `.gitignore`):** провайдер с `api_key: "{env:CHEAPVIBECODE_API_KEY}"`, `default_model`, блок `sandbox`.
- **`.harness/harness.db` и `.harness/secrets.env`:** всё под `.harness/`, оно в `.gitignore`.
- **worktree задач:** в `.harness/worktrees/<id>`.

---

## та же настройка без интерфейса
```bash
harness init --root . --json
echo "$CHEAPVIBECODE_API_KEY" | harness provider add --root . --name cheapvibecode \
  --base-url https://ru.cheapvibecode.ru --model deepseek-v4.1-flash --max-concurrency 3 --key-stdin
harness doctor --root . --json
harness sandbox image pull --root .
```

---

## образ песочницы: что нужно сделать тебе один раз
1. **сборка:** собери на машине с Docker `scripts/build-sandbox-image.sh arm64 amd64` (минимальный Alpine, ≈100 мб на диске, ≈26 мб при загрузке).
2. **публикация:** выложи на vps `scripts/publish-sandbox-image.sh` (сухой прогон), затем `--yes`. параметры по умолчанию: хост `msk`, каталог `/var/www/fragmentzal.store/isocode/sandbox`.
3. **раздача по https:** на vps отдавай каталог статикой по https (nginx-фрагмент в `docs/SANDBOX_IMAGES.md`). проверка: `curl -fsSL https://fragmentzal.store/isocode/sandbox/manifest.json`.
4. **защита от подмены:** впиши дайджест архива в `sandbox.image_sha256` (его печатает скрипт сборки).

---

## сборка приложения заново
```bash
python3 -m venv .venv && .venv/bin/pip install -e . pyinstaller   # один раз
scripts/build-binary.sh                                             # ядро -> ui/src-tauri/binaries/harness-<triple>
cd ui && npm ci && npx tauri build --bundles app                    # нужен Rust (rustup)
```
для Apple Silicon добавь цель: `rustup target add aarch64-apple-darwin`, `TARGET_TRIPLE=aarch64-apple-darwin scripts/build-binary.sh` на arm-машине, `npx tauri build --target aarch64-apple-darwin`.

---

## ключ из чата
ключ, который ты передал, использовался только для тестового прогона через переменную окружения и нигде не записан. если он больше не нужен, отзови его в кабинете провайдера.
