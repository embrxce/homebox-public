#!/bin/sh
r=$(speedtest-cli --simple --secure 2>/dev/null | tr '\n' ' ')
echo "$(date '+%F %T') $r" >> /var/log/speedlog.log
