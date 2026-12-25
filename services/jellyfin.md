# Jellyfin (свой медиасервер)

- Docker-контейнер `jellyfin` (jellyfin/jellyfin:latest), конфиг /srv/jellyfin, медиа /srv/files → /media (только чтение), /dev/dri для аппаратного декодирования. Apt-репо repo.jellyfin.org качает ~20 КБ/с отсюда — не использовать.
- Папки: /srv/files/Фильмы, /srv/files/Сериалы (видны на ПК как Z:\Фильмы, Z:\Сериалы).
- Первый запуск: пройти мастер в браузере, добавить библиотеки Фильмы/Сериалы/YouTube, включить VAAPI (контейнер с --group-add 993 = группа render, номер у тебя может отличаться: `getent group render`).
- Доступ: http://192.168.1.10:8096 дома, http://<tailscale-ip>:8096 через Tailscale.
- Старый телевизор без приложения Jellyfin (проверено на LG 42LM660S, 2012, NetCast) смотрит через DLNA: плагин DLNA 14.0.0.0, включить DLNA-сервер и Play To. На ТВ: SmartShare → медиасервер Jellyfin.
- Сеть Jellyfin: LocalNetworkSubnets = 192.168.1.0/24, 100.64.0.0/10 (без этого DLNA из LAN отдавал 401).
- Контейнер в --network host: SSDP-мультикаст из docker bridge не ходит. Порты закрывает ufw (system/ufw-rules.sh).
- Celeron N4120: прямое воспроизведение ок, тяжёлое перекодирование 4K — нет.

## Команда запуска (host-сеть для DLNA)
```bash
sudo docker run -d --name jellyfin --restart unless-stopped \
  --network host \
  --user 1000:1000 --group-add 993 \
  -v /srv/jellyfin/config:/config \
  -v /srv/jellyfin/cache:/cache \
  -v /srv/files:/media:ro \
  --device /dev/dri:/dev/dri \
  jellyfin/jellyfin:latest
```
