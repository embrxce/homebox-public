#!/bin/bash
# Telegram connector for Claude on homebox. Existing services are neither changed nor restarted.
#   bash install.sh check          show what would change, no root needed
#   sudo bash install.sh apply     download (1 MB/s, checksums) and install; nothing is started or published
#   sudo bash install.sh login     Telegram login by QR code and the connector password (run it yourself)
#   sudo bash install.sh node      start the services and join the separate Tailscale node
#   sudo bash install.sh publish   open the address to the internet (Funnel, port 443)
#   sudo bash install.sh hide      close it again, everything else keeps running
#   sudo bash install.sh status    state, memory, what is published
#   sudo bash install.sh remove    undo everything
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
commit=d04672836f833ad856077d2ee43412300c2ebec4      # chigwell/telegram-mcp 3.5.54, read before pinning
source_sum=24f605a85529c8f9d61dddf56e9e60235783cf2bd712b53c7ee2779aef304ae8
opt=/opt/tgmcp
etc=/etc/tgmcp
sysd=/etc/systemd/system
units=(tgmcp.service tgmcp-gateway.service tgmcp-node.service)
node_name=${NODE_NAME:-relay}        # visible in public certificate logs, so a neutral word
need_root() { [ "$(id -u)" = 0 ] || { echo "run with sudo" >&2; exit 1; }; }
ts() { tailscale --socket=/run/tgmcp-node/tailscaled.sock "$@"; }
get() { curl -fsS --retry 3 --limit-rate 1M "$1" -o "$2"; }
show() { if [ ! -e "$2" ]; then echo "new      $2"; elif cmp -s "$1" "$2"; then echo "same     $2"; else echo "CHANGED  $2"; fi; }

case "${1:-check}" in
check)
  for u in "${units[@]}"; do show "$here/units/$u" "$sysd/$u"; done
  show "$here/gateway.py" "$opt/gateway.py"
  show "$here/policy.env" "$etc/policy.env"
  for c in python3 curl jq tailscale; do command -v "$c" >/dev/null || echo "MISSING  $c"; done
  python3 -c 'import sys, ensurepip; sys.exit(sys.version_info[:2] != (3, 12))' 2>/dev/null || echo "MISSING  python 3.12 with python3-venv"
  awk '/MemAvailable/ {printf "memory   %d MB available, about 250 MB needed, limits add up to 570 MB\n", $2/1024}' /proc/meminfo
  ;;
apply)
  need_root
  w=$(mktemp -d /var/tmp/tgmcp.XXXXXX)
  trap 'rm -rf -- "${w:?}"' EXIT
  mkdir "$w/wheels" "$w/src"
  while read -r sum url; do
    get "$url" "$w/wheels/${url##*/}"
    echo "$sum  $w/wheels/${url##*/}" | sha256sum -c --quiet
  done < "$here/wheels.txt"
  get "https://codeload.github.com/chigwell/telegram-mcp/tar.gz/$commit" "$w/src.tgz"
  echo "$source_sum  $w/src.tgz" | sha256sum -c --quiet
  tar -xzf "$w/src.tgz" -C "$w/src" --strip-components=1 --no-same-owner
  systemctl stop "${units[@]}" 2>/dev/null || true
  rm -rf -- "${opt:?}/venv" "${opt:?}/telegram-mcp"
  install -d -m 0755 "$opt" "$opt/telegram-mcp"
  install -d -m 0700 "$etc"
  python3 -m venv "$opt/venv"
  "$opt/venv/bin/pip" install -q --no-index --find-links "$w/wheels" "$w/wheels"/*
  cp -r "$w/src/main.py" "$w/src/sanitize.py" "$w/src/telegram_mcp" "$w/src/LICENSE" "$opt/telegram-mcp/"
  install -m 0644 "$here/gateway.py" "$here/login.py" "$opt/"
  chmod -R u=rwX,go=rX "$opt"
  install -m 0600 "$here/policy.env" "$etc/policy.env"
  if [ ! -e "$etc/upstream.env" ]; then
    (umask 077; echo "TELEGRAM_MCP_HTTP_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')" > "$etc/upstream.env")
  fi
  for u in "${units[@]}"; do install -m 0644 "$here/units/$u" "$sysd/$u"; done
  systemctl daemon-reload
  echo "Installed, nothing is running yet. Next: sudo bash install.sh login"
  ;;
login)
  need_root
  systemctl stop tgmcp 2>/dev/null || true
  "$opt/venv/bin/python" "$opt/login.py" "$etc/telegram.env"
  read -rsp "Придумай пароль коннектора (от 12 знаков, ввод не виден): " p; echo
  [ "${#p}" -ge 12 ] || { echo "Короче 12 знаков. Запусти login ещё раз." >&2; exit 1; }
  read -rsp "Ещё раз: " q; echo
  [ "$p" = "$q" ] || { echo "Пароли не совпали. Запусти login ещё раз." >&2; exit 1; }
  (umask 077; echo "TGMCP_PASSWORD_HASH=$(printf '%s\n' "$p" | "$opt/venv/bin/python" "$opt/gateway.py" hash)" > "$etc/password.env")
  echo "Готово. Сохрани пароль в Vaultwarden."
  ;;
node)
  need_root
  if [ ! -e "$etc/telegram.env" ] || [ ! -e "$etc/password.env" ]; then echo "first: sudo bash install.sh login" >&2; exit 1; fi
  systemctl enable --now tgmcp-node
  for _ in $(seq 20); do [ -S /run/tgmcp-node/tailscaled.sock ] && break; sleep 0.5; done
  ts up --hostname="$node_name" --accept-routes=false --accept-dns=false
  host=$(ts status --json | jq -r '.Self.DNSName | rtrimstr(".")')
  [[ $host == *.ts.net ]] || { echo "no name from Tailscale" >&2; exit 1; }
  (umask 077; { cat "$etc/password.env"; echo "TGMCP_HOST=$host"; } > "$etc/gateway.env")
  ts serve --bg --https=8443 http://127.0.0.1:8767
  systemctl enable tgmcp tgmcp-gateway
  systemctl restart tgmcp tgmcp-gateway
  echo "Works inside Tailscale only. Next: sudo bash install.sh publish"
  ;;
publish)
  need_root
  systemctl is-active -q tgmcp-gateway || { echo "gateway is not running" >&2; exit 1; }
  ts funnel --bg --https=443 http://127.0.0.1:8766
  echo "URL for Claude: https://$(ts status --json | jq -r '.Self.DNSName | rtrimstr(".")')/mcp"
  ;;
hide)
  need_root
  ts funnel --https=443 off
  ;;
status)
  need_root
  systemctl show -p Id -p ActiveState -p MemoryCurrent "${units[@]}"
  ts funnel status || true
  ;;
remove)
  need_root
  ts funnel reset 2>/dev/null || true
  ts logout 2>/dev/null || true
  systemctl disable --now "${units[@]}" 2>/dev/null || true
  for u in "${units[@]}"; do rm -f -- "${sysd:?}/${u:?}"; done
  systemctl daemon-reload
  rm -rf -- /opt/tgmcp /etc/tgmcp /var/lib/private/tgmcp /var/lib/private/tgmcp-gateway /var/lib/private/tgmcp-node
  rm -f -- /var/lib/tgmcp /var/lib/tgmcp-gateway /var/lib/tgmcp-node
  echo "Removed. Also: Telegram, Settings, Devices: end the session «homebox (Claude)»; my.telegram.org keeps the api_id."
  ;;
*) echo "usage: install.sh check|apply|login|node|publish|hide|status|remove" >&2; exit 2 ;;
esac
