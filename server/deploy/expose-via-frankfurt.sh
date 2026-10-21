#!/usr/bin/env bash
# run from your own machine (needs ssh to msk and frankfurt as root):  server/deploy/expose-via-frankfurt.sh [--dry-run]
#
# how traffic flows (found 2026-10-21): the public ip of msk DNATs 80/443 over wireguard to frankfurt (10.77.0.2),
# where the docker caddy "caddy-sub" and haproxy answer for moscow.fragmentzal.store. so the gateway is published by
# adding one route to THAT caddy:  moscow.fragmentzal.store/isocode/api/*  ->  10.77.0.1:8787 (the gateway on msk, wg side only).
#
# two changes:
#  1. msk firewall: allow tcp 8787 from 10.77.0.2 on wg-relay (the input policy is drop, a security setting, so this is yours to run)
#  2. frankfurt caddy: backup, insert one handle block into the https site, validate inside the container, reload gracefully
# --dry-run only validates the new Caddyfile and prints the diff, it changes nothing on either server.
# not run by the assistant: both servers are production, the tooling blocked touching them.
set -euo pipefail
DRY=0; [ "${1:-}" = "--dry-run" ] && DRY=1
CADDYFILE=/opt/vpn/caddy/Caddyfile
MARK="# isocode-cloud route"

if [ "$DRY" = 0 ]; then
  echo "== msk: firewall"
  ssh msk 'nft list chain inet filter input | grep -q "tcp dport 8787" || nft insert rule inet filter input iifname "wg-relay" ip saddr 10.77.0.2 tcp dport 8787 accept
    if [ -f /etc/nftables.conf ] && ! grep -q "dport 8787" /etc/nftables.conf; then
      echo "NOTE: rule is active now but /etc/nftables.conf does not have it; add this line to the input chain to keep it after a reboot:"
      echo "  iifname \"wg-relay\" ip saddr 10.77.0.2 tcp dport 8787 accept"
    fi'
fi

echo "== frankfurt: caddy route"
ssh frankfurt "MARK='$MARK' DRY=$DRY CADDYFILE=$CADDYFILE bash -s" <<'REMOTE'
set -euo pipefail
if grep -q "$MARK" "$CADDYFILE"; then echo "route already present"; exit 0; fi
NEW=$(mktemp /tmp/Caddyfile.new.XXXXXX)
# the https site that serves moscow.fragmentzal.store is the block whose address line lists moscow.fragmentzal.store:9443
python3 - "$CADDYFILE" "$NEW" "$MARK" <<'PY'
import sys
src, dst, mark = sys.argv[1:4]
lines = open(src).read().split("\n")
out, done = [], False
for line in lines:
    out.append(line)
    if not done and "moscow.fragmentzal.store:9443" in line and line.rstrip().endswith("{"):
        out += [
            f"    {mark}: published by server/deploy/expose-via-frankfurt.sh",
            "    @isocode_api {",
            "        host moscow.fragmentzal.store",
            "        path /isocode/api /isocode/api/*",
            "    }",
            "    handle @isocode_api {",
            "        uri strip_prefix /isocode/api",
            "        reverse_proxy 10.77.0.1:8787 {",
            "            transport http {",
            "                dial_timeout 5s",
            "                response_header_timeout 130s",
            "            }",
            "        }",
            "    }",
            "",
        ]
        done = True
if not done:
    sys.exit("moscow https site block not found, nothing changed")
open(dst, "w").write("\n".join(out))
PY
docker cp "$NEW" caddy-sub:/tmp/Caddyfile.new
docker exec caddy-sub caddy validate --config /tmp/Caddyfile.new --adapter caddyfile 2>&1 | tail -1
diff "$CADDYFILE" "$NEW" || true
if [ "$DRY" = 1 ]; then rm -f "$NEW"; echo "dry run: nothing changed"; exit 0; fi
cp -a "$CADDYFILE" "$CADDYFILE.bak-isocode-$(date +%Y%m%d%H%M%S)"
cat "$NEW" > "$CADDYFILE"   # same inode, the container bind mount keeps working
rm -f "$NEW"
docker exec caddy-sub caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile 2>&1 | tail -2
echo "caddy reloaded"
REMOTE

if [ "$DRY" = 0 ]; then
  sleep 3
  echo "== check"
  curl -fsS -m 15 https://moscow.fragmentzal.store/isocode/api/healthz && echo && echo "gateway is public: https://moscow.fragmentzal.store/isocode/api"
fi
