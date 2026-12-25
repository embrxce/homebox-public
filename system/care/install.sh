#!/bin/bash
# homebox self-care: disk health, backup restore test, unit failure pushes, Claude login check, external heartbeat.
#   bash install.sh check          show what would change, no root needed
#   sudo bash install.sh apply     install (existing services are neither changed nor restarted, except smartd)
#   sudo bash install.sh remove    undo everything
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=${ROOT:-}                       # a test can point this at a scratch directory
lib=$root/usr/local/lib/homebox
sysd=$root/etc/systemd/system
conf=$root/etc/smartd.conf
scripts=(notify-failure.sh smart-notify.sh restore-test.sh claude-auth-check.sh hc-ping.sh)
units=(notify-failure@.service restore-test.service restore-test.timer claude-auth-check.service claude-auth-check.timer heartbeat.service heartbeat.timer)
timers=(restore-test.timer claude-auth-check.timer heartbeat.timer)
watched=(server-backup morning-summary healthwatch netwatch pcwatch)   # existing units that get OnFailure
sc() { if [ -n "$root" ]; then echo "systemctl $*"; else systemctl "$@"; fi; }
need_root() { [ -n "$root" ] || [ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }; }
missing() { for c in smartd sqlite3 jq curl; do PATH=$PATH:/usr/sbin command -v "$c" >/dev/null || echo "$c"; done; }

show() { # source, target
  if [ ! -e "$2" ]; then echo "new      $2"; elif cmp -s "$1" "$2"; then echo "same     $2"; else echo "CHANGED  $2"; fi
}

case "${1:-check}" in
check)
  for f in "${scripts[@]}"; do show "$here/$f" "$lib/$f"; done
  for f in "${units[@]}"; do show "$here/units/$f" "$sysd/$f"; done
  for u in "${watched[@]}"; do show "$here/units/onfailure.conf" "$sysd/$u.service.d/onfailure.conf"; done
  show "$here/smartd.conf" "$conf"
  missing | sed 's/^/MISSING  /'
  ;;
apply)
  need_root
  m=$(missing)
  [ -z "$m" ] || { echo "missing: $m (apt-get install smartmontools sqlite3 jq curl)" >&2; exit 1; }
  install -d -m 0755 "$lib"
  for f in "${scripts[@]}"; do install -m 0755 "$here/$f" "$lib/$f"; done
  for f in "${units[@]}"; do install -D -m 0644 "$here/units/$f" "$sysd/$f"; done
  for u in "${watched[@]}"; do install -D -m 0644 "$here/units/onfailure.conf" "$sysd/$u.service.d/onfailure.conf"; done
  if [ -e "$conf" ] && [ ! -e "$conf.before-care" ]; then cp -p "$conf" "$conf.before-care"; fi
  install -m 0644 "$here/smartd.conf" "$conf"
  sc daemon-reload
  sc enable --now "${timers[@]}"
  sc restart smartmontools
  sc is-active smartmontools
  echo "Installed. Try: sudo systemctl start restore-test && journalctl -u restore-test -n 3 -o cat"
  ;;
remove)
  need_root
  sc disable --now "${timers[@]}" || true
  for f in "${units[@]}"; do rm -f -- "${sysd:?}/${f:?}"; done
  for u in "${watched[@]}"; do
    rm -f -- "${sysd:?}/${u:?}.service.d/onfailure.conf"
    rmdir "${sysd:?}/${u:?}.service.d" 2>/dev/null || true
  done
  for f in "${scripts[@]}"; do rm -f -- "${lib:?}/${f:?}"; done
  rmdir "${lib:?}" 2>/dev/null || true
  if [ -e "$conf.before-care" ]; then mv "$conf.before-care" "$conf"; fi
  sc daemon-reload
  sc restart smartmontools
  echo "Removed."
  ;;
*) echo "usage: install.sh check|apply|remove" >&2; exit 2 ;;
esac
