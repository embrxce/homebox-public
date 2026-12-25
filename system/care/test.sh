#!/bin/bash
# Tests for system/care on fake data. Needs sqlite3, jq. Touches only a temporary directory.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
t=$(mktemp -d) || exit 1
trap 'rm -rf -- "${t:?}"' EXIT
bad=0
ok() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: expected '$3', got '$2'"; bad=1; fi; }
has() { if grep -qF -- "$3" <<<"$2"; then echo "ok   $1"; else echo "FAIL $1: no '$3' in '$2'"; bad=1; fi; }
printf '#!/bin/bash\nprintf "%%s|%%s|%%s\\n" "$@" >> "%s"\n' "$t/sent" > "$t/notify"; chmod +x "$t/notify"
export NOTIFY=$t/notify
sent() { cat "$t/sent" 2>/dev/null; : > "$t/sent"; }

# restore-test
n=0
mkbackup() { # users, with rsa key?
  n=$((n + 1)); w=$t/case$n; day=$w/b/2026-01-01; mkdir -p "$day" "$w/vw" "$w/etc"
  sqlite3 "$day/vaultwarden-db.sqlite3" 'CREATE TABLE users(id); CREATE TABLE ciphers(id);'
  for ((i = 0; i < $1; i++)); do sqlite3 "$day/vaultwarden-db.sqlite3" "INSERT INTO users VALUES($i)"; done
  [ "$2" = yes ] && echo k > "$w/vw/rsa_key.pem"
  echo x > "$w/vw/other"; echo c > "$w/etc/AdGuardHome.yaml"
  tar -C "$w/vw" -czf "$day/vaultwarden-files.tar.gz" .
  tar -C "$w/etc" -czf "$day/configs.tar.gz" .
  pack
}
pack() { tar -C "$w/b" -czf "$w/latest.tar.gz" 2026-01-01; }
rt() { out=$(bash "$here/restore-test.sh" "$w/latest.tar.gz" 2>&1); rc=$?; }
mkbackup 1 yes; rt; ok "good backup passes" $rc 0
touch -d '3 days ago' "$w/latest.tar.gz"; rt; ok "old backup fails" $rc 1; has "old backup says why" "$out" "h old"
mkbackup 0 yes; rt; ok "empty database fails" $rc 1; has "empty database says why" "$out" "no users"
mkbackup 1 no; rt; ok "missing key fails" $rc 1; has "missing key says why" "$out" "rsa_key"
mkbackup 1 yes; truncate -s 300 "$w/latest.tar.gz"; rt; ok "cut archive fails" $rc 1
mkbackup 1 yes; printf garbage | dd of="$day/vaultwarden-db.sqlite3" bs=1 conv=notrunc 2>/dev/null
pack; rt; ok "damaged database fails" $rc 1; has "damaged database says why" "$out" "damaged"
ok "no temporary files left" "$(find /var/tmp -maxdepth 1 -name 'restore-test.*' | wc -l)" 0

# claude-auth-check
fake() { printf '#!/bin/bash\necho %q\nexit %s\n' "$1" "$2" > "$t/claude"; chmod +x "$t/claude"; }
ac() { CLAUDE=$t/claude bash "$here/claude-auth-check.sh" >/dev/null; }
iso() { date -u -d "$1" +%FT%T.120Z; }
fake "{\"loggedIn\":true,\"loginExpiresAt\":\"$(iso '+20 days')\"}" 0; ac; ok "long login is silent" "$(sent)" ""
fake "{\"loggedIn\":true,\"loginExpiresAt\":\"$(iso '+3 days +1 hour')\"}" 0; ac; has "short login warns" "$(sent)" "через 3 дн"
fake '{"loggedIn":false}' 1; ac; has "lost login warns" "$(sent)" "Вход пропал"
fake '{"loggedIn":true}' 0; ac; ok "no date is silent" "$(sent)" ""

# notify-failure
export STATE_DIR=$t/state
bash "$here/notify-failure.sh" server-backup.service; has "failure is pushed" "$(sent)" "сбой server-backup.service"
bash "$here/notify-failure.sh" server-backup.service; ok "second push within an hour is held" "$(sent)" ""

# smart-notify
SMARTD_FAILTYPE=Health SMARTD_DEVICE=/dev/sda SMARTD_MESSAGE='FAILED' bash "$here/smart-notify.sh"
has "disk alert has the highest priority" "$(sent)" "Health /dev/sda: FAILED|5"

# hc-ping: silent without a config, ignores anything that is not an https URL
HC_CONF=$t/none bash "$here/hc-ping.sh" heartbeat; ok "no heartbeat config is fine" $? 0
echo 'heartbeat file:///etc/passwd' > "$t/hc"; HC_CONF=$t/hc bash "$here/hc-ping.sh" heartbeat; ok "odd URL is ignored" $? 0

# install.sh: apply, then remove, leaves everything as it was
export ROOT=$t/root
mkdir -p "$ROOT/etc/systemd/system/healthwatch.service.d" "$t/bin"
echo original > "$ROOT/etc/smartd.conf"; echo keep > "$ROOT/etc/systemd/system/healthwatch.service.d/mine.conf"
printf '#!/bin/sh\n' > "$t/bin/smartd"; chmod +x "$t/bin/smartd"; PATH=$PATH:$t/bin   # CI has no smartmontools
tree() { (cd "$ROOT" && find . -type f -exec sha256sum {} + | sort); }
before=$(tree)
bash "$here/install.sh" apply >/dev/null; ok "apply works" $? 0
has "apply sets smartd" "$(cat "$ROOT/etc/smartd.conf")" smart-notify.sh
bash "$here/install.sh" apply >/dev/null; ok "second apply works" $? 0
ok "check after apply shows no differences" "$(bash "$here/install.sh" check | grep -vc '^same')" 0
bash "$here/install.sh" remove >/dev/null; ok "remove restores everything" "$(tree)" "$before"
exit $bad
