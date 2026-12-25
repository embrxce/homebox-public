TITLE="Процесс, который возвращается"; LEVEL=3; TOPIC="ps, таймеры, cron, поиск источника"
STORY="Что-то ест процессор. Убиваешь процесс, а через несколько секунд он снова тут.
Нужно: найти всё, что его запускает (мест больше одного), выключить и удалить сам скрипт."
HINTS=("Кто грузит: top или ps aux --sort=-%cpu | head. Откуда взялся: systemctl status <PID>"
"Таймеры: systemctl list-timers --all. Выключить: systemctl disable --now имя.timer, потом останови и службу"
"Второе место: cron. Загляни в /etc/cron.d, /etc/crontab и crontab -l. Сам скрипт лежит в скрытой папке")
ASK="1) Где ещё программа может прописать себе автозапуск?
2) Чем SIGTERM отличается от SIGKILL?
3) Load average 4 на четырёх ядрах: это много?"
ANSWER="1) Службы и таймеры systemd (и пользовательские), cron, at, .bashrc и .profile, rc.local.
2) SIGTERM просит завершиться и даёт прибраться, SIGKILL ядро выполняет сразу, перехватить его нельзя.
3) Это полная загрузка без очереди. Но в load входят и процессы, ждущие диск, поэтому смотрят ещё и wa."
setup() {
  mkdir -p /usr/local/lib/.cache; printf '#!/bin/bash\nexec -a "[kworker/u8:2]" bash -c "while :; do :; done"\n' > /usr/local/lib/.cache/upd; chmod +x /usr/local/lib/.cache/upd
  printf '[Unit]\nDescription=System update helper\n[Service]\nExecStart=/usr/local/lib/.cache/upd\n' > /etc/systemd/system/sys-helper.service
  printf '[Unit]\nDescription=System update helper timer\n[Timer]\nOnActiveSec=1\nOnUnitInactiveSec=5\nAccuracySec=1\n[Install]\nWantedBy=timers.target\n' > /etc/systemd/system/sys-helper.timer
  echo '* * * * * root systemctl start sys-helper.timer sys-helper.service' > /etc/cron.d/sysstat-helper
  systemctl daemon-reload; systemctl enable --now cron sys-helper.timer
}
check() {
  t "таймер остановлен и выключен" sh -c '! systemctl is-active --quiet sys-helper.timer && ! systemctl is-enabled --quiet sys-helper.timer'
  t "второй источник запуска убран" sh -c '! grep -rqs sys-helper /etc/cron.d /etc/crontab /var/spool/cron'
  t "скрипт удалён" test ! -e /usr/local/lib/.cache/upd
  t "cron работает (его выключать не надо)" systemctl is-active --quiet cron
  t "процесс не вернулся за 8 секунд" sh -c 'sleep 8; ! pgrep -f "^\[kworker/u8:2\]" >/dev/null'
}
solve() {
  rm -f /etc/cron.d/sysstat-helper; systemctl disable --now sys-helper.timer; systemctl stop sys-helper.service
  rm -rf /usr/local/lib/.cache /etc/systemd/system/sys-helper.*; systemctl daemon-reload
}
