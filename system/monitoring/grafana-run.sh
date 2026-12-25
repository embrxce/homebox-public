#!/bin/sh
# Grafana OSS for homebox. Host network so ufw controls port 3000 (Docker-published ports bypass ufw).
# Admin password is set separately: docker exec -i grafana grafana cli admin reset-admin-password --password-from-stdin
set -e
install -d -o 472 -g 472 /srv/grafana
docker run -d --name grafana --restart unless-stopped --network host --memory 160m \
  -e GF_SERVER_HTTP_PORT=3000 -e GF_AUTH_ANONYMOUS_ENABLED=false -e GF_USERS_ALLOW_SIGN_UP=false \
  -e GF_ANALYTICS_REPORTING_ENABLED=false -e GF_ANALYTICS_CHECK_FOR_UPDATES=false -e GF_NEWS_NEWS_FEED_ENABLED=false \
  -v /srv/grafana:/var/lib/grafana \
  -v /etc/grafana-provisioning:/etc/grafana/provisioning:ro \
  grafana/grafana-oss:latest
