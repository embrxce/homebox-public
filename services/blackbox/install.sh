#!/bin/bash
# Чёрный ящик ПК, сторона homebox. Ставится от пользователя claude, без sudo, в ~/apps/blackbox.
#   bash install.sh apply [адрес ПК в домашней сети]   поставить или обновить
#   bash install.sh remove                             убрать (записи в ~/.local/share/blackbox остаются)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=$HOME/apps/blackbox units=$HOME/.config/systemd/user conf=$HOME/.config/blackbox.json
[ "$(id -u)" != 0 ] || { echo "без sudo, от пользователя claude" >&2; exit 1; }

case "${1:-}" in
apply)
  if [ ! -f "$conf" ]; then
    [ -n "${2:-}" ] || { echo "в первый раз нужен адрес ПК" >&2; exit 1; }
    (umask 077; printf '{"token": "%s", "pc": "%s"}\n' "$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')" "$2" > "$conf")
  fi
  mkdir -p "$app/fonts" "$units"
  cp "$here/blackbox.py" "$here/page.html" "$app/"
  cp "$here"/../valcoach/fonts/* "$app/fonts/"
  cp "$here/../../system/user-units/blackbox.service" "$units/blackbox.service"
  systemctl --user daemon-reload
  systemctl --user enable blackbox.service
  systemctl --user restart blackbox.service
  ;;
remove)
  systemctl --user disable --now blackbox.service || true
  rm -f -- "${units:?}/blackbox.service"
  systemctl --user daemon-reload
  rm -rf -- "${app:?}"
  ;;
*) sed -n '2,4p' "$0"; exit 2 ;;
esac
