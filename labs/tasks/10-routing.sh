TITLE="Две сети не видят друг друга"; LEVEL=3; TOPIC="маршруты, шлюз, ip_forward"
STORY="Эта машина работает роутером между двумя сетями:
  office  10.10.10.2/24  <->  роутер 10.10.10.1 | 10.10.20.1  <->  servers 10.10.20.2/24
Команды внутри узла: ip netns exec office ping 10.10.20.2
Нужно: office и servers пингуют друг друга, пересылка включена и в /etc/sysctl.d."
HINTS=("Проверяй по шагам: пингуется ли свой шлюз, потом дальний интерфейс роутера, потом чужой узел. Маршруты: ip netns exec office ip route"
"У office неверный шлюз, у servers его нет совсем. Исправить: ip netns exec office ip route replace default via 10.10.10.1"
"Роутер не пересылает пакеты: sysctl net.ipv4.ip_forward. Впиши net.ipv4.ip_forward=1 в /etc/sysctl.d/99-router.conf и примени sysctl -p этот_файл")
ASK="1) Пинг до сервера уходит, а ответа нет. Где искать?
2) Когда узел отправляет пакет на шлюз, а когда напрямую?
3) Чем это похоже на inter-VLAN routing на L3-коммутаторе?"
ANSWER="1) В обратном маршруте: у получателя может не быть пути назад. Удобно смотреть tcpdump на обоих интерфейсах роутера.
2) Напрямую, если адрес в его подсети по маске, иначе на шлюз.
3) Это то же самое: каждая VLAN это подсеть, а интерфейс роутера в ней (SVI) служит шлюзом."
setup() {
  mount -o remount,rw /proc/sys; rm -f /etc/sysctl.d/99-router.conf
  for n in "office 10.10.10" "servers 10.10.20"; do set -- $n
    ip netns add $1; ip link add r-$1 type veth peer name eth0 netns $1
    ip addr add $2.1/24 dev r-$1; ip link set r-$1 up
    ip -n $1 addr add $2.2/24 dev eth0; ip -n $1 link set eth0 up; ip -n $1 link set lo up
  done
  ip -n office route add default via 10.10.10.254
  echo 0 > /proc/sys/net/ipv4/ip_forward
}
check() {
  t "office видит servers" ip netns exec office ping -c1 -W2 10.10.20.2
  t "servers видит office" ip netns exec servers ping -c1 -W2 10.10.10.2
  t "у обоих узлов верный шлюз" sh -c 'ip -n office route | grep -q "default via 10.10.10.1 " && ip -n servers route | grep -q "default via 10.10.20.1 "'
  t "ip_forward записан в /etc/sysctl.d" sh -c 'grep -Eqs "^ *net\.ipv4\.ip_forward *= *1" /etc/sysctl.d/*.conf'
}
solve() {
  ip -n office route replace default via 10.10.10.1; ip -n servers route replace default via 10.10.20.1
  echo net.ipv4.ip_forward=1 > /etc/sysctl.d/99-router.conf; sysctl -p /etc/sysctl.d/99-router.conf
}
