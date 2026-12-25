# Мониторинг homebox

Бюджет ~250 МБ RAM. Всё слушает только 127.0.0.1, кроме Grafana (:3000, ufw: LAN + Tailscale).

| Что | Как | Порт | RAM |
|---|---|---|---|
| node_exporter 1.13.1 | systemd `node_exporter.service`, бинарник /usr/local/bin | 127.0.0.1:9100 | ~10 МБ |
| VictoriaMetrics 1.158.0 single | systemd `victoriametrics.service`, данные /var/lib/victoriametrics, 90 дней | 127.0.0.1:8428 | ~60 МБ |
| Grafana OSS | docker `grafana`, `--network host --memory 160m`, данные /srv/grafana | 0.0.0.0:3000 | ~125 МБ |
| healthwatch | `/usr/local/bin/healthwatch.sh` + `healthwatch.timer` (5 мин) | — | — |

Grafana: http://192.168.1.10:3000 (или через Tailscale), логин `admin`, пароль задаёшь при установке. Анонимный вход и регистрация выключены.
Источник данных VictoriaMetrics (тип Prometheus, uid `vm`) и дашборд Node Exporter Full (id 1860) подключаются через provisioning (`grafana-provisioning/` → /etc/grafana-provisioning).

healthwatch шлёт notify (приоритет 4), не чаще раза в час на тип: DNS (кэш) > 200 мс 3 раза подряд, MemAvailable < 300 МБ, load1 > 6 15 минут, / > 90%.

## Установка
```sh
sudo bash install-binaries.sh            # node_exporter + VictoriaMetrics, проверка sha256
sudo useradd --system --no-create-home --shell /usr/sbin/nologin victoriametrics
sudo install -D -m 644 scrape.yml /etc/victoriametrics/scrape.yml
sudo cp node_exporter.service victoriametrics.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now node_exporter victoriametrics
sudo cp -r grafana-provisioning /etc/grafana-provisioning && sudo sh grafana-run.sh
docker exec -i grafana grafana cli admin reset-admin-password --password-from-stdin   # после первого старта (миграции ~5 мин)
sudo cp ../healthwatch.sh /usr/local/bin/ && sudo cp ../units/healthwatch.* /etc/systemd/system/ && sudo systemctl enable --now healthwatch.timer
```

## Откат
```sh
sudo systemctl disable --now healthwatch.timer node_exporter victoriametrics
sudo docker rm -f grafana
sudo ufw delete allow from 192.168.1.0/24 to any port 3000 proto tcp
# данные (удалять только если не нужны): /var/lib/victoriametrics /srv/grafana /etc/grafana-provisioning
```
