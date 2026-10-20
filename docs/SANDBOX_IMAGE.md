# Образ гостевой системы (VM-песочница)

Связано с `docs/ADR_SANDBOX.md`. Образ собирается без root, ставится и работает без прав администратора.

## Что внутри

Debian 12 `minbase` + `images/packages.txt`:

- системное: systemd, udev, dbus, ca-certificates;
- разработка: git, build-essential, python3 (+venv, pip), nodejs + npm, curl;
- утилиты: ripgrep, jq, procps, less, unzip, xz-utils;
- ядро `linux-image-cloud-*` и initramfs; агент-исполнитель `guest_agent.py` как systemd-сервис.

Целевой размер: 150–250 МБ в `rootfs.qcow2.xz`, ~1 ГБ распакованным (диск гостя 4 ГБ, растёт только в оверлее).

## Что НЕ кладём

- Docker и любые демоны сборки, GUI, IDE;
- IDA, graphify, gost — остаются MCP на хосте;
- тяжёлые тулчейны (Rust, JDK, .NET, CUDA) — отдельные «тулпаки» (дополнительный диск), скачиваются по запросу (ещё не сделано);
- ключи API, токены, SSH-ключи пользователя. Агент модели работает на хосте, в госте только исполнитель команд;
- историю `.git` проекта: проект уходит как tar без `.git`, `node_modules`, `.venv`.

## Архитектуры

| Образ | Хосты |
|-------|-------|
| `x86_64` | Intel Mac (HVF), Windows (WHPX), Linux (KVM), любой хост (TCG) |
| `aarch64` | Apple Silicon (HVF) |

Гость и хост всегда одной архитектуры — иначе только TCG и очень медленно.

## Сборка

```bash
images/build.sh x86_64      # нужны mmdebstrap, e2fsprogs, qemu-img, xz, user namespaces
```

Шаги: `mmdebstrap --mode=unshare` → rootfs.tar → в одном user namespace распаковка, наложение `images/overlay`, копирование агента,
извлечение `vmlinuz`/`initrd.img`, `mke2fs -d` → raw → qcow2 → xz. Выход: `vmlinuz`, `initrd.img`, `rootfs.qcow2.xz`, `manifest.part.json` (sha256 + размер).
CI: `.github/workflows/image.yml` по тегу `image-v*` собирает обе архитектуры (aarch64 — на ARM-раннере) и публикует релиз с `manifest.json`.

> Статус: скрипт и workflow написаны, но **ни разу не запускались** (на машине разработки нет mmdebstrap/QEMU).
> Первый реальный прогон — следующий шаг; ожидайте правок (init, ядро, права в user namespace).

## Установка и поставка

```bash
harness sandbox install --source https://github.com/RuttiTuttii/isocode/releases/download/image-v1/manifest.json
harness sandbox install --source /media/usb/harness-bundle    # офлайн: каталог с manifest.json и файлами
```

- Файлы качаются в `~/.harness/images/<arch>.staging`, проверяется sha256, `.xz` распаковывается, затем каталог подменяется атомарно; при ошибке старая установка остаётся.
- Проверяется **целостность**, но не **подлинность**: подпись манифеста (minisign/Ed25519) ещё не реализована — до этого ставить только из доверенного источника.
- Portable QEMU кладётся в `~/.harness/qemu/` (`bin/qemu-system-*`, `qemu-img`) отдельно; автоматическая загрузка QEMU пока не реализована.
- macOS: снять карантин с распакованных бинарников (`xattr -dr com.apple.quarantine ~/.harness/qemu`) — админ не нужен.
- Офлайн-бандл: `manifest.json` + файлы `<arch>-<name>` + portable QEMU одним архивом.

## Что дальше

1. Первый реальный прогон `images/build.sh` и запуск образа в QEMU (Intel Mac — на машине разработки).
2. Загрузка portable QEMU по манифесту; подпись манифеста.
3. Тулпаки и allow-list прокси для сети гостя.
