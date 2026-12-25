# Учебная «машина» для лабораторий: Ubuntu 24.04 с systemd внутри контейнера.
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
      systemd systemd-sysv dbus nginx openssh-server cron python3 \
      nftables iproute2 iputils-ping dnsutils curl lsof procps psmisc strace tcpdump \
      vim-tiny nano less man-db bash-completion ca-certificates \
  && rm -rf /var/lib/apt/lists/* \
  && ln -sf /usr/bin/vim.tiny /usr/local/bin/vim \
  && sed -i '/\[::\]/d' /etc/nginx/sites-available/default \
  && systemctl disable nginx ssh cron \
  && systemctl mask systemd-udevd systemd-networkd systemd-resolved systemd-logind getty@tty1 console-getty apt-daily.timer apt-daily-upgrade.timer 2>/dev/null \
  && echo 'PS1="\[\e[33m\][лаба]\[\e[0m\] \u@\h:\w\\$ "' >> /root/.bashrc
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
