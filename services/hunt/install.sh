#!/bin/bash
# Охота на недооценённое железо. Ставится от пользователя claude, без sudo, в ~/apps/hunt.
#   bash install.sh apply     поставить или обновить
#   bash install.sh remove    убрать (вместе с историей цен)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=$HOME/apps/hunt units=$HOME/.config/systemd/user
[ "$(id -u)" != 0 ] || { echo "без sudo, от пользователя claude" >&2; exit 1; }

case "${1:-}" in
apply)
  jq -e '.token and .owner' "$HOME/.config/homebox-notify/bot.json" >/dev/null || { echo "нет токена или владельца в bot.json" >&2; exit 1; }
  mkdir -p "$app" "$units"
  cp "$here/hunt.py" "$app/hunt.py"
  cp "$here/../../system/user-units/hunt.service" "$here/../../system/user-units/hunt.timer" "$units/"
  systemctl --user daemon-reload
  systemctl --user enable --now hunt.timer
  systemctl --user --no-pager list-timers hunt.timer
  ;;
remove)
  systemctl --user disable --now hunt.timer || true
  rm -f -- "${units:?}/hunt.service" "${units:?}/hunt.timer"
  systemctl --user daemon-reload
  rm -rf -- "${app:?}" "${HOME:?}/.local/share/hunt"
  ;;
*) sed -n '2,4p' "$0"; exit 2 ;;
esac
