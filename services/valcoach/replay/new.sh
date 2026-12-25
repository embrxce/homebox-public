#!/bin/bash
# Разбирает повторы, которых ещё нет в ~/vrf/csv, свежие первыми. Неудачные помечает в ~/vrf/skip и больше не трогает (после обновления vrfkit: rm ~/vrf/skip/*).
set -uo pipefail
V=${VRF_HOME:-$HOME/vrf}; REPLAYS=${VRF_REPLAYS:-/srv/backup/pc/ValorantReplays}; RUN=${VRF_RUN:-$V/run_match.sh}
mkdir -p "$V/skip" "$V/csv"
exec 9> "$V/lock"; flock -n 9 || exit 0
ls -t "$REPLAYS" 2>/dev/null | grep -E '^[0-9a-f-]{36}\.vrf$' | while read -r f; do
  id=${f%.vrf}
  [ -d "$V/csv/$id" ] || [ -e "$V/skip/$id" ] && continue
  [ -n "$(find "$REPLAYS/$f" -mmin +3)" ] || continue                             # ещё копируется
  [ "$(df --output=avail -m "$V" | tail -1)" -gt 5000 ] || { echo "мало места"; exit 1; }
  if out=$("$RUN" "$id" 2>&1 < /dev/null); then echo "$id: $out"; else echo "$id: не разобран, $out"; echo "$out" > "$V/skip/$id"; fi
done
