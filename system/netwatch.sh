#!/bin/bash
# Wi-Fi self-heal: router unreachable 3 checks in a row -> reconnect Wi-Fi; still down after 10 -> reboot.
# Reboot at most once per hour: during a power cut the router is off but the laptop runs on battery,
# and without this guard homebox would reboot every 10 minutes for the whole outage.
S=/run/netwatch.count; R=/var/lib/netwatch.last-reboot
n=$(cat $S 2>/dev/null || echo 0)
if ping -c 2 -W 2 192.168.1.1 >/dev/null 2>&1; then echo 0 > $S; exit 0; fi
n=$((n+1)); echo $n > $S; logger -t netwatch "router unreachable ($n)"
/usr/sbin/iw dev wlp0s12f0 set power_save off 2>/dev/null
if [ $((n % 3)) -eq 0 ] && [ $n -lt 10 ] || [ $((n % 15)) -eq 0 ]; then
  logger -t netwatch "reconnecting Wi-Fi"; rfkill unblock all
  systemctl restart "netplan-wpa-wlp0s12f0.service" 2>/dev/null; networkctl reconfigure wlp0s12f0
fi
if [ $n -ge 10 ]; then
  last=$(cat $R 2>/dev/null || echo 0); now=$(date +%s)
  if [ $((now - last)) -ge 3600 ]; then
    echo $now > $R; logger -t netwatch "rebooting"
    echo "$(date "+%F %T") homebox: Wi-Fi не поднялся 10 мин, перезагрузка" >> /var/lib/pcwatch/events.log
    systemctl reboot
  fi
fi
