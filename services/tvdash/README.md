# tvdash: дашборд на телевизоре по HDMI

homebox показывает на телевизоре одну страницу на весь экран: часы, состояние сервисов, интернет, нагрузку, место и возраст бэкапа. Рабочего стола нет: `cage` (Wayland-композитор для одного окна) запускает Chrome в режиме киоска.

| Часть | Что делает |
|---|---|
| `tvdash.service` | `tvdash.py`, страница и `/api/status` на 127.0.0.1:8098, проверки раз в 10 с, без секретов |
| `tvdash-kiosk.service` | cage + Chrome на tty7 от пользователя `tvkiosk`, лимит 700 МБ |
| `tvdash-hotplug.service` + `90-tvdash.rules` | кабель подключён: дашборд включается, отключён: выключается и освобождает память |
| `tvdash-watch.timer` | раз в минуту: если страница зависла и не просит данные, перезапускает дашборд |

## Установка и обновление
```sh
sudo bash install.sh          # ставит cage, остальное копирует в /opt/tvdash
sudo bash install.sh remove   # полностью убрать
```
Страница в Chrome сама перезагружается, когда меняется файл в `www/`.

## Проверка
```sh
grep . /sys/class/drm/card*-*/status      # виден ли телевизор
curl -s 127.0.0.1:8098/api/status
journalctl -u tvdash-kiosk -u tvdash-hotplug -b
```
Без кабеля: `echo on | sudo tee /sys/class/drm/card1-HDMI-A-1/status`, вернуть: `echo detect`.

Если телевизор обрезает края, включи на нём формат «Исходный» (Just Scan). Поля 5% на странице уже есть.

Шрифт Overpass, лицензия OFL (`www/fonts/OFL.txt`).
