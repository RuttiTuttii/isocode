#!/usr/bin/env bash
# kept for muscle memory: the real build is scripts/build_sidecar.py (works on Windows too)
set -euo pipefail
cd "$(dirname "$0")/.."
exec "${PYTHON:-.venv/bin/python}" scripts/build_sidecar.py "$@"
