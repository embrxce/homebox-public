#!/bin/bash
# Допрос вещей. Ставится от пользователя claude, без sudo, в ~/apps/dopros.
#   bash install.sh apply     поставить или обновить (потом один раз: python3 ~/apps/dopros/dopros.py login)
#   bash install.sh remove    снять все намордники и убрать службу (записи в ~/.local/share/dopros остаются)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=$HOME/apps/dopros units=$HOME/.config/systemd/user
[ "$(id -u)" != 0 ] || { echo "без sudo, от пользователя claude" >&2; exit 1; }

case "${1:-}" in
apply)
  mkdir -p "$app/fonts" "$units"
  cp "$here/dopros.py" "$here/who.py" "$here/page.html" "$app/"
  cp "$here"/../valcoach/fonts/* "$app/fonts/"
  cp "$here/../../system/user-units/dopros.service" "$units/dopros.service"
  systemctl --user daemon-reload
  systemctl --user enable dopros.service
  systemctl --user restart dopros.service
  ;;
remove)
  systemctl --user stop dopros.service || true
  # Пока намордники не сняты, службу не удаляем: иначе правила останутся в AdGuard без хозяина.
  if [ -f "$HOME/.config/dopros.json" ]; then python3 "$app/dopros.py" off; fi
  systemctl --user disable dopros.service || true
  rm -f -- "${units:?}/dopros.service"
  systemctl --user daemon-reload
  rm -rf -- "${app:?}"
  ;;
*) sed -n '2,4p' "$0"; exit 2 ;;
esac
