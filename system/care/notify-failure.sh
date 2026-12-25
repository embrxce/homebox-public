#!/bin/bash
# OnFailure=notify-failure@%n.service: push "unit X failed", at most once an hour per unit.
# ntfy.sh is a public server, so only the unit name goes out, never journal lines.
set -u
unit=$(printf '%s' "${1:-?}" | tr -cd 'A-Za-z0-9@._:-' | head -c 100)
dir=${STATE_DIR:-/run/notify-failure}
mkdir -p "$dir"
stamp="$dir/$unit"
now=$(date +%s)
last=$(cat "$stamp" 2>/dev/null || echo 0)
[ $((now - last)) -lt 3600 ] && exit 0
echo "$now" > "$stamp"
"${NOTIFY:-/usr/local/bin/notify}" "homebox: сбой $unit" "Смотреть: journalctl -u $unit -n 30" 4
