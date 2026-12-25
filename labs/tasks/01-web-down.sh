TITLE="Сайт не поднимается"; LEVEL=1; TOPIC="systemd, nginx, порты"
STORY="Коллега что-то поправил в nginx и ушёл в отпуск. Сайт лежит.
Нужно: http://localhost снова отдаёт «Сайт homebox», nginx стартует сам после перезагрузки,
а то, что мешало, больше не запускается."
HINTS=("Начни с systemctl status nginx и nginx -t. Последняя покажет файл и строку."
"Синтаксис починил, а он всё равно не стартует? Посмотри, кто слушает порт: ss -ltnp"
"Процесс на порту 80 принадлежит службе. Найди её: systemctl status <PID>. Останови и выключи: systemctl disable --now")
ASK="1) Чем systemctl enable отличается от start?
2) Как узнать, какая служба запустила процесс с известным PID?
3) Почему после правки конфига лучше reload, а не restart?"
ANSWER="1) start запускает сейчас, enable включает автозапуск при загрузке.
2) systemctl status <PID> или cat /proc/<PID>/cgroup.
3) reload перечитывает конфиг без обрыва соединений. При ошибке в конфиге старые процессы продолжают работать."
setup() {
  echo '<h1>Сайт homebox</h1>' > /var/www/html/index.html
  rm -f /etc/nginx/sites-enabled/default
  printf 'server {\n    listen 80 default_server;\n    root /var/www/html\n    index index.html;\n}\n' > /etc/nginx/sites-enabled/homebox
  mkdir -p /opt/old-site && echo 'старый сайт' > /opt/old-site/index.html
  printf '[Unit]\nDescription=Old site (2019)\n[Service]\nExecStart=/usr/bin/python3 -m http.server 80 --directory /opt/old-site\nRestart=always\n[Install]\nWantedBy=multi-user.target\n' > /etc/systemd/system/old-site.service
  systemctl daemon-reload; systemctl enable --now old-site; systemctl start nginx || true
}
check() {
  t "nginx запущен" systemctl is-active --quiet nginx
  t "nginx в автозапуске" systemctl is-enabled --quiet nginx
  t "localhost отдаёт новый сайт" sh -c 'curl -sf --max-time 5 http://localhost | grep -q "Сайт homebox"'
  t "мешавшая служба остановлена и выключена" sh -c '! systemctl is-active --quiet old-site && ! systemctl is-enabled --quiet old-site'
}
solve() {
  sed -i 's#root /var/www/html$#root /var/www/html;#' /etc/nginx/sites-enabled/homebox
  systemctl disable --now old-site
  nginx -t && systemctl enable --now nginx
}
