# образы песочницы

команды исполнителя выполняются в контейнере с минимальным Linux: Alpine 3.20, python3, pytest, git, make (≈100 МБ на диске, ≈26 МБ при загрузке), сеть выключена, `--cap-drop ALL`, `no-new-privileges`, лимиты процессов и памяти, worktree смонтирован в `/workspace`. описание: `docker/sandbox/Dockerfile`, образ называется `isocode/sandbox:0.1`.

---

## как образ попадает к пользователю

```
сборка (у вас)          хостинг (ваш VPS)                      пользователь
scripts/build-...sh --> https://fragmentzal.store/isocode/     harness sandbox image pull
  tar.gz + manifest      sandbox/{manifest.json,*.tar.gz}  -->  скачать, сверить sha256, docker load
```

1. **собрать:** нужен docker или podman. `scripts/build-sandbox-image.sh arm64 amd64` даёт `dist/sandbox/manifest.json` и по одному `isocode-sandbox-0.1-<arch>.tar.gz`.
2. **выложить:** `scripts/publish-sandbox-image.sh` (сухой прогон), `scripts/publish-sandbox-image.sh --yes` (загрузка по ssh на хост `msk`, каталог `/var/www/fragmentzal.store/isocode/sandbox`; переопределяется `SSH_HOST` и `REMOTE_DIR`). сначала уходят архивы, манифест последним.
3. **раздать:** достаточно статических файлов по https. минимальный nginx:
   ```nginx
   location /isocode/sandbox/ {
       alias /var/www/fragmentzal.store/isocode/sandbox/;
       add_header Cache-Control "no-cache";   # манифест всегда свежий
       types { application/json json; application/gzip gz; }
   }
   ```
4. **пользователь:** мастер настройки (шаг «Песочница») или `harness sandbox image pull`. адрес берётся из `sandbox.image_url` в `config.yaml` (по умолчанию `https://fragmentzal.store/isocode/sandbox/manifest.json`).

---

## доверие

манифест и архив лежат на одном хосте, поэтому sha256 из манифеста защищает от битой загрузки, но не от компрометации хоста. для настоящей защиты зафиксируйте дайджест в конфиге: `sandbox.image_sha256` (или `--sha256`), он сильнее манифеста. архив проверяется до `docker load`, при несовпадении Docker его не видит.

---

## про «крошечное ядро Linux»

идея разумная, но это следующая ступень, а не замена. образы OCI работают везде, где есть Docker или Podman, и именно их доставляет текущая схема. собственное ядро плюс rootfs имеет смысл как микро-ВМ: своё ядро даёт изоляцию сильнее общего ядра контейнеров, старт 100–200 мс. цена: свой гипервизорный слой на каждую ОС (Virtualization.framework на macOS, KVM/Firecracker на Linux, WSL2/Hyper-V на Windows), контейнеры на macOS и так живут внутри такой ВМ. интерфейс `SandboxRunner` (`src/harness/sandbox/types.py`) уже изолирует бэкенд: микро-ВМ добавляется как третий бэкенд рядом с `docker` и `local`, формат манифеста (arch, file, sha256) годится и для образов ядра и rootfs, достаточно добавить поле `kind`.

---

## что проверено

на Intel Mac (colima 0.10.3 с `--vm-type vz`, Docker CLI 29.9.1, ставятся бинарными релизами без Homebrew):

* **сборка образа:** `scripts/build-sandbox-image.sh amd64` — архив 26 МБ, на диске 98 МБ;
* **полный круг доставки:** образ удалён, `harness sandbox image pull` скачал по http, сверил sha256 и загрузил; неверный дайджест отклонён до `docker load`;
* **запуск на docker-бэкенде:** `harness worker run --backend docker` с реальной моделью (`deepseek-v4.1-flash`): 3 узла, 3 коммита, `python -m pytest -q` выполнялся внутри Alpine (на хосте pytest нет), контейнеры после прогона не остаются;
* **тесты распределения без Docker:** `tests/test_image.py`.

не проверено: арм-сборка (`arm64`), публикация на `fragmentzal.store` (ничего не загружалось на VPS), Linux и Windows. Colima по умолчанию монтирует домашний каталог в ВМ, поэтому worktree должен лежать под `$HOME`.
