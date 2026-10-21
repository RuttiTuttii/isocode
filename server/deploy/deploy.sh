#!/usr/bin/env bash
# runs ON the server: unpack a release, switch to it, check health, roll back on failure.
#   deploy.sh /tmp/isocode-cloud-<sha>.tgz <sha>
# layout:  $BASE/releases/<sha>/  $BASE/current -> release  $BASE/previous -> last good release
# the database lives in /var/lib/isocode-cloud, outside releases, so a rollback never touches data.
set -euo pipefail

ARCHIVE="${1:?archive path}"
SHA="${2:?release id}"
BASE="${BASE:-/opt/isocode-cloud}"
SYSTEMCTL="${SYSTEMCTL:-systemctl}"
UNIT="${UNIT:-isocode-cloud}"
# the service may listen on a private interface (wg), so the check follows the same settings as the service
[ -r /etc/isocode-cloud/env ] && [ -z "${HEALTH_URL:-}" ] && { set -a; . /etc/isocode-cloud/env; set +a; }
HEALTH_URL="${HEALTH_URL:-http://${ISOCODE_HOST:-127.0.0.1}:${ISOCODE_PORT:-8787}/healthz}"
KEEP="${KEEP:-5}"

REL="$BASE/releases/$SHA"
mkdir -p "$BASE/releases"
rm -rf "$REL" && mkdir -p "$REL"
tar -xzf "$ARCHIVE" -C "$REL"
[ -f "$REL/isocode_cloud.py" ] || { echo "archive has no isocode_cloud.py" >&2; exit 2; }

# refuse a release that does not even import, before the live service is touched
"$BASE/venv/bin/python" -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" "$REL/isocode_cloud.py"

OLD="$(readlink "$BASE/current" 2>/dev/null || true)"
[ -n "$OLD" ] && ln -sfn "$OLD" "$BASE/previous"
ln -sfn "$REL" "$BASE/current"
"$SYSTEMCTL" restart "$UNIT"

healthy() {
  for _ in $(seq 1 20); do
    if curl -fsS --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then return 0; fi
    sleep 1
  done
  return 1
}

if healthy; then
  echo "deployed $SHA"
  # keep the newest releases, never the two that current and previous point to
  ls -1dt "$BASE"/releases/* | tail -n +$((KEEP + 1)) | while read -r old; do
    case "$old" in "$(readlink "$BASE/current")"|"$(readlink "$BASE/previous" 2>/dev/null || true)") ;; *) rm -rf "$old" ;; esac
  done
  exit 0
fi

echo "release $SHA is not healthy" >&2
if [ -n "$OLD" ]; then
  ln -sfn "$OLD" "$BASE/current"
  "$SYSTEMCTL" restart "$UNIT"
  if healthy; then echo "rolled back to $OLD" >&2; else echo "ROLLBACK ALSO UNHEALTHY, look at journalctl -u $UNIT" >&2; fi
fi
exit 1
