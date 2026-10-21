#!/usr/bin/env bash
# one-time server setup, run as root:  ssh msk 'bash -s' < server/deploy/bootstrap.sh
# touches only: apt package python3-venv (if missing), user isocode-cloud, /opt/isocode-cloud, /var/lib/isocode-cloud, /etc/isocode-cloud, one systemd unit.
# it does not open ports, install a web server or change other services.
set -euo pipefail
BASE=/opt/isocode-cloud

id isocode-cloud >/dev/null 2>&1 || useradd --system --home "$BASE" --shell /usr/sbin/nologin isocode-cloud
mkdir -p "$BASE/releases" /var/lib/isocode-cloud /etc/isocode-cloud
chown isocode-cloud: /var/lib/isocode-cloud
chmod 700 /var/lib/isocode-cloud

if [ ! -x "$BASE/venv/bin/pip" ]; then
  rm -rf "$BASE/venv"   # a venv that failed halfway still has bin/python, so it must go
  python3 -m venv "$BASE/venv" 2>/dev/null || {
    echo "python3-venv missing, installing it (ubuntu ships ensurepip separately)"
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv
    python3 -m venv "$BASE/venv"
  }
fi
"$BASE/venv/bin/pip" install --quiet "httpx==0.28.1"

if [ ! -f /etc/isocode-cloud/env ]; then
  cat > /etc/isocode-cloud/env <<'ENV'
ISOCODE_DB=/var/lib/isocode-cloud/cloud.db
ISOCODE_HOST=127.0.0.1
ISOCODE_PORT=8787
ISOCODE_UPSTREAM_URL=
ISOCODE_UPSTREAM_KEY=
ISOCODE_MODELS=
ISOCODE_MAX_TOKENS=4096
ISOCODE_CONCURRENCY=4
ISOCODE_OPEN_SIGNUP=0
ENV
  chmod 600 /etc/isocode-cloud/env
  echo "fill /etc/isocode-cloud/env (upstream url, key, models) before the first deploy"
fi

cat > /etc/systemd/system/isocode-cloud.service <<'UNIT'
[Unit]
Description=isocode cloud (guest quota gateway)
After=network-online.target
Wants=network-online.target

[Service]
User=isocode-cloud
EnvironmentFile=/etc/isocode-cloud/env
ExecStart=/opt/isocode-cloud/venv/bin/python /opt/isocode-cloud/current/isocode_cloud.py serve
Restart=always
RestartSec=2
# this host also runs other services: cap what the gateway can take from them
MemoryMax=300M
CPUQuota=60%
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
ReadWritePaths=/var/lib/isocode-cloud

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable isocode-cloud
echo "bootstrap done"
