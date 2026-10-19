#!/usr/bin/env bash
# build the minimal sandbox image and package it for download (manifest.json + tar.gz per arch).
# usage: scripts/build-sandbox-image.sh [arm64|amd64 ...]   default: this machine's arch
# output: dist/sandbox/{manifest.json, isocode-sandbox-<tag>-<arch>.tar.gz}; nothing is uploaded here.
set -euo pipefail
cd "$(dirname "$0")/.."

NAME="${IMAGE_NAME:-isocode/sandbox}"
TAG="${IMAGE_TAG:-0.1}"
OUT="dist/sandbox"
RUNTIME="${CONTAINER_RUNTIME:-docker}"
command -v "$RUNTIME" >/dev/null || { echo "no $RUNTIME on PATH" >&2; exit 2; }

if [ "$#" -eq 0 ]; then
  case "$(uname -m)" in arm64|aarch64) set -- arm64 ;; *) set -- amd64 ;; esac
fi
mkdir -p "$OUT"

entries=""
for arch in "$@"; do
  ref="$NAME:$TAG"
  echo "==> building $ref for linux/$arch"
  "$RUNTIME" build --platform "linux/$arch" -t "$ref" -f docker/sandbox/Dockerfile docker/sandbox
  file="isocode-sandbox-$TAG-$arch.tar.gz"
  "$RUNTIME" save "$ref" | gzip -9 > "$OUT/$file"
  sha="$(shasum -a 256 "$OUT/$file" | cut -d' ' -f1)"
  size="$(wc -c < "$OUT/$file" | tr -d ' ')"
  echo "    $file  $size bytes  sha256=$sha"
  entries="$entries${entries:+,}{\"arch\":\"$arch\",\"file\":\"$file\",\"sha256\":\"$sha\",\"size\":$size}"
done

printf '{"name":"%s","tag":"%s","images":[%s]}\n' "$NAME" "$TAG" "$entries" > "$OUT/manifest.json"
echo "==> $OUT/manifest.json"
cat "$OUT/manifest.json"
