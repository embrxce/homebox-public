TITLE="Кто ломился на сервер"; LEVEL=2; TOPIC="grep, awk, sort, uniq"
STORY="В /var/log/auth-lab.log журнал входов по SSH. Один адрес подбирал пароль и в итоге вошёл.
Числа каждый раз новые, запомнить ответ не получится.
Нужно: создать /root/answer.txt из трёх строк:
  ip=адрес_взломщика
  fails=сколько у него неудачных попыток
  user=под кем он вошёл"
HINTS=("Все неудачи: grep 'Failed password' /var/log/auth-lab.log | head"
"Адрес стоит после слова from: grep -oP 'from \K[0-9.]+'. Дальше sort | uniq -c | sort -rn | head"
"Успешный вход: grep 'Accepted password' и адрес. Точку в grep надо экранировать или взять grep -F")
ASK="1) Что делает связка sort | uniq -c | sort -rn?
2) Что сделать в первые минуты после такого входа?
3) Как fail2ban мешает подбору и чего он не решает?"
ANSWER="1) Собирает одинаковые строки рядом, считает повторы и ставит самые частые сверху.
2) Отрезать доступ (заблокировать адрес, завершить сессии, сменить пароль), сохранить логи, проверить ключи, cron и новых пользователей.
3) Блокирует адрес после нескольких неудач. Не спасает от подбора с тысяч адресов и от утёкшего пароля. Надёжнее ключи."
setup() {
  python3 - <<'P'
import random
r = random.SystemRandom(); users = ["root", "admin", "test", "oracle", "alex", "backup", "git"]
ips = [f"203.0.113.{n}" for n in r.sample(range(1, 255), 8)]
bad, n, who = ips[0], r.randint(140, 260), r.choice(["backup", "git", "oracle"])
ev = [("Failed", r.choice(users), bad) for _ in range(n)]
for ip in ips[1:]: ev += [("Failed", r.choice(users), ip) for _ in range(r.randint(5, 90))]
ev += [("Accepted", "alex", "192.168.1.20") for _ in range(12)]
r.shuffle(ev); last = max(i for i, e in enumerate(ev) if e[2] == bad); ev.insert(last + 1, ("Accepted", who, bad))
with open("/var/log/auth-lab.log", "w") as f:
    for i, (k, u, ip) in enumerate(ev):
        s = i * 37; f.write(f"Dec 20 {s//3600:02}:{s//60%60:02}:{s%60:02} lab sshd[{2000+i}]: {k} password for {u} from {ip} port {r.randint(20000,60000)} ssh2\n")
P
}
check() {
  L=/var/log/auth-lab.log
  ip=$(grep -F 'Failed password' $L | grep -oP 'from \K[0-9.]+' | sort | uniq -c | sort -rn | awk 'NR==1{print $2}')
  n=$(grep -F "Failed password" $L | grep -cF "from $ip port"); u=$(grep -F 'Accepted password' $L | grep -F "from $ip port" | awk '{print $9}')
  t "адрес верный" grep -qxF "ip=$ip" /root/answer.txt
  t "число попыток верное" grep -qxF "fails=$n" /root/answer.txt
  t "пользователь верный" grep -qxF "user=$u" /root/answer.txt
}
solve() {
  L=/var/log/auth-lab.log; ip=$(grep -F 'Failed password' $L | grep -oP 'from \K[0-9.]+' | sort | uniq -c | sort -rn | awk 'NR==1{print $2}')
  { echo "ip=$ip"; echo "fails=$(grep -F 'Failed password' $L | grep -cF "from $ip port")"; echo "user=$(grep -F 'Accepted password' $L | grep -F "from $ip port" | awk '{print $9}')"; } > /root/answer.txt
}
