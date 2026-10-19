#!/usr/bin/env bash
# upload dist/sandbox to your server over ssh. dry run unless --yes is given.
# usage: scripts/publish-sandbox-image.sh [--yes]
#   SSH_HOST=msk  REMOTE_DIR=/var/www/fragmentzal.store/isocode/sandbox
# the web server only needs to serve REMOTE_DIR as static files over https (docs/SANDBOX_IMAGES.md).
set -euo pipefail
cd "$(dirname "$0")/.."

SSH_HOST="${SSH_HOST:-msk}"
REMOTE_DIR="${REMOTE_DIR:-/var/www/fragmentzal.store/isocode/sandbox}"
SRC="dist/sandbox"
[ -f "$SRC/manifest.json" ] || { echo "nothing to publish, run scripts/build-sandbox-image.sh first" >&2; exit 2; }

echo "would upload:"; ls -la "$SRC"
echo "  -> $SSH_HOST:$REMOTE_DIR"
if [ "${1:-}" != "--yes" ]; then echo "dry run, pass --yes to upload"; exit 0; fi

ssh "$SSH_HOST" "mkdir -p '$REMOTE_DIR'"
# tarballs first, manifest last: a client never sees a manifest that points at a missing file
rsync -av --exclude manifest.json "$SRC"/ "$SSH_HOST:$REMOTE_DIR/"
rsync -av "$SRC/manifest.json" "$SSH_HOST:$REMOTE_DIR/manifest.json"
echo "published. check: curl -fsSL https://fragmentzal.store/isocode/sandbox/manifest.json"
