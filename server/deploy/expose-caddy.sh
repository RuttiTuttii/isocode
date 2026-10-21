#!/usr/bin/env bash
# one-time, run as root on msk:  ssh msk 'bash -s' < server/deploy/expose-caddy.sh
# puts caddy (automatic let's encrypt) in front of the gateway on moscow.fragmentzal.store -> /isocode/api/*.
# needs: dns moscow.fragmentzal.store -> this server (it is), ports 80 and 443 free on this server (they are as of 2026-10-21).
# does not touch the docker services on the 44xx ports, and it is independent of the caddy/haproxy stack on frankfurt.
set -euo pipefail
DOMAIN="${DOMAIN:-moscow.fragmentzal.store}"

if ! command -v caddy >/dev/null; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get install -y -qq debian-keyring debian-archive-keyring apt-transport-https curl gpg
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key | gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -qq && apt-get install -y -qq caddy
fi

cat > /etc/caddy/Caddyfile <<CADDY
$DOMAIN {
	encode zstd gzip
	handle_path /isocode/api/* {
		reverse_proxy 127.0.0.1:8787
	}
	respond / "isocode" 200
}
CADDY
# behind caddy every request comes from 127.0.0.1; without this all guests would share one ip pool
if grep -q '^ISOCODE_TRUST_PROXY=' /etc/isocode-cloud/env; then
  sed -i 's/^ISOCODE_TRUST_PROXY=.*/ISOCODE_TRUST_PROXY=1/' /etc/isocode-cloud/env
else
  echo 'ISOCODE_TRUST_PROXY=1' >> /etc/isocode-cloud/env
fi
systemctl restart isocode-cloud

caddy validate --config /etc/caddy/Caddyfile
systemctl enable --now caddy
systemctl reload caddy
sleep 10
curl -fsS "https://$DOMAIN/isocode/api/healthz" && echo && echo "gateway is public: https://$DOMAIN/isocode/api"
