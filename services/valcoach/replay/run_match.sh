#!/bin/bash
# usage: run_match.sh MATCH_ID     .vrf -> ~/vrf/csv/MATCH_ID/  (both steps offline, 2 CPUs, low priority)
set -euo pipefail
ID=$1; V=${VRF_HOME:-$HOME/vrf}; SRC=${VRF_SRC:-$HOME/src-review/vrfkit-up}; REPLAYS=${VRF_REPLAYS:-/srv/backup/pc/ValorantReplays}
[[ $ID =~ ^[0-9a-f-]{36}$ ]] || { echo "bad match id"; exit 2; }
D="sudo -n docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges --cpus 2 --cpu-shares 128 --blkio-weight 10 --memory 1800m --memory-swap 3600m --user $(id -u):$(id -g)"
W=$V/work/$ID; rm -rf "$W" "$V/csv/$ID.part"; mkdir -p "$W" "$V/csv/$ID.part"; trap 'rm -rf "$W" "$V/csv/$ID.part"' EXIT
$D -v "$V/target-up/release/vrfkit:/vrfkit:ro" -v "$REPLAYS:/replays:ro" -v "$W:/w" rust:1.86-slim-bookworm nice -n 15 /vrfkit export "/replays/$ID.vrf" --out /w/export > "$W/log" 2>&1 || { tail -3 "$W/log"; exit 1; }
$D -e PYTHONPATH=/py -e PYTHONDONTWRITEBYTECODE=1 -v "$V/py:/py:ro" -v "$SRC/tools:/tools:ro" -v "$V/vrf_csv.py:/vrf_csv.py:ro" -v "$V/me.txt:/me.txt:ro" -v "$W:/w:ro" -v "$V/csv/$ID.part:/o" --tmpfs /tmp:size=200m,mode=1777 \
  python:3.12-slim nice -n 15 python /vrf_csv.py --export /w/export --tools /tools --me-file /me.txt --match-id "$ID" --out /o
rm -rf "$V/csv/$ID"; mv "$V/csv/$ID.part" "$V/csv/$ID"
