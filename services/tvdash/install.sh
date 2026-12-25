#!/bin/bash
# Установка и обновление tvdash на homebox: sudo bash install.sh. Повторный запуск безопасен.
# Удаление: sudo bash install.sh remove
set -euo pipefail
cd "$(dirname "$0")"
U=/etc/systemd/system
if [ "${1:-}" = remove ]; then
  systemctl disable --now tvdash-watch.timer tvdash-hotplug.service tvdash.service || true
  systemctl stop tvdash-kiosk.service || true
  if id tvkiosk >/dev/null 2>&1; then rm -rf "$U/user-$(id -u tvkiosk).slice.d"; fi
  rm -f $U/tvdash.service $U/tvdash-kiosk.service $U/tvdash-hotplug.service $U/tvdash-watch.service $U/tvdash-watch.timer /etc/udev/rules.d/90-tvdash.rules /etc/pam.d/tvdash
  rm -rf /opt/tvdash /var/lib/tvdash-kiosk
  systemctl daemon-reload; udevadm control --reload
  userdel tvkiosk || true
  exit
fi
command -v google-chrome >/dev/null || { echo "Нужен google-chrome" >&2; exit 1; }
command -v cage >/dev/null || NEEDRESTART_SUSPEND=1 DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends cage
id tvkiosk >/dev/null 2>&1 || useradd --system --user-group --home-dir /var/lib/tvdash-kiosk --shell /usr/sbin/nologin tvkiosk
usermod -aG video,render tvkiosk
install -d /opt/tvdash
rm -rf /opt/tvdash/www
cp -r tvdash.py www /opt/tvdash/
chmod -R u=rwX,go=rX /opt/tvdash
install -m 755 tvdash-hotplug tvdash-watch /opt/tvdash/
install -m 644 tvdash.service tvdash-kiosk.service tvdash-hotplug.service tvdash-watch.service tvdash-watch.timer $U/
install -D -m 644 user-slice.conf "$U/user-$(id -u tvkiosk).slice.d/tvdash.conf"
install -m 644 90-tvdash.rules /etc/udev/rules.d/
install -m 644 pam-tvdash /etc/pam.d/tvdash
systemctl daemon-reload
udevadm control --reload
systemctl enable tvdash.service tvdash-hotplug.service
systemctl restart tvdash.service
systemctl restart tvdash-hotplug.service
systemctl enable --now tvdash-watch.timer
