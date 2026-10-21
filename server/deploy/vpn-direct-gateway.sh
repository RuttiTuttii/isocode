#!/usr/bin/env bash
# run on frankfurt (as root):  ssh frankfurt 'bash -s' < server/deploy/vpn-direct-gateway.sh
#
# why: the hysteria acl ends with  moscow_egress(geoip:ru)  so every russian address leaves through the egress on msk.
# the gateway host moscow.fragmentzal.store is 85.209.135.230, a russian address ON msk itself: msk would call its own
# public ip:443, where it does not listen (those ports are DNATed to frankfurt only for traffic coming from outside),
# and the tls handshake resets. vpn clients that open the gateway (or the page on that name) fail.
# fix: two explicit "direct" lines in front of the geoip rule, so that traffic leaves from frankfurt, where the path works.
#
# the acl file is shared by both hysteria containers and is read only at start, so each container is restarted
# (one at a time, a few seconds of reconnect for clients on that container). on any failure the backup is restored.
set -euo pipefail
ACL=/opt/vpn/hysteria/acl-split.txt
MARK="# isocode-direct"

if grep -qF "$MARK" "$ACL"; then echo "already present, nothing to do"; exit 0; fi

BACKUP="$ACL.bak-isocode-$(date +%Y%m%d%H%M%S)"
cp -a "$ACL" "$BACKUP"

NEW=$(mktemp)
{
  echo "$MARK: the gateway host sits on msk, it must not go through the russian egress (hairpin on msk resets)"
  echo "direct(suffix:moscow.fragmentzal.store)"
  echo "direct(85.209.135.230)"
  cat "$ACL"
} > "$NEW"
# same inode on purpose: the file is bind-mounted into the containers
cat "$NEW" > "$ACL"
rm -f "$NEW"

restore() {
  echo "restoring $BACKUP" >&2
  cat "$BACKUP" > "$ACL"
  docker restart hysteria-hy2-8443 hysteria-hy2-443 >/dev/null 2>&1 || true
}

for c in hysteria-hy2-8443 hysteria-hy2-443; do
  docker restart "$c" >/dev/null
  sleep 6
  state=$(docker inspect -f '{{.State.Running}}' "$c")
  if [ "$state" != "true" ] || docker logs --since 10s "$c" 2>&1 | grep -qiE "fatal|failed to load|invalid"; then
    echo "$c did not come back cleanly" >&2
    restore
    exit 1
  fi
  echo "$c restarted and running"
done
echo "done. backup: $BACKUP"
