# linux: установка и автообновление

> ограничения: только x86_64. сборка идёт на ubuntu 22.04 (glibc 2.35), на более старых дистрибутивах AppImage не запустится. пакеты не подписаны, подписан только файл обновления. на реальном релизном пайплайне путь обновления для linux ещё не прогонялся.

## что в релизе

| файл | что это |
|---|---|
| `IsoCode_<версия>_amd64.AppImage` | один исполняемый файл, ядро `harness` внутри, python ставить не нужно |
| `IsoCode_<версия>_amd64.deb` | пакет для debian и ubuntu, ставит приложение в `/usr` |

обоим нужен git. для изоляции кода агентов нужен Docker или Podman, без них работает встроенная песочница (python и pytest).

## запуск

```bash
# сделать файл исполняемым
chmod +x IsoCode_*_amd64.AppImage
# запустить
./IsoCode_*_amd64.AppImage
```

```bash
# debian, ubuntu: поставить пакет
sudo apt install ./IsoCode_*_amd64.deb
```

на Arch и других дистрибутивах без apt берётся AppImage. если AppImage ругается на FUSE, поставь `fuse2` (Arch) или запускай с распаковкой:

```bash
# запуск без FUSE
APPIMAGE_EXTRACT_AND_RUN=1 ./IsoCode_*_amd64.AppImage
```

окну нужны webkit2gtk-4.1 и gtk3. в AppImage они упакованы, для deb ставятся как зависимости.

## автообновление

* обновляется только AppImage. приложение раз в запуск спрашивает шлюз `GET /v1/updates/linux/x86_64/<версия>`, скачивает новый AppImage, проверяет подпись ключом из `tauri.conf.json` и заменяет файл, из которого запущено
* файл должен лежать там, где у пользователя есть право записи (домашняя папка, `~/Applications`), иначе замена не удастся
* deb не обновляется сам: поставь новый пакет поверх старого
* в манифесте шлюза платформа `linux-x86_64`, файл `IsoCode_<версия>_amd64.AppImage`, подпись из `.AppImage.sig`. путь загрузки тот же, что у windows и macos, описан в [GATEWAY.md](GATEWAY.md)

## сборка на arch

на Arch (gdk-pixbuf 2.44 на glycin) AppImage без подготовки не собирается: плагин gtk для linuxdeploy копирует `/usr/lib/gdk-pixbuf-2.0/2.10.0/loaders`, а такой папки в системе нет, и сборка падает с `ERROR: Failed to run plugin: gtk`. обход без root: поддельный `gdk-pixbuf-2.0.pc`, где `gdk_pixbuf_binarydir` указывает на временную папку с пустыми `loaders/` и `loaders.cache`, и `PKG_CONFIG_PATH` на неё. образ получается на 140 МБ, потому что внутрь кладутся библиотеки Arch. в релиз такой AppImage не идёт, релизный собирает ubuntu 22.04 в CI. `NO_STRIP=true` стоит выставлять, если linuxdeploy падает на strip с новыми библиотеками (на этой машине без него тоже падал только плагин gtk, влияние strip отдельно не проверялось).

## сборка локально

```bash
# зависимости tauri 2 на ubuntu или debian
sudo apt-get install -y libwebkit2gtk-4.1-dev libayatana-appindicator3-dev librsvg2-dev libssl-dev libxdo-dev libgtk-3-dev patchelf
# ядро одним файлом и проверка, что оно стартует
python scripts/fetch_wasi_assets.py && python scripts/build_sidecar.py && python scripts/smoke_sidecar.py dist/harness
# пакеты; без ключа подписи отключи файлы обновления
cd ui && npx tauri build --bundles appimage,deb --config '{"bundle":{"createUpdaterArtifacts":false}}'
```

пакеты лежат в `ui/src-tauri/target/release/bundle/appimage` и `.../deb`. с `createUpdaterArtifacts: true` (как в релизе) сборка требует `TAURI_SIGNING_PRIVATE_KEY` и пишет рядом `.AppImage.sig`.
