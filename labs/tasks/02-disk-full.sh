TITLE="Диск полон, а файлов нет"; LEVEL=2; TOPIC="df, du, lsof"
STORY="Раздел /data забит под завязку, хотя du показывает, что файлов там почти нет.
Нужно: освободить место, не потеряв /data/important.db. Служба collector должна работать."
HINTS=("Сравни df -h /data и du -sh /data. Разница и есть загадка."
"Файл удалили, но процесс держит его открытым, и место не освобождается. Ищи: lsof +L1"
"Процесс нужно заставить закрыть файл. Самое простое: systemctl restart collector")
ASK="1) Почему место не освобождается после rm?
2) Как правильно ротировать лог работающей службы?
3) Диск «полон», а df -h показывает свободное место. Что ещё могло закончиться?"
ANSWER="1) rm убирает имя, а данные живут, пока файл открыт хотя бы одним процессом.
2) logrotate с сигналом службе (postrotate) или copytruncate.
3) Inode: df -i."
setup() {
  mkdir -p /data; mount -t tmpfs -o size=32m tmpfs /data
  head -c 100000 /dev/urandom > /data/important.db; sha256sum /data/important.db > /var/lib/.lab02
  cat > /usr/local/bin/collector.py <<'P'
import signal, time
f = open("/data/collector.log", "a")
def spam(*_):
    try:
        for _ in range(400): f.write("x" * 100000); f.flush()
    except OSError: pass
signal.signal(signal.SIGUSR1, spam)
f.write("start\n"); f.flush()
while True: time.sleep(1)
P
  printf '[Unit]\nDescription=Log collector\n[Service]\nExecStart=/usr/bin/python3 /usr/local/bin/collector.py\n[Install]\nWantedBy=multi-user.target\n' > /etc/systemd/system/collector.service
  systemctl daemon-reload; systemctl enable --now collector; sleep 1
  systemctl kill -s USR1 collector; sleep 2; rm -f /data/collector.log
}
check() {
  t "/data занят меньше чем наполовину" sh -c '[ "$(df --output=pcent /data | tail -1 | tr -dc 0-9)" -lt 50 ]'
  t "/data это всё ещё отдельный раздел" mountpoint -q /data
  t "important.db цел" sha256sum -c --status /var/lib/.lab02
  t "collector работает" systemctl is-active --quiet collector
}
solve() { lsof +L1; systemctl restart collector; }
