#!/bin/bash
# Аквариум программ. Ставится от пользователя claude, без sudo, в ~/apps/aquarium.
#   bash install.sh apply [готовая libaquarium.so]   поставить или обновить; библиотека нужна, только если на сервере нет gcc
#   bash install.sh site                             включить отправку снимка для сайта каждые 20 минут
#   bash install.sh remove                           убрать программу и службы (мир в ~/.local/share/aquarium остаётся)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=$HOME/apps/aquarium units=$HOME/.config/systemd/user src=$here/../../system/user-units
[ "$(id -u)" != 0 ] || { echo "без sudo, от пользователя claude" >&2; exit 1; }

case "${1:-}" in
apply)
  mkdir -p "$app/fonts" "$app/art" "$units"
  lib=${2:-}
  if [ -z "$lib" ]; then
    command -v cc > /dev/null || { echo "нет gcc: собери libaquarium.so в другом месте и передай вторым словом" >&2; exit 1; }
    lib=$app/new.so
    cc -O2 -fPIC -shared -o "$lib" "$here/aquarium.c" -lm
  fi
  # Сначала новый файл рядом, потом замена одним движением: работающая служба держит старый.
  install -m 644 "$lib" "$app/libaquarium.so.tmp" && mv -f "$app/libaquarium.so.tmp" "$app/libaquarium.so"
  rm -f -- "$app/new.so"
  cp "$here"/{aquarium.py,game.py,fate.py,page.html,page.js,fate.js,models.js,shaders.js,planet.js,field.js} "$app/"
  rm -f -- "$app/play.js"
  cp "$here"/fonts/* "$app/fonts/"
  cp "$here"/art/*.jpg "$app/art/"
  cp "$src/aquarium.service" "$units/"
  systemctl --user daemon-reload
  systemctl --user enable aquarium.service
  systemctl --user restart aquarium.service
  ;;
site)
  [ -f "$HOME/.config/livestatus/key" ] || { echo "нужен ключ livestatus: bash services/livestatus/install.sh key" >&2; exit 1; }
  cp "$src"/aquarium-site.{service,timer} "$units/"
  systemctl --user daemon-reload
  systemctl --user start aquarium-site.service
  systemctl --user enable --now aquarium-site.timer
  journalctl --user -u aquarium-site.service -n 3 -o cat --no-pager
  ;;
remove)
  systemctl --user disable --now aquarium-site.timer aquarium.service || true
  rm -f -- "${units:?}"/aquarium.service "${units:?}"/aquarium-site.{service,timer}
  systemctl --user daemon-reload
  rm -rf -- "${app:?}"
  ;;
*) sed -n '2,5p' "$0"; exit 2 ;;
esac
