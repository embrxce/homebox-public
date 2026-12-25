#!/bin/sh
# homebox firewall: everything closed from outside except the home LAN (192.168.1.0/24) and Tailscale.
# Jellyfin runs with --network host, so its ports go through ufw. Vaultwarden is bound to 127.0.0.1.
# Safety net when changing rules over SSH:  echo 'ufw --force disable' | sudo at now + 15 minutes
set -e
LAN=192.168.1.0/24
ufw --force reset
ufw default deny incoming
ufw default allow outgoing
ufw allow in on tailscale0 comment 'Tailscale tailnet'
ufw allow 41641/udp comment 'Tailscale direct'
ufw allow from $LAN to any port 22 proto tcp comment 'SSH'
ufw allow from $LAN to any port 53 comment 'DNS AdGuard'
ufw allow from $LAN to any port 139,445 proto tcp comment 'Samba'
ufw allow from $LAN to any port 137,138 proto udp comment 'NetBIOS'
ufw allow from $LAN to any port 8080 proto tcp comment 'AdGuard UI'
ufw allow from $LAN to any port 9090 proto tcp comment 'Cockpit'
ufw allow from $LAN to any port 8096 proto tcp comment 'Jellyfin'
ufw allow from $LAN to any port 7359 proto udp comment 'Jellyfin discovery'
ufw allow from $LAN to any port 1900 proto udp comment 'DLNA/SSDP'
ufw allow proto udp from $LAN port 1900 comment 'SSDP replies to Jellyfin PlayTo'
ufw allow from $LAN to any port 5353 proto udp comment 'mDNS'
ufw allow from $LAN to any port 8097 proto tcp comment 'tv media/control page'
ufw allow from $LAN to any port 3000 proto tcp comment 'Grafana'
ufw --force enable
ufw status verbose
