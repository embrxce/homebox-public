# shellcheck shell=bash
TITLE="Бэкап по расписанию"; LEVEL=3; TOPIC="bash, tar, systemd timer"
STORY="Каталог /srv/docs нужно каждую ночь складывать в архив .tar.gz в /backup.
Нужно: backup.service делает один архив с уникальным именем (до секунд), backup.timer запускает
его раз в сутки. Хранить не больше 5 последних архивов. Оригиналы в /srv/docs не менять."
HINTS=("Скрипт: tar -czf /backup/docs-\$(date +%F-%H%M%S).tar.gz -C /srv docs"
"Удалить всё, кроме 5 новых: ls -1t /backup/docs-*.tar.gz | tail -n +6 | xargs -r rm --"
"Служба: Type=oneshot и ExecStart=/usr/local/bin/backup.sh (chmod +x). Таймер: OnCalendar=daily, Persistent=true, [Install] WantedBy=timers.target. Включают именно таймер")
ASK="1) Зачем таймеру Persistent=true?
2) Чем systemd timer удобнее cron?
3) Почему бэкап без проверки восстановления не считается бэкапом?"
ANSWER="1) Если машина была выключена в нужное время, задание выполнится при следующем включении.
2) Логи в journalctl, видно статус и следующий запуск, есть зависимости и лимиты.
3) Архив может быть пустым, битым или неполным, и узнаешь ты об этом в день аварии."
setup() {
  mkdir -p /srv/docs/2026 /backup; for i in 1 2 3; do echo "Документ $i $RANDOM" > "/srv/docs/2026/doc $i.txt"; done
  (cd /srv/docs && find . -type f -print0 | sort -z | xargs -0 sha256sum) > /var/lib/.lab07
}
check() {
  t "backup.timer включён и ждёт" sh -c 'systemctl is-enabled --quiet backup.timer && systemctl is-active --quiet backup.timer'
  old=$(ls -1t /backup/*.tar.gz 2>/dev/null | head -1)
  t "backup.service отрабатывает 7 раз подряд" sh -c 'for i in 1 2 3 4 5 6 7; do systemctl reset-failed backup.service; systemctl start backup.service || exit 1; sleep 1.1; done'
  new=$(ls -1t /backup/*.tar.gz 2>/dev/null | head -1)
  t "появился новый архив" test -n "$new" -a "$new" != "$old"
  t "архивов ровно 5" sh -c '[ "$(ls -1 /backup/*.tar.gz 2>/dev/null | wc -l)" = 5 ]'
  rm -rf /tmp/.r; mkdir /tmp/.r; tar -xzf "$new" -C /tmp/.r 2>/dev/null
  t "из архива всё восстанавливается" sh -c 'd=$(dirname "$(find /tmp/.r -type d -name 2026 | head -1)"); cd "$d" && sha256sum -c --status /var/lib/.lab07'
  t "оригиналы не тронуты" sh -c 'cd /srv/docs && sha256sum -c --status /var/lib/.lab07'
}
solve() {
  cat > /usr/local/bin/backup.sh <<'S'
#!/bin/bash
set -euo pipefail
tar -czf "/backup/docs-$(date +%F-%H%M%S).tar.gz" -C /srv docs
ls -1t /backup/docs-*.tar.gz | tail -n +6 | xargs -r rm --
S
  chmod +x /usr/local/bin/backup.sh
  printf '[Unit]\nDescription=Backup docs\n[Service]\nType=oneshot\nExecStart=/usr/local/bin/backup.sh\n' > /etc/systemd/system/backup.service
  printf '[Unit]\nDescription=Nightly backup\n[Timer]\nOnCalendar=daily\nPersistent=true\n[Install]\nWantedBy=timers.target\n' > /etc/systemd/system/backup.timer
  systemctl daemon-reload; systemctl enable --now backup.timer
}
