#!/bin/bash
# homebox health alerts via notify (ntfy), every 5 min (healthwatch.timer). At most one alert per type per hour.
# DNS (cached answer) > 200 ms 3 checks in a row | MemAvailable < 300 MB | load1 > 6 for 15 min | / > 90%.
S=/var/lib/healthwatch; mkdir -p $S
alert() { # type, title, message
  local f=$S/$1.last now; now=$(date +%s)
  [ $((now - $(cat $f 2>/dev/null || echo 0))) -lt 3600 ] && return
  echo $now > $f; /usr/local/bin/notify "$2" "$3" 4
  echo "$(date '+%F %T') $2: $3" >> /var/lib/pcwatch/events.log
}
streak() { # type, condition(0/1) -> prints streak length
  local f=$S/$1.streak n=0
  [ "$2" = 1 ] && n=$(( $(cat $f 2>/dev/null || echo 0) + 1 ))
  echo $n > $f; echo $n
}
dig +short +time=2 +tries=1 @192.168.1.10 google.com >/dev/null 2>&1   # warm the cache
ms=$(dig +time=2 +tries=1 @192.168.1.10 google.com 2>/dev/null | awk '/Query time/{print $4}'); ms=${ms:-9999}
[ "$(streak dns $([ "$ms" -gt 200 ] && echo 1 || echo 0))" -ge 3 ] && alert dns "homebox: DNS тормозит" "AdGuard отвечает ${ms} мс (3 проверки подряд > 200 мс)"
mem=$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo)
[ "$mem" -lt 300 ] && alert mem "homebox: мало памяти" "Свободно ${mem} МБ"
load=$(cut -d' ' -f1 /proc/loadavg)
[ "$(streak load $(awk -v l="$load" 'BEGIN{print (l>6)?1:0}'))" -ge 3 ] && alert load "homebox: высокая нагрузка" "load1=${load} уже 15 минут"
disk=$(df --output=pcent / | tail -1 | tr -dc 0-9)
[ "$disk" -gt 90 ] && alert disk "homebox: диск заполнен" "/ занят на ${disk}%"
exit 0
