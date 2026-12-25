#!/bin/bash
# Папка для фото с телефона: \\192.168.1.10\phone, отдельный пользователь phone без входа на сервер.
#   sudo bash phone-share.sh apply | remove
# Телефон только добавляет файлы. Если приложение всё же удалит или перезапишет файл, прежняя версия
# остаётся в /srv/photos/phone/.recycle. remove убирает доступ, а сами фото не трогает.
# Пароль создаётся здесь и лежит в /root/phone-share-password (600), в git и в вывод не попадает.
set -euo pipefail
conf=${SMB_CONF:-/etc/samba/smb.conf} dir=/srv/photos/phone pass=/root/phone-share-password
start='# >>> homebox phone' end='# <<< homebox phone'
[ "$(id -u)" = 0 ] || { echo "нужен sudo" >&2; exit 1; }
strip() { sed "/^$start\$/,/^$end\$/d" "$conf"; }
put() { # проверить новый файл и только потом заменить им старый
  testparm -s "$1" >/dev/null 2>&1 || { echo "testparm не принял настройки, ничего не меняю" >&2; rm -f -- "$1"; exit 1; }
  [ -e "$conf.before-phone" ] || cp -p "$conf" "$conf.before-phone"
  cat "$1" > "$conf"; rm -f -- "$1"
  systemctl reload smbd      # открытые подключения ПК не рвутся
}
case "${1:-}" in
apply)
  [ -n "$(find /usr/lib -path '*samba/vfs/recycle.so' -print -quit)" ] || { echo "нет модуля recycle: apt-get install samba-vfs-modules" >&2; exit 1; }
  id phone >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin phone
  install -d -m 0755 /srv/photos
  install -d -o phone -g claude -m 2750 "$dir"
  if [ ! -s "$pass" ]; then (umask 077; tr -dc 'a-hjkmnp-z2-9' < /dev/urandom | head -c 14 > "$pass" || true); fi
  [ "$(wc -c < "$pass")" = 14 ] || { echo "пароль не создался" >&2; exit 1; }
  { cat "$pass"; echo; cat "$pass"; echo; } | smbpasswd -s -a phone >/dev/null
  new=$(mktemp)
  { strip; cat <<C; } > "$new"
$start
[phone]
   path = $dir
   valid users = phone
   force group = claude
   read only = no
   create mask = 0640
   directory mask = 2750
   vfs objects = recycle
   recycle:repository = .recycle
   recycle:keeptree = yes
   recycle:versions = yes
   recycle:exclude = *.tmp *.part
$end
C
  put "$new"
  echo "готово, пароль для телефона: sudo cat $pass"
  ;;
remove)
  new=$(mktemp); strip > "$new"; put "$new"
  smbpasswd -x phone >/dev/null || true
  rm -f -- "$pass"
  echo "доступ убран, фото остались в $dir"
  ;;
*) sed -n '2,6p' "$0"; exit 2 ;;
esac
