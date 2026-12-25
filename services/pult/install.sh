#!/bin/bash
# Пульт homebox в Telegram. Ставится от пользователя claude, без sudo, в ~/apps/pult.
#   bash install.sh apply     поставить или обновить
#   bash install.sh remove    убрать (алерты и скачанные файлы остаются)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=$HOME/apps/pult units=$HOME/.config/systemd/user
[ "$(id -u)" != 0 ] || { echo "без sudo, от пользователя claude" >&2; exit 1; }

case "${1:-}" in
apply)
  jq -e '.token and .owner' "$HOME/.config/homebox-notify/bot.json" >/dev/null || { echo "нет токена или владельца в bot.json" >&2; exit 1; }
  mkdir -p "$app" "$units"
  cp "$here/pult.py" "$app/pult.py"
  cp "$here/../../system/user-units/pult.service" "$units/pult.service"
  systemctl --user daemon-reload
  systemctl --user enable pult.service
  systemctl --user restart pult.service
  ;;
remove)
  systemctl --user disable --now pult.service || true
  rm -f -- "${units:?}/pult.service"
  systemctl --user daemon-reload
  rm -rf -- "${app:?}"
  ;;
*) sed -n '2,4p' "$0"; exit 2 ;;
esac
