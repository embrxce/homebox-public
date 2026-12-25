TITLE="Имя не находится"; LEVEL=2; TOPIC="hosts, nsswitch, getent"
STORY="Скрипты ходят на http://shop.lab. Это имя прописано в /etc/hosts, но не работает.
Нужно: curl http://shop.lab открывает магазин на этой же машине.
Важно: /etc/hosts подключён снаружи, поэтому sed -i на нём даст ошибку. Правь через nano."
HINTS=("getent hosts shop.lab спрашивает имя так же, как это делают программы. dig смотрит только в DNS"
"Кто решает, читать ли /etc/hosts? Строка hosts: в /etc/nsswitch.conf. Там должно быть files dns"
"Теперь имя находится, но адрес чужой. Магазин работает на 127.0.0.1")
ASK="1) Почему dig и ping могут показать разное?
2) В каком порядке Linux ищет имя?
3) Как проверить, что виноват именно DNS-сервер?"
ANSWER="1) dig спрашивает DNS-сервер напрямую, ping идёт через nsswitch и /etc/hosts.
2) Как написано в строке hosts: файла /etc/nsswitch.conf, обычно files, потом dns.
3) Спросить другой сервер: dig @1.1.1.1 имя, и сравнить ответы."
setup() {
  echo 'Магазин открыт' > /var/www/html/index.html; systemctl enable --now nginx
  echo '10.0.0.99 shop.lab' >> /etc/hosts
  sed -i 's/^hosts:.*/hosts: dns/' /etc/nsswitch.conf
}
check() {
  t "shop.lab указывает на эту машину" sh -c 'getent ahostsv4 shop.lab | grep -q "^127\."'
  t "магазин открывается по имени" sh -c 'curl -sf --max-time 5 http://shop.lab | grep -q "Магазин открыт"'
  t "DNS не отключён" grep -Eq '^hosts:.*files.*dns' /etc/nsswitch.conf
}
solve() {
  sed -i 's/^hosts:.*/hosts: files dns/' /etc/nsswitch.conf
  sed 's/^10.0.0.99 shop.lab/127.0.0.1 shop.lab/' /etc/hosts > /tmp/h; cat /tmp/h > /etc/hosts
}
