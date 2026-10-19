#!/usr/bin/env bash
# reproducible sidecar binary for the tauri shell, run from repo root.
# needs: a python env with the project deps + pyinstaller (default .venv, override with PYTHON=...)
# output: ui/src-tauri/binaries/harness-<target-triple>, the name tauri's externalBin expects
set -euo pipefail
cd "$(dirname "$0")/.."

PY="${PYTHON:-.venv/bin/python}"
TRIPLE="${TARGET_TRIPLE:-$(rustc -vV | sed -n 's/^host: //p')}"
[ -n "$TRIPLE" ] || { echo "cannot detect target triple (install rust or set TARGET_TRIPLE)" >&2; exit 2; }

"$PY" -m PyInstaller --noconfirm --onefile --name harness \
  --distpath dist --workpath build/pyinstaller --specpath build/pyinstaller \
  --paths src \
  --add-data "$PWD/sql/schema.sql:sql" \
  --add-data "$PWD/config.example.yaml:." \
  src/harness/__main__.py

mkdir -p ui/src-tauri/binaries
cp dist/harness "ui/src-tauri/binaries/harness-$TRIPLE"
ls -la "ui/src-tauri/binaries/harness-$TRIPLE"
