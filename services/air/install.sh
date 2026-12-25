#!/bin/bash
# Воздух и землетрясения. Ставится от пользователя claude, без sudo, в ~/apps/air.
#   bash install.sh apply     поставить или обновить
#   bash install.sh remove    убрать (история в VictoriaMetrics остаётся и сама стирается через 90 дней)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=$HOME/apps/air units=$HOME/.config/systemd/user
[ "$(id -u)" != 0 ] || { echo "без sudo, от пользователя claude" >&2; exit 1; }

case "${1:-}" in
apply)
  mkdir -p "$app/fonts" "$units"
  cp "$here/air.py" "$here/eye.py" "$here/page.html" "$app/"
  cp "$here"/../valcoach/fonts/* "$app/fonts/"
  cp "$here/../../system/user-units/air.service" "$units/air.service"
  systemctl --user daemon-reload
  systemctl --user enable air.service
  systemctl --user restart air.service
  ;;
remove)
  systemctl --user disable --now air.service || true
  rm -f -- "${units:?}/air.service"
  systemctl --user daemon-reload
  rm -rf -- "${app:?}"
  ;;
*) sed -n '2,4p' "$0"; exit 2 ;;
esac
