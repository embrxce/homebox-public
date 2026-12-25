#!/bin/bash
# Поиск по файлам, архив клипов, утренний дайджест. Ставится от пользователя claude, без sudo, в ~/apps.
#   bash install-apps.sh apply     поставить или обновить
#   bash install-apps.sh remove    убрать программы и таймеры (клипы, фото и другие файлы остаются)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
apps=$HOME/apps units=$HOME/.config/systemd/user data=$HOME/.local/share/find
names=(app-failed@.service digest.service digest.timer clips.service clips.timer find-index.service find-index.timer find-web.service)
on=(digest.timer clips.timer find-index.timer find-web.service)
[ "$(id -u)" != 0 ] || { echo "без sudo, от пользователя claude" >&2; exit 1; }

# Скорость ограничена: весь дом сидит на том же роутере.
model() { # имя файла в репозитории модели, куда, сумма
  if [ -f "$2" ] && echo "$3  $2" | sha256sum -c --status; then return; fi
  curl -fL --limit-rate 1M --retry 3 -sS -o "$2.part" "https://huggingface.co/Xenova/multilingual-e5-small/resolve/761b726dd34fb83930e26aab4e9ac3899aa1fa78/$1"
  echo "$3  $2.part" | sha256sum -c --status || { echo "$1: сумма не совпала: $(sha256sum < "$2.part")" >&2; rm -f -- "$2.part"; exit 1; }
  mv "$2.part" "$2"
}

case "${1:-}" in
apply)
  mkdir -p "$apps" "$units" "$data/model"
  for a in digest clips find; do
    mkdir -p "$apps/$a"
    find "$here/$a" -maxdepth 1 -type f ! -name 'test_*' -exec cp -t "$apps/$a" {} +
  done
  [ -x "$apps/find/venv/bin/python" ] || python3 -m venv "$apps/find/venv"
  "$apps/find/venv/bin/pip" install -q --disable-pip-version-check --only-binary :all: -r "$apps/find/requirements.txt"
  model onnx/model_quantized.onnx "$data/model/model.onnx" "f80102d3f2a1229f387d3c81909990d8945513e347b0eab049f7de3c6f98c193"
  model tokenizer.json "$data/model/tokenizer.json" "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39"
  for u in "${names[@]}"; do cp "$here/../system/user-units/$u" "$units/$u"; done
  systemctl --user daemon-reload
  systemctl --user enable --now "${on[@]}"
  systemctl --user restart find-web.service
  systemctl --user --no-pager list-timers digest.timer clips.timer find-index.timer
  ;;
remove)
  systemctl --user disable --now "${on[@]}" || true
  for u in "${names[@]}"; do rm -f -- "${units:?}/$u"; done
  systemctl --user daemon-reload
  rm -rf -- "${apps:?}/digest" "${apps:?}/clips" "${apps:?}/find" "${data:?}"
  ;;
*) sed -n '2,4p' "$0"; exit 2 ;;
esac
