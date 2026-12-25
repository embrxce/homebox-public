#!/usr/bin/env bash
# homebox base setup after a clean Ubuntu Server 24.04 install. Run as: sudo bash 01-base.sh <tailscale-authkey>
set -euo pipefail
TSKEY="${1:?tailscale auth key required}"
log() { echo "$(date '+%F %T') $*" | tee -a /var/log/homebox-setup.log; }

log "2. debloat: snapd, cloud-init (after first boot), unneeded services"
systemctl disable --now snapd.socket snapd.service 2>/dev/null || true
apt-get purge -y snapd multipath-tools modemmanager 2>/dev/null || true
mkdir -p /etc/cloud && touch /etc/cloud/cloud-init.disabled   # keep netplan Wi-Fi config, just stop cloud-init
rm -rf /snap /var/snap /var/lib/snapd
systemctl disable --now ModemManager 2>/dev/null || true
apt-get autoremove -y --purge

log "3. performance: CPU governor performance, swappiness, journald size"
apt-get install -y linux-tools-common cpufrequtils >/dev/null || true
echo 'GOVERNOR="performance"' > /etc/default/cpufrequtils
systemctl restart cpufrequtils 2>/dev/null || true
printf 'vm.swappiness=10\nvm.vfs_cache_pressure=50\n' > /etc/sysctl.d/90-homebox.conf
sysctl --system >/dev/null
mkdir -p /etc/systemd/journald.conf.d && printf '[Journal]\nSystemMaxUse=200M\n' > /etc/systemd/journald.conf.d/size.conf
systemctl restart systemd-journald

log "4. unattended security updates"
apt-get install -y unattended-upgrades >/dev/null
dpkg-reconfigure -f noninteractive unattended-upgrades

log "5. Tailscale"
curl -fsSL https://tailscale.com/install.sh | sh
tailscale up --authkey="$TSKEY" --hostname=homebox --ssh=false
tailscale ip -4

log "6. Cockpit web panel (port 9090)"
apt-get install -y --no-install-recommends cockpit cockpit-storaged >/dev/null || apt-get install -y --no-install-recommends cockpit >/dev/null
systemctl enable --now cockpit.socket

log "7. health: SMART, sensors"
systemctl enable --now smartmontools 2>/dev/null || systemctl enable --now smartd 2>/dev/null || true
smartctl -H /dev/sda | tail -2
cat /sys/bus/platform/drivers/ideapad_acpi/*/conservation_mode 2>/dev/null | sed 's/^/battery conservation: /'
free -m
log "base setup done"
