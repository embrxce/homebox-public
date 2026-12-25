#!/bin/sh
ts=$(date '+%F %T')
for h in 192.168.1.1 8.8.8.8 1.1.1.1 speedtest.tele2.net; do
  r=$(ping -c 5 -i 0.3 -W 2 -q $h 2>/dev/null | tail -2 | tr '\n' ' ')
  loss=$(echo "$r" | grep -o '[0-9.]*% packet loss' | cut -d% -f1)
  avg=$(echo "$r" | grep -o '= [0-9./]*' | cut -d/ -f2)
  echo "$ts $h loss=${loss:-100}% avg=${avg:-NA}ms" >> /var/log/pinglog.log
done
