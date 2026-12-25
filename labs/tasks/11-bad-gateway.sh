TITLE="502 Bad Gateway"; LEVEL=3; TOPIC="reverse proxy, journalctl, права службы"
STORY="nginx стоит перед приложением shop и отдаёт 502.
Нужно: http://localhost отвечает «shop ok», приложение по-прежнему работает от пользователя shop."
HINTS=("502 значит, что nginx жив, а приложение за ним не отвечает. Смотри systemctl status shop и journalctl -u shop -n 20"
"Приложению некуда писать: каталог /var/lib/shop принадлежит root. Отдай его пользователю shop"
"Приложение запустилось, а 502 остался? Сравни порт в /etc/shop.env с proxy_pass в /etc/nginx/sites-enabled/default")
ASK="1) Чем 502 отличается от 504 и от 500?
2) Зачем ставить nginx перед приложением?
3) Служба перезапускается по кругу. Где искать причину?"
ANSWER="1) 502: приложение не приняло соединение или ответило мусором. 504: не ответило вовремя. 500: само упало на запросе.
2) HTTPS, статика, лимиты, несколько приложений на одном порту, само приложение не торчит наружу.
3) journalctl -u служба, первая ошибка после старта, а не последняя строка про restart."
setup() {
  useradd -r -s /usr/sbin/nologin shop; mkdir -p /opt/shop /var/lib/shop; chmod 755 /var/lib/shop
  cat > /opt/shop/shop.py <<'P'
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
open("/var/lib/shop/orders.db", "a").close()
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"shop ok\n")
HTTPServer(("127.0.0.1", int(os.environ["PORT"])), H).serve_forever()
P
  echo 'PORT=5001' > /etc/shop.env
  printf '[Unit]\nDescription=Shop\n[Service]\nUser=shop\nEnvironmentFile=/etc/shop.env\nExecStart=/usr/bin/python3 /opt/shop/shop.py\nRestart=always\nRestartSec=3\n[Install]\nWantedBy=multi-user.target\n' > /etc/systemd/system/shop.service
  printf 'server {\n  listen 80 default_server;\n  location / { proxy_pass http://127.0.0.1:5000; }\n}\n' > /etc/nginx/sites-enabled/default
  systemctl daemon-reload; systemctl enable --now shop nginx
}
check() {
  t "сайт отвечает «shop ok»" sh -c 'for i in 1 2 3 4 5; do curl -s --max-time 3 http://localhost | grep -q "shop ok" && exit 0; sleep 1; done; exit 1'
  t "через nginx, а не напрямую" sh -c 'curl -sI --max-time 3 http://localhost | grep -qi "^server: nginx"'
  t "shop работает от пользователя shop" sh -c 'p=$(systemctl show -p MainPID --value shop); [ "$p" != 0 ] && [ "$(ps -o user= -p "$p" | tr -d " ")" = shop ]'
  t "каталог данных не открыт всем на запись" sh -c '[ -z "$(find /var/lib/shop -maxdepth 0 -perm -o+w)" ]'
}
solve() { chown shop: /var/lib/shop; echo 'PORT=5000' > /etc/shop.env; systemctl restart shop; sleep 1; }
