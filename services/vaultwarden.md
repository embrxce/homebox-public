# Vaultwarden (менеджер паролей)

- Docker-контейнер `vaultwarden` (vaultwarden/server:latest), данные `/srv/vaultwarden` (входит в бэкап сервера).
- Порт 8081 только на 127.0.0.1 (в локальной сети закрыт, доступ только через Tailscale), наружу через `tailscale serve --https=443` →
  **https://homebox.<tailnet>.ts.net** (работает только внутри Tailscale).
- HTTPS-сертификаты включены в админке Tailscale (DNS → HTTPS Certificates).
- Админ-панель: /admin, токен хранить только на сервере.
- Приложения Bitwarden (телефон, Chrome): «Self-hosted» → адрес сервера выше.
- После создания своего аккаунта закрой регистрацию (SIGNUPS_ALLOWED=false, INVITATIONS_ALLOWED=false). Для первого входа временно поставь SIGNUPS_ALLOWED=true.

## Команда запуска
```bash
sudo docker run -d --name vaultwarden --restart unless-stopped \
  -e SIGNUPS_ALLOWED=false -e INVITATIONS_ALLOWED=false \
  -e DOMAIN=https://homebox.<tailnet>.ts.net \
  -e ADMIN_TOKEN='<argon2-хэш, хранится только на сервере>' \
  -v /srv/vaultwarden:/data \
  -p 127.0.0.1:8081:80 \
  vaultwarden/server:latest

sudo tailscale serve --bg --https=443 http://127.0.0.1:8081
```

Проверка: `curl -s -o /dev/null -w "%{http_code}" https://homebox.<tailnet>.ts.net/alive` → `200`.
