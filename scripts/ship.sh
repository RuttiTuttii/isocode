#!/usr/bin/env bash
# один выпуск из одного коммита: шлюз на msk и тег приложений vX.Y.Z.
#   scripts/ship.sh v0.3.1               шлюз, потом тег
#   scripts/ship.sh v0.3.1 --no-gateway  только тег
#   scripts/ship.sh --gateway-only       только шлюз из текущего origin/main
# шлюз идёт первым: старые клиенты обязаны работать с новым шлюзом, а не наоборот.
# если шлюз не поднялся, deploy.sh откатывает его сам, и тег не ставится.
set -euo pipefail

HOST="${ISOCODE_DEPLOY_HOST:-msk}"
PUBLIC="${ISOCODE_PUBLIC_API:-https://moscow.fragmentzal.store/isocode/api}"
TAG=""
GATEWAY=1
APPS=1
for arg in "$@"; do
  case "$arg" in
    --no-gateway) GATEWAY=0 ;;
    --gateway-only) APPS=0 ;;
    v*) TAG="$arg" ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done
if [ "$APPS" = 1 ]; then
  [[ "$TAG" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "tag must look like v1.2.3, got '$TAG'" >&2; exit 2; }
  git rev-parse -q --verify "refs/tags/$TAG" >/dev/null && { echo "tag $TAG already exists" >&2; exit 2; }
fi

# выпускаем ровно то, что лежит в origin/main и прошло ci
cd "$(git rev-parse --show-toplevel)"
git fetch -q origin main --tags
COMMIT="$(git rev-parse origin/main)"
[ "$(git rev-parse HEAD)" = "$COMMIT" ] || { echo "HEAD is not origin/main, switch to main and pull" >&2; exit 2; }
CI="$(gh run list --commit "$COMMIT" --workflow ci.yml --json status,conclusion -q '.[0] | "\(.status) \(.conclusion)"')"
[ "$CI" = "completed success" ] || { echo "ci on $COMMIT is '$CI', not green" >&2; exit 2; }

if [ "$GATEWAY" = 1 ]; then
  NAME="$(date +%Y%m%d%H%M)-${TAG:-main}-${COMMIT:0:12}"
  WORK="$(mktemp -d)"
  trap 'rm -rf "$WORK"' EXIT
  # архив из коммита, а не из рабочей папки: незакоммиченное на прод не попадает
  git archive "$COMMIT" server/isocode_cloud.py server/web server/deploy/deploy.sh | tar -x -C "$WORK"
  tar -czf "$WORK/release.tgz" -C "$WORK/server" isocode_cloud.py web
  scp -q "$WORK/release.tgz" "$WORK/server/deploy/deploy.sh" "$HOST:/tmp/"
  # бэкап базы перед каждой выкаткой, затем deploy.sh: проверка healthz и откат при сбое
  ssh "$HOST" "set -e
    db=\$(ls /var/lib/isocode-cloud/*.db | head -1)
    mkdir -p /root/isocode-backups
    /opt/isocode-cloud/venv/bin/python -c 'import sqlite3,sys; s=sqlite3.connect(sys.argv[1]); d=sqlite3.connect(sys.argv[2]); s.backup(d); d.close()' \"\$db\" /root/isocode-backups/cloud-\$(date +%s)-$NAME.db
    rc=0; bash /tmp/deploy.sh /tmp/release.tgz $NAME || rc=\$?
    rm -f /tmp/release.tgz /tmp/deploy.sh
    exit \$rc"
  # снаружи, через caddy, а не только на внутреннем адресе
  code="$(curl -s -o /dev/null -w '%{http_code}' "$PUBLIC/healthz")"
  [ "$code" = 200 ] || { echo "gateway deployed but $PUBLIC/healthz answers $code" >&2; exit 1; }
  echo "gateway: $NAME"
fi

if [ "$APPS" = 1 ]; then
  # тег запускает release.yml: сборки, релиз на GitHub и манифест обновлений на шлюзе
  git tag -a "$TAG" "$COMMIT" -m "$TAG"
  git push -q origin "$TAG"
  echo "apps: $TAG on ${COMMIT:0:12}, builds: gh run list --workflow release.yml --limit 1"
fi
