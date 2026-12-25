TITLE="Ключ не пускает"; LEVEL=2; TOPIC="sshd, ключи, права"
STORY="Автодеплой заходит как deploy по ключу /root/.ssh/id_lab и получает отказ.
Проверка: ssh -i /root/.ssh/id_lab deploy@localhost whoami
Нужно: вход по ключу работает, вход по паролю выключен, StrictModes не отключён."
HINTS=("Клиент: ssh -v ... Сервер: journalctl -u ssh. Действующие настройки: sshd -T | grep -i -E 'pubkey|password|strict'"
"В /etc/ssh/sshd_config.d/ лежит файл, который запрещает ключи. После правки: systemctl restart ssh"
"sshd не верит ключам, если .ssh доступен на запись всем. Нужны 700 на .ssh и 600 на authorized_keys, владелец deploy"
"Вход проходит, но сессия сразу закрывается? Посмотри оболочку: getent passwd deploy. Меняется через usermod -s /bin/bash deploy")
ASK="1) Какой ключ кладут на сервер, а какой никому не показывают?
2) Зачем отключают вход по паролю?
3) Как поправить sshd на удалённом сервере и не потерять доступ?"
ANSWER="1) На сервер кладут публичный (.pub), приватный остаётся у тебя.
2) Пароль можно подобрать, ключ практически нельзя.
3) Проверить sshd -t, держать открытой вторую сессию и закрыть её только после успешного нового входа."
setup() {
  useradd -m -s /usr/sbin/nologin deploy; mkdir -p /root/.ssh /home/deploy/.ssh; chmod 700 /root/.ssh
  ssh-keygen -q -t ed25519 -N '' -f /root/.ssh/id_lab
  cp /root/.ssh/id_lab.pub /home/deploy/.ssh/authorized_keys; chown -R deploy: /home/deploy/.ssh; chmod 777 /home/deploy/.ssh
  printf 'PubkeyAuthentication no\nPasswordAuthentication yes\n' > /etc/ssh/sshd_config.d/10-old-admin.conf
  systemctl enable --now ssh
}
check() {
  t "вход по ключу работает" sh -c '[ "$(ssh -i /root/.ssh/id_lab -o BatchMode=yes -o ConnectTimeout=5 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null deploy@localhost whoami 2>/dev/null)" = deploy ]'
  t "вход по паролю выключен" sh -c 'sshd -T | grep -q "^passwordauthentication no"'
  t "StrictModes включён" sh -c 'sshd -T | grep -q "^strictmodes yes"'
  t "посторонние не могут писать в .ssh" sh -c '[ -z "$(find /home/deploy/.ssh -perm /022)" ]'
}
solve() {
  printf 'PubkeyAuthentication yes\nPasswordAuthentication no\n' > /etc/ssh/sshd_config.d/10-old-admin.conf
  chmod 700 /home/deploy/.ssh; chmod 600 /home/deploy/.ssh/authorized_keys
  usermod -s /bin/bash deploy; systemctl restart ssh
}
