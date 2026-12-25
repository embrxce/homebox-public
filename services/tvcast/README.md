# tvcast: YouTube и видео с сайтов на старом LG

LG 42LM660S-ZA (2012, NetCast 3.0) не умеет современный YouTube и сайты, и прошивку не заменить. Зато он работает как DLNA-рендерер (`[TV]42LM660S-ZA`, 192.168.1.30). tvcast использует это:

1. Открываешь на телефоне или ПК `http://192.168.1.10:8097` и вставляешь ссылку (YouTube или любой сайт, который понимает yt-dlp).
2. homebox скачивает видео в H.264 + AAC до 1080p 30 к/с. Это только склейка без перекодирования, Celeron справляется.
3. homebox отдаёт файл по HTTP (с Range и DLNA-заголовками) и через UPnP AVTransport включает его на ТВ.
4. На странице есть пауза, стоп, громкость и список недавних видео. В кэше лежат последние 15.

## Интерфейс прямо на ТВ
Браузер NetCast 3.0 (WebKit 534) умеет HTML5-видео. Открой в браузере ТВ `http://192.168.1.10:8097/tv` и добавь в закладки. Там поиск YouTube, недавние видео, обложки идут через homebox. Управление пультом LG: стрелки, OK (пауза), ←/→ (−10 с / +30 с), Back. Видео идёт потоком: yt-dlp тянет видео и звук в pipe, ffmpeg без перекодирования режет их в HLS (сегменты по 4 с), и ТВ стартует через несколько секунд. В поле поиска можно вставить ссылку. Ссылка, отправленная с телефона (`/`), сама включается на открытой странице `/tv`. Страница написана на ES5 без flex и fetch, чтобы её понимал браузер 2012 года.

ТВ ищется через SSDP по имени `42LM660S`. API для будущего Telegram-бота: `POST /api/cast` с `url=...`, а также `/api/play|pause|stop|volup|voldown`.

## Установка на homebox
```sh
sudo apt install -y ffmpeg pipx
pipx install "yt-dlp[default]"          # свежий yt-dlp; apt-версия для YouTube устаревает
sudo ln -sf ~/.local/bin/yt-dlp /usr/local/bin/yt-dlp
curl -fsSL https://deno.land/install.sh | sh   # YouTube требует JS-движок для yt-dlp
sudo install -d -o claude /srv/tvcast
sudo cp services/tvcast/tvcast.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now tvcast
sudo ufw allow from 192.168.1.0/24 to any port 8097 proto tcp
```
Обновлять yt-dlp раз в неделю (`pipx upgrade yt-dlp`), иначе YouTube ломается.

## Проверка
- `journalctl -u tvcast -f` показывает найденный ТВ и ошибки.
- Если ТВ не находится, включи его и проверь, что SSDP (1900/udp) не режется. Можно указать `TVCAST_TV_LOCATION` вручную.
- Если ТВ пишет «формат не поддерживается», уменьши `TVCAST_MAX_HEIGHT=720`.

## Удалённый браузер (кнопка «Браузер» на /tv)
На homebox в виртуальном экране Xvfb работает настоящий Chromium. ffmpeg снимает экран и звук и кодирует их в H.264 на встроенной графике (VAAPI, 720p, 25 к/с, CQP `TVCAST_BROWSER_QP=26`, HLS по 1 с). ТВ показывает это как видео, а кнопки пульта уходят в Chromium через xdotool. По умолчанию открывается youtube.com/tv (интерфейс YouTube для пульта, браузер представляется Smart TV). Если в поле поиска набран адрес, откроется он.

На пульте: стрелки и OK, Back — назад, жёлтая — набрать текст, синяя — стереть, красная или Стоп — выйти. С телефона текст можно отправить через `POST /api/type text=...`.

Задержка картинки 2–5 с, потому что ТВ буферизует HLS. Видео смотреть нормально, клики по меню чуть запаздывают. После 20 минут без нажатий браузер сам выключается. Без VAAPI не стартует: программное кодирование Celeron не потянет (`TVCAST_ALLOW_SW=1` только для тестов).

Пакеты: `sudo apt install -y xvfb xdotool pulseaudio pulseaudio-utils` и Chromium. В Ubuntu 24.04 `apt install chromium` ставит snap, а snap не любит чужой `--user-data-dir`. Надёжнее поставить Google Chrome .deb и указать `Environment=TVCAST_CHROME=/usr/bin/google-chrome`. Пользователь `claude` должен быть в группах render и video.

## Telegram-бот
`tgbot.py` + `tvcast-bot.service`. Long polling, входящих портов нет. Ссылка в чат включается на открытой странице `/tv`, `/dlna <ссылка>` включает без неё. Команды: `/stop`, `/pause`, `/play`, `/vol+`, `/vol-`, `/browser [адрес]`, `/type <текст>`, `/status`.

Секреты только на сервере, не в git:
```sh
install -d -m 700 ~/.config/tvcast
umask 077; printf '{"token": "%s", "owner": null}\n' "$TOKEN" > ~/.config/tvcast/bot.json
sudo cp services/tvcast/tvcast-bot.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl enable --now tvcast-bot
```
Первый, кто напишет боту `/start`, становится владельцем (его ID записывается в `bot.json`), остальным бот не отвечает. Сменить владельца: поставить `"owner": null` и перезапустить.
