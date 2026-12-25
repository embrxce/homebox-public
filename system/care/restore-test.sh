#!/bin/bash
# Proves that last night's server backup can be restored. Reads the archive, writes only to a temporary directory.
# Checks: the archive is fresh, the Vaultwarden database opens and is intact, its keys and the AdGuard config are inside.
set -uo pipefail
archive=${1:-/srv/backup/server/latest.tar.gz}
max_age_h=${MAX_AGE_H:-26}
fail() { echo "FAIL: $*" >&2; exit 1; }

started=$SECONDS
[ -f "$archive" ] || fail "no archive $archive"
age_h=$(( ($(date +%s) - $(stat -c %Y "$archive")) / 3600 ))
[ "$age_h" -le "$max_age_h" ] || fail "archive is $age_h h old (limit $max_age_h)"

tmp=$(mktemp -d /var/tmp/restore-test.XXXXXX) || fail "mktemp"
trap 'rm -rf -- "${tmp:?}"' EXIT
tar -xzf "$archive" -C "$tmp" --no-same-owner || fail "archive does not unpack"

db=$(find "$tmp" -name vaultwarden-db.sqlite3 -type f | head -n1)
[ -n "$db" ] || fail "no Vaultwarden database in the archive"
[ "$(sqlite3 "$db" 'PRAGMA integrity_check;' 2>&1)" = ok ] || fail "Vaultwarden database is damaged"
users=$(sqlite3 "$db" 'SELECT count(*) FROM users;' 2>/dev/null) || fail "no users table"
[ "$users" -ge 1 ] || fail "Vaultwarden database has no users"

# lists go to files: `tar -t | grep -q` would close the pipe early and look like a failure under pipefail
tar -tzf "$(dirname "$db")/vaultwarden-files.tar.gz" > "$tmp/vw.list" 2>/dev/null || fail "vaultwarden-files.tar.gz is damaged"
grep -q 'rsa_key' "$tmp/vw.list" || fail "no Vaultwarden rsa_key in the archive"
tar -tzf "$(dirname "$db")/configs.tar.gz" > "$tmp/conf.list" 2>/dev/null || fail "configs.tar.gz is damaged"
grep -q 'AdGuardHome.yaml' "$tmp/conf.list" || fail "no AdGuard config in the archive"

echo "OK: backup is $age_h h old, Vaultwarden intact ($users user), unpacked and checked in $((SECONDS - started)) s"
