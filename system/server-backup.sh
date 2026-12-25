#!/bin/bash
# homebox self-backup + versioned copies of the PC mirror. Runs daily at 05:30 (after the 03:00 PC backup).
#  1. Vaultwarden: consistent SQLite copy + attachments/keys -> /srv/backup/server/<date>/
#  2. Configs: AdGuard, Samba, netplan, systemd units, homebox scripts.
#  3. PC mirror /srv/backup/pc is a robocopy /MIR: a file deleted or encrypted on the PC disappears from it the
#     next night. Keep dated snapshots for 14 days with rsync --link-dest: unchanged files are hardlinked to the
#     previous snapshot (no extra space). Not cp -al of the mirror itself: Samba overwrites files in place, which
#     would change every hardlinked copy too.
# The PC pulls /srv/backup/server/latest.tar.gz in its nightly backup, so the password vault lives on two disks.
set -uo pipefail
D=$(date +%F); OUT=/srv/backup/server/$D; KEEP=14
mkdir -p "$OUT"
if [ -f /srv/vaultwarden/db.sqlite3 ]; then
  sqlite3 /srv/vaultwarden/db.sqlite3 ".backup '$OUT/vaultwarden-db.sqlite3'" || echo "vaultwarden sqlite backup failed" >&2
  tar -C /srv/vaultwarden -czf "$OUT/vaultwarden-files.tar.gz" --exclude=db.sqlite3* --exclude=icon_cache . 2>/dev/null
fi
# Тренер по Valorant: база (матчи, флики). Настройки с ключом API сюда не входят, их вводит `valcoach setup`.
VC=/home/claude/.local/share/valcoach/valcoach.db
if [ -f $VC ]; then sqlite3 $VC ".backup '$OUT/valcoach.db'" || echo "valcoach sqlite backup failed" >&2; fi
# Чёрный ящик ПК: разборы аварий. Сырые записи не копируются, они велики и нужны недолго.
BB=/home/claude/.local/share/blackbox/incidents
if [ -d $BB ]; then tar -C $BB -czf "$OUT/blackbox-incidents.tar.gz" . || echo "blackbox backup failed" >&2; fi
# Допрос вещей: отмеченные вещи, намордники, проверки. Вход в AdGuard сюда не входит, его вводит `dopros.py login`.
DP=/home/claude/.local/share/dopros/dopros.db
if [ -f $DP ]; then sqlite3 $DP ".backup '$OUT/dopros.db'" || echo "dopros sqlite backup failed" >&2; fi
# Из /etc/tgmcp только policy.env: сессия Telegram в бэкап намеренно не входит (services/tgmcp.md).
tar -czf "$OUT/configs.tar.gz" --ignore-failed-read \
  /opt/AdGuardHome/AdGuardHome.yaml /etc/samba/smb.conf /etc/netplan /etc/systemd/system/*.service /etc/systemd/system/*.timer \
  /usr/local/bin /etc/tgmcp/policy.env /etc/homebox-ntfy-topic /home/claude/.config/systemd/user 2>/dev/null
tar -C /srv/backup/server -czf /srv/backup/server/latest.tar.gz "$D" && chown claude: /srv/backup/server/latest.tar.gz && chmod 600 /srv/backup/server/latest.tar.gz
if [ -d /srv/backup/pc ] && [ -n "$(ls -A /srv/backup/pc 2>/dev/null)" ]; then
  mkdir -p /srv/backup/pc-snapshots
  prev=$(ls -1d /srv/backup/pc-snapshots/20* 2>/dev/null | grep -v "/$D$" | tail -1)
  rsync -a --delete ${prev:+--link-dest="$prev"} /srv/backup/pc/ "/srv/backup/pc-snapshots/$D/"
fi
find /srv/backup/server -mindepth 1 -maxdepth 1 -type d -mtime +$KEEP -exec rm -rf {} +
find /srv/backup/pc-snapshots -mindepth 1 -maxdepth 1 -type d -mtime +$KEEP -exec rm -rf {} + 2>/dev/null
echo "$(date '+%F %T') homebox: бэкап сервера готов ($(du -sh "$OUT" | cut -f1))" >> /var/lib/pcwatch/events.log
