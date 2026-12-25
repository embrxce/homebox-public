#!/usr/bin/env bash
# Подставить свои адреса и настройки вместо примеров. Меняет только файлы в этой копии репозитория.
#   bash setup/configure.sh --server 192.168.0.5 --pc 192.168.0.7 --router 192.168.0.1 [--tv 192.168.0.9]
#                           [--wifi wlan0] [--lat 52.52 --lon 13.40] [--github ИМЯ]
# Запускать один раз на чистой копии: примеры после замены исчезают. Откат: git checkout .
# Сеть должна быть вида A.B.C.0/24, то есть первые три числа у всех адресов одинаковые.
set -euo pipefail
cd "$(dirname "$0")/.."
server='' pc='' router='' tv='' wifi='' lat='' lon='' github=''
usage() { sed -n '2,6p' "$0"; exit 2; }
while [ $# -gt 0 ]; do
  [ $# -ge 2 ] || usage
  case $1 in
    --server) server=$2 ;; --pc) pc=$2 ;; --router) router=$2 ;; --tv) tv=$2 ;;
    --wifi) wifi=$2 ;; --lat) lat=$2 ;; --lon) lon=$2 ;; --github) github=$2 ;;
    *) usage ;;
  esac
  shift 2
done
[ -n "$server" ] && [ -n "$pc" ] && [ -n "$router" ] || usage
tv=${tv:-${server%.*}.30}
for ip in "$server" "$pc" "$router" "$tv"; do
  [[ $ip =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || { echo "не адрес: $ip" >&2; exit 1; }
  [ "${ip%.*}" = "${server%.*}" ] || { echo "$ip не в одной сети с $server" >&2; exit 1; }
done
for v in "$lat" "$lon"; do [[ $v =~ ^(-?[0-9]+(\.[0-9]+)?)?$ ]] || { echo "не координата: $v" >&2; exit 1; }; done
{ [ -n "$lat" ] && [ -z "$lon" ]; } || { [ -z "$lat" ] && [ -n "$lon" ]; } && { echo "нужны обе координаты" >&2; exit 1; }
[[ $wifi =~ ^[A-Za-z0-9_.-]*$ && $github =~ ^[A-Za-z0-9-]*$ ]] || { echo "лишние знаки в --wifi или --github" >&2; exit 1; }
git grep -qF '192.168.1.10' -- system/healthwatch.sh || { echo "примеров уже нет: настройка была сделана раньше" >&2; exit 1; }

# Сначала метки, потом адреса: так свой адрес не заменится второй раз, если он совпал с чужим примером.
git grep -lIF -e '192.168.1.' -e YOUR_GITHUB -e wlp0s12f0 -- ':!setup/configure.sh' ':!README.md' ':!*/test_*.py' ':!labs' | while IFS= read -r f; do
  sed -i -E \
    -e 's/192\.168\.1\.10\b/@SERVER@/g; s/192\.168\.1\.20\b/@PC@/g; s/192\.168\.1\.30\b/@TV@/g; s/192\.168\.1\.1\b/@ROUTER@/g; s/192\.168\.1\./@NET@/g' \
    -e "s/@SERVER@/$server/g; s/@PC@/$pc/g; s/@TV@/$tv/g; s/@ROUTER@/$router/g; s/@NET@/${server%.*}./g" \
    ${github:+-e "s/YOUR_GITHUB/$github/g"} ${wifi:+-e "s/wlp0s12f0/$wifi/g"} "$f"
done
[ -z "$lat" ] || sed -i -E "s/^LAT, LON = [^#]*#.*/LAT, LON = $lat, $lon      # центр города: эти числа уходят на чужие серверы/" services/air/air.py
git --no-pager diff --stat
