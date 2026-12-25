#!/bin/bash
# hc-ping.sh <name>: ping an external dead man's switch (healthchecks.io), so silence itself raises an alarm.
# /etc/homebox-healthchecks (root, 0600) holds lines "<name> <ping URL>". No file or no such name: do nothing.
set -uo pipefail
conf=${HC_CONF:-/etc/homebox-healthchecks}
[ -r "$conf" ] || exit 0
url=$(awk -v n="${1:?name}" '$1 == n {print $2; exit}' "$conf")
[[ $url =~ ^https://[A-Za-z0-9./_-]+$ ]] || exit 0
printf 'url = "%s"\n' "$url" | curl -q -fsS -m 10 --retry 3 -o /dev/null -K - || true   # stdin: the URL is a secret, keep it out of ps
