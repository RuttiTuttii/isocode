#!/usr/bin/env bash
# reproducible sidecar binary for the tauri shell, run from repo root.
# needs: .venv with pyinstaller (pip install pyinstaller)
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/pyinstaller --noconfirm --onefile --name harness \
  --paths src \
  --add-data sql/schema.sql:sql \
  --add-data config.example.yaml:. \
  src/harness/__main__.py
ls -la dist/harness
