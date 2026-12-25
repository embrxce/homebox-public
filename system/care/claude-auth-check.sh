#!/bin/bash
# Daily, as user claude: warn when the claude.ai login that Remote Control needs is about to end.
# Using Claude Code does not extend the login; only a new /login does.
set -uo pipefail
claude=${CLAUDE:-$HOME/.local/bin/claude}
notify=${NOTIFY:-/usr/local/bin/notify}
warn_days=${WARN_DAYS:-7}
how="Обновить: ssh claude@homebox, затем claude и /login"
say() { "$notify" "homebox: вход Claude" "$1" "$2"; echo "$1"; }

if ! json=$(timeout 60 "$claude" auth status 2>/dev/null); then
  say "Вход пропал, Remote Control не работает. $how" 4
  exit 0
fi
exp=$(jq -r '.loginExpiresAt // empty' <<<"$json" 2>/dev/null)
if [[ ! $exp =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:.]+(Z|[+-][0-9:]+)$ ]] || ! end=$(date -d "$exp" +%s 2>/dev/null); then
  echo "login is valid, but this claude version shows no loginExpiresAt"   # journal only: a daily push would be noise
  exit 0
fi
days=$(( (end - $(date +%s)) / 86400 ))
if [ "$days" -lt "$warn_days" ]; then say "Вход Claude закончится через $days дн. $how" 3
else echo "login is valid for $days more days"; fi
