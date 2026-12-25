# Самоконтроль homebox

Пять проверок, которые молчат, пока всё хорошо. Постоянной памяти не занимают: это таймеры (smartd на сервере уже работает).

| Что | Когда | Когда придёт пуш |
|---|---|---|
| Здоровье диска (`smartd.conf`, `smart-notify.sh`) | постоянно; короткий тест в 02:00, длинный 1-го числа в 12:00 | диск портится или 58 °C |
| Восстановимость бэкапа (`restore-test.sh`) | 06:30 | бэкап старше 26 часов, не распаковывается, база Vaultwarden повреждена |
| Сбой юнита (`notify-failure@`) | сразу | упал бэкап, сводка, healthwatch, netwatch или pcwatch; не чаще раза в час |
| Вход Claude (`claude-auth-check.sh`) | 10:00 | осталось меньше 7 дней или вход пропал |
| Внешний сторож (`hc-ping.sh`) | каждые 5 минут | письмо от healthchecks.io, если сервер замолчал; без настройки не делает ничего |

`server-backup.sh` завершается с кодом 0, даже если копия базы не удалась, поэтому за содержимым бэкапа следит `restore-test`, а не `OnFailure`.

## Установка
```sh
bash install.sh check         # что изменится, без sudo
sudo bash install.sh apply
sudo systemctl start restore-test && journalctl -u restore-test -n 3 -o cat   # должно быть OK
sudo bash install.sh remove   # откат, вернёт прежний smartd.conf
```
Из работающих служб перезапускается только `smartmontools`.

## Куда приходят алерты
`system/notify` шлёт в Telegram через отдельного бота для алертов (`/home/claude/.config/homebox-notify/bot.json`, права 600: `{"token": "...", "owner": <id>}`; боту надо один раз нажать Start) и в ntfy. Достаточно, чтобы дошло хотя бы одно. Приоритет 1–2 приходит без звука, 4 и 5 помечены значком.
Установка: `sudo install -m 755 system/notify /usr/local/bin/notify`, прежний файл сохранить рядом. Проверка: `bash system/care/notify-test.sh`.

## Внешний сторож
На healthchecks.io создать две проверки: `heartbeat` (период 5 минут, запас 15) и `backup` (период 1 день, запас 3 часа). Адреса пингов секретные, вписать на сервере:
```sh
sudo install -m 600 /dev/null /etc/homebox-healthchecks && sudoedit /etc/homebox-healthchecks
# heartbeat https://hc-ping.com/...
# backup https://hc-ping.com/...
```
