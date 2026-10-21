#!/usr/bin/env bash
# run from your own machine:  ssh msk 'bash -s' < server/deploy/persist-firewall-rule.sh
# makes the gateway firewall rule survive a reboot of msk: one line in the input chain of /etc/nftables.conf.
# the rule is already live (expose-via-frankfurt.sh added it); this script does NOT reload nftables, so the running
# ruleset is untouched. it keeps a backup, checks the syntax with `nft -c`, and restores the backup if the check fails.
set -euo pipefail
FILE=/etc/nftables.conf
RULE='iifname "wg-relay" ip saddr 10.77.0.2 tcp dport 8787 accept'

if grep -qF "tcp dport 8787 accept" "$FILE"; then echo "already in $FILE, nothing to do"; exit 0; fi

BACKUP="$FILE.bak-isocode-$(date +%Y%m%d%H%M%S)"
cp -a "$FILE" "$BACKUP"

python3 - "$FILE" "$RULE" <<'PY'
import sys
path, rule = sys.argv[1:3]
lines = open(path).read().split("\n")
out, done = [], False
for line in lines:
    out.append(line)
    # right after the first wg-relay tcp allow-list of the input chain, same indentation
    if not done and 'iifname "wg-relay" ip saddr 10.77.0.2 tcp dport {' in line:
        indent = line[: len(line) - len(line.lstrip())]
        out.append(indent + rule)
        done = True
if not done:
    sys.exit("anchor line not found, file left unchanged")
open(path, "w").write("\n".join(out))
PY

if nft -c -f "$FILE"; then
  echo "ok: rule added to $FILE (backup: $BACKUP), syntax valid, running ruleset not touched"
else
  cp -a "$BACKUP" "$FILE"
  echo "syntax check failed, backup restored" >&2
  exit 1
fi
