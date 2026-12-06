# установка и первая настройка: что вводить

приложение: `ui/src-tauri/target/release/bundle/macos/IsoCode.app` (Intel x86_64, без подписи: при первом открытии сделай правый клик и выбери «Открыть»). внутри лежит ядро `harness`, ставить Python не нужно. нужен git и, для изоляции, Docker или Podman. на linux x64 ставь AppImage или deb из релиза, подробности в [LINUX.md](LINUX.md).

---

## первый запуск: два шага

мастер короткий и ничего не спрашивает про папки. проект создаётся потом, уже внутри рабочего места.

| шаг | что происходит |
|---|---|
| компьютер | проверка. видно только то, что мешает: нет git (кнопка «Скачать Git», портативный, без прав администратора), нет имени и e-mail для коммитов (два поля), нет места, не отвечает сеть. «можно улучшить»: образ песочницы, мало места, нет Docker. без git можно идти дальше («Дальше без git»), приложение напомнит в диалоге проекта |
| модель | гость подключается сам. «Другие способы»: свой ключ (`Anthropic` или OpenAI-протокол, адрес api, модель, ключ) или локальная модель (Ollama, LM Studio, адрес `http://localhost:11434`, ключ не нужен) |

модель и ключ первого запуска ложатся в папку ядра `~/.harness` (`config.yaml` и `.harness/secrets.env`, права 0600). каждый новый проект получает из неё провайдеров и ключи в свой `config.yaml`. образ песочницы: `isocode/sandbox:0.1`, кнопка «Загрузить образ» на шаге «Компьютер» качает с `sandbox.image_url`.

## проекты

в левой колонке рабочего места переключатель проектов (`Ctrl+O` или `⌘O`), «Новый проект» (`Ctrl+Shift+N` или `⌘⇧N`): название, папка (по умолчанию `~/IsoCode/<название>`), флажок «Инициализировать git». существующая папка открывается как проект: репозиторий как есть, остальное получает репозиторий и первый коммит с тем, что там лежит. список проектов лежит в `~/.harness/projects.json`; «Убрать из списка» не трогает диск.

---

## что появится в проекте
- **`config.yaml` (вне репозитория):** провайдер с `api_key: "{env:CHEAPVIBECODE_API_KEY}"`, `default_model`, блок `sandbox`. проекты из приложения скрывают его и `.harness/` через `.git/info/exclude`, `harness init` пишет в `.gitignore`.
- **`.harness/harness.db` и `.harness/secrets.env`:** всё под `.harness/`, оно не попадает в репозиторий.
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
