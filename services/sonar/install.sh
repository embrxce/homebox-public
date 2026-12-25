#!/bin/bash
# Сонар на homebox. Запускать от claude: sudo нужен для пакета alsa-utils и системной службы с доступом к звуку.
#   bash install.sh apply     поставить или обновить
#   bash install.sh apply without-service    то же, но без службы: только для проверки звука
#   bash install.sh remove    убрать программу и службу (пакет alsa-utils остаётся)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
app=$HOME/apps/sonar unit=/etc/systemd/system/sonar.service
numpy=https://files.pythonhosted.org/packages/65/af/aa78d1a88805456e212b65461354cd943197fb9acecc4c90fd12295123a3/numpy-2.5.3-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl
sum=b7e18c623bb5c95acb3b3328861272816ba199fb531921c5d6d0b675f1fde9e3
[ "$(id -u)" != 0 ] || { echo "запускать от пользователя claude" >&2; exit 1; }

case "${1:-}" in
apply)
  command -v arecord >/dev/null || sudo apt-get install -o Acquire::http::Dl-Limit=1000 -y -q --no-install-recommends alsa-utils
  mkdir -p "$app/fonts"
  cp "$here/sonar.py" "$here/dsp.py" "$here/page.html" "$app/"
  cp "$here"/../valcoach/fonts/* "$app/fonts/"
  [ -x "$app/venv/bin/python" ] || python3 -m venv "$app/venv"
  if ! "$app/venv/bin/python" -c 'import numpy' 2>/dev/null; then
    # Скорость ограничена: весь дом сидит на том же роутере.
    tmp=$(mktemp -d) && trap 'rm -rf -- "${tmp:?}"' EXIT
    curl -fsS --limit-rate 1M --retry 3 -o "$tmp/numpy-2.5.3-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl" "$numpy"
    echo "$sum  $tmp/numpy-2.5.3-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl" | sha256sum -c --quiet
    "$app/venv/bin/pip" install -q --disable-pip-version-check --no-index "$tmp"/*.whl
  fi
  [ "${2:-}" != without-service ] || exit 0
  sudo install -m 644 "$here/../../system/units/sonar.service" "$unit"
  sudo systemctl daemon-reload
  sudo systemctl enable sonar.service
  sudo systemctl restart sonar.service
  ;;
remove)
  sudo systemctl disable --now sonar.service || true
  sudo rm -f -- "$unit"
  sudo systemctl daemon-reload
  rm -rf -- "${app:?}"
  ;;
*) sed -n '2,5p' "$0"; exit 2 ;;
esac
