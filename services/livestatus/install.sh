#!/bin/bash
# Живое состояние homebox для сайта. Ставится от пользователя claude, без sudo, в ~/apps/livestatus.
#   bash install.sh key       создать ключ и показать, куда его вставить
#   bash install.sh apply     поставить или обновить (сначала key)
#   bash install.sh remove    убрать программу и таймер (ключ удалить на GitHub, см. README)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=$HOME/apps/livestatus units=$HOME/.config/systemd/user key=$HOME/.config/livestatus/key
names=(livestatus.service livestatus.timer)
[ "$(id -u)" != 0 ] || { echo "без sudo, от пользователя claude" >&2; exit 1; }

case "${1:-}" in
key)
  mkdir -p "$(dirname "$key")" && chmod 700 "$(dirname "$key")"
  [ -f "$key" ] || ssh-keygen -q -t ed25519 -N '' -C livestatus -f "$key"
  echo "Вставить на https://github.com/YOUR_GITHUB/homelab-status/settings/keys/new с галочкой Allow write access:"
  cat "$key.pub"
  ;;
apply)
  [ -f "$key" ] || { echo "сначала: bash install.sh key" >&2; exit 1; }
  mkdir -p "$app" "$units"
  cp "$here/livestatus.py" "$here/known_hosts" "$app/"
  for u in "${names[@]}"; do cp "$here/../../system/user-units/$u" "$units/$u"; done
  systemctl --user daemon-reload
  systemctl --user start livestatus.service
  systemctl --user enable --now livestatus.timer
  journalctl --user -u livestatus.service -n 5 -o cat --no-pager
  ;;
remove)
  systemctl --user disable --now livestatus.timer || true
  for u in "${names[@]}"; do rm -f -- "${units:?}/$u"; done
  systemctl --user daemon-reload
  rm -rf -- "${app:?}" "${HOME:?}/.local/share/livestatus"
  ;;
*) sed -n '2,5p' "$0"; exit 2 ;;
esac
