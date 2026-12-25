TITLE="403 Forbidden"; LEVEL=1; TOPIC="права, владельцы, www-data"
STORY="Сайт лежит в /srv/site, но nginx отвечает 403.
Нужно: страница открывается, прав 777 нигде нет, а .env с паролями
остаётся закрытым для всех, кроме владельца, и через сайт не отдаётся."
HINTS=("Причина записана в /var/log/nginx/error.log"
"nginx работает от www-data. Проверь весь путь: namei -l /srv/site/index.html"
"Каталогу нужен x, чтобы в него войти, файлу r, чтобы его прочитать: chmod 755 на каталог, 644 на index.html. Файл .env не трогай")
ASK="1) Что значит x на каталоге?
2) Почему chmod -R 777 плохая идея?
3) Чем 640 root:www-data лучше, чем 644?"
ANSWER="1) Право войти в каталог и обращаться к файлам внутри. r даёт только список имён.
2) Любой пользователь или взломанная служба сможет подменить файлы сайта.
3) Файл читает только группа веб-сервера, а не все пользователи системы."
setup() {
  mkdir -p /srv/site; echo 'Привет из /srv/site' > /srv/site/index.html; echo 'DB_PASSWORD=lab' > /srv/site/.env
  chmod 600 /srv/site/index.html /srv/site/.env; chmod 700 /srv/site
  printf 'server {\n  listen 80 default_server;\n  root /srv/site;\n  index index.html;\n}\n' > /etc/nginx/sites-enabled/default
  systemctl enable --now nginx
}
check() {
  t "страница открывается" sh -c 'curl -sf --max-time 5 http://localhost | grep -q "Привет"'
  t "нет файлов и каталогов с записью для всех" sh -c '[ -z "$(find /srv/site -perm -o+w)" ]'
  t ".env на месте, права 600" sh -c '[ "$(stat -c %a /srv/site/.env)" = 600 ]'
  t ".env не отдаётся через сайт" sh -c '! curl -sf --max-time 5 http://localhost/.env'
  t "nginx по-прежнему работает от www-data" sh -c 'ps -o user= -C nginx | grep -q www-data'
}
solve() { chmod 755 /srv/site; chmod 644 /srv/site/index.html; }
