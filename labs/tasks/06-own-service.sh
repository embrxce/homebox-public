TITLE="Напиши свою службу"; LEVEL=2; TOPIC="unit-файлы, Restart, User"
STORY="В /opt/app/app.py лежит программа, она слушает порт 8000. Сейчас её запускают руками.
Нужно: служба app (/etc/systemd/system/app.service), которая работает от пользователя app,
стартует при загрузке и сама поднимается, если процесс убили."
HINTS=("Пользователь: useradd -r -s /usr/sbin/nologin app. Пример любой службы: systemctl cat cron"
"В [Service] нужны ExecStart, User и Restart, в [Install] нужен WantedBy=multi-user.target"
"После создания файла: systemctl daemon-reload, потом systemctl enable --now app. Перезапуск проверь через systemctl kill -s KILL app")
ASK="1) Чем Restart=always отличается от Restart=on-failure?
2) Зачем нужен daemon-reload?
3) Почему службу не запускают от root?"
ANSWER="1) always поднимает и после нормального завершения, on-failure только после сбоя.
2) systemd держит разобранные unit-файлы в памяти, команда заставляет перечитать их с диска.
3) Если службу взломают, злоумышленник получит только права её пользователя."
setup() {
  mkdir -p /opt/app; cat > /opt/app/app.py <<'P'
from http.server import BaseHTTPRequestHandler, HTTPServer
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"app ok\n")
HTTPServer(("0.0.0.0", 8000), H).serve_forever()
P
}
check() {
  t "служба app запущена" systemctl is-active --quiet app
  t "app в автозапуске" systemctl is-enabled --quiet app
  t "работает от пользователя app" sh -c 'p=$(systemctl show -p MainPID --value app); [ "$p" != 0 ] && [ "$(ps -o user= -p "$p" | tr -d " ")" = app ]'
  t "порт 8000 отвечает" sh -c 'curl -sf --max-time 5 localhost:8000 | grep -q "app ok"'
  systemctl kill -s KILL app 2>/dev/null
  t "поднялась сама после kill -9" sh -c 'for i in $(seq 12); do sleep 1; curl -sf --max-time 1 localhost:8000 >/dev/null && exit 0; done; exit 1'
}
solve() {
  useradd -r -s /usr/sbin/nologin app
  cat > /etc/systemd/system/app.service <<'U'
[Unit]
Description=Lab app
After=network.target
[Service]
User=app
ExecStart=/usr/bin/python3 /opt/app/app.py
Restart=always
RestartSec=2
[Install]
WantedBy=multi-user.target
U
  systemctl daemon-reload; systemctl enable --now app; sleep 1
}
