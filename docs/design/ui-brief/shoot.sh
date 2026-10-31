#!/usr/bin/env bash
# reference screenshots of the running app (vite dev server in a plain browser tab, mock mode), light and dark, 1440x900
# the theme comes from the preview flag theme=light|dark (ui/src/lib/preview.ts). chromium's own forced dark mode must be off
# (--disable-features=WebContentsForceDark), otherwise it darkens the light theme as well
# usage: ./shoot.sh [base-url]
set -euo pipefail
BASE="${1:-http://127.0.0.1:1420}"
OUT="$(cd "$(dirname "$0")" && pwd)/shots"
mkdir -p "$OUT"
shoot() {
  local name="$1" route="$2" budget="${3:-6000}" sep="?"
  [[ "$route" == *"?"* ]] && sep="&"
  for theme in light dark; do
    chromium --headless=new --no-sandbox --hide-scrollbars --disable-features=WebContentsForceDark --force-device-scale-factor=1 --window-size=1440,900 \
      --virtual-time-budget="$budget" --screenshot="$OUT/$name-$theme.png" "$BASE/${route}${sep}theme=$theme" >/dev/null 2>&1
  done
}
shoot workspace-chat-demo "#/?demo&projects=ok" 26000
shoot workspace-chat-early "#/?demo&projects=ok" 7000
shoot workspace-empty "#/?projects=ok" 5000
shoot settings-appearance "#/settings/appearance"
shoot settings-model "#/settings/model"
shoot settings-sandbox "#/settings/sandbox"
shoot settings-projects "#/settings/projects"
shoot settings-updates "#/settings/updates"
shoot login "#/login"
shoot design-system "#/design" 8000
