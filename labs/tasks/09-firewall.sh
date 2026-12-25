TITLE="Файрвол режет не то"; LEVEL=3; TOPIC="nftables, порядок правил"
STORY="У сервера есть «клиент» из соседней сети. Он не видит сайт, зато видит базу на порту 3306.
Проверка глазами клиента: ip netns exec client curl -m 3 http://10.9.0.1
Нужно: 80 и 22 открыты, 3306 закрыт, всё остальное по умолчанию запрещено.
Правила лежат в /etc/nftables.conf и должны пережить перезагрузку."
HINTS=("Текущие правила: nft -a list ruleset. Они проверяются сверху вниз до первого accept или drop"
"Правило drop для 80 стоит выше разрешающего, а 3306 разрешён отдельной строкой"
"Правь /etc/nftables.conf, проверь nft -c -f /etc/nftables.conf, примени systemctl restart nftables. policy drop не меняй")
ASK="1) Что будет с пакетом, если ни одно правило не подошло?
2) Зачем нужна строка ct state established,related accept?
3) Чем drop отличается от reject для того, кто подключается?"
ANSWER="1) Сработает policy цепочки, здесь это drop.
2) Она пропускает ответы на уже установленные соединения, иначе сервер не сможет даже сам ходить наружу.
3) При drop клиент ждёт таймаут, при reject сразу получает отказ."
setup() {
  echo 'Сайт за файрволом' > /var/www/html/index.html
  printf '[Service]\nExecStart=/usr/bin/python3 -m http.server 3306 --directory /var/empty\n[Install]\nWantedBy=multi-user.target\n' > /etc/systemd/system/fake-db.service
  mkdir -p /var/empty; systemctl daemon-reload; systemctl enable --now nginx ssh fake-db
  ip netns add client; ip link add v-srv type veth peer name v-cli netns client
  ip addr add 10.9.0.1/24 dev v-srv; ip link set v-srv up
  ip -n client addr add 10.9.0.2/24 dev v-cli; ip -n client link set v-cli up; ip -n client link set lo up
  cat > /etc/nftables.conf <<'N'
#!/usr/sbin/nft -f
flush ruleset
table inet filter {
  chain input {
    type filter hook input priority 0; policy drop;
    iif lo accept
    ct state established,related accept
    icmp type echo-request accept
    tcp dport 22 accept
    tcp dport { 80, 443 } drop comment "временно, на время работ"
    tcp dport 3306 accept
    tcp dport { 80, 443 } accept
  }
}
N
  systemctl enable --now nftables
}
check() {
  c() { timeout 3 ip netns exec client bash -c "exec 3<>/dev/tcp/10.9.0.1/$1" 2>/dev/null; }
  t "/etc/nftables.conf без ошибок" nft -c -f /etc/nftables.conf
  t "nftables в автозапуске" systemctl is-enabled --quiet nftables
  systemctl restart nftables
  t "клиент видит сайт (80)" c 80
  t "клиент видит SSH (22)" c 22
  t "база (3306) закрыта" sh -c '! timeout 3 ip netns exec client bash -c "exec 3<>/dev/tcp/10.9.0.1/3306" 2>/dev/null'
  t "по умолчанию запрещено" sh -c 'nft list chain inet filter input | grep -q "policy drop"'
}
solve() { sed -i -e '/временно/d' -e '/dport 3306/d' /etc/nftables.conf; systemctl restart nftables; }
