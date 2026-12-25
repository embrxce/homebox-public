#!/bin/bash
# Tests for system/notify against a local fake of Telegram and ntfy. Needs jq, curl, python3.
set -uo pipefail
notify=$(cd "$(dirname "$0")/.." && pwd)/notify
t=$(mktemp -d) || exit 1
cat > "$t/server.py" <<'P'
import http.server, sys
class H(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        with open(sys.argv[1], "a") as f:
            f.write(f"{self.path} P={self.headers.get('Priority')} {body}\n")
        self.send_response(500 if "broken" in self.path else 200); self.end_headers()
    def log_message(self, *a): pass
s = http.server.HTTPServer(("127.0.0.1", 0), H)
open(sys.argv[2], "w").write(str(s.server_port))
s.serve_forever()
P
python3 "$t/server.py" "$t/log" "$t/port" & pid=$!
trap 'kill "$pid"; rm -rf -- "${t:?}"' EXIT
for _ in {1..50}; do [ -s "$t/port" ] && break; sleep 0.1; done
api=http://127.0.0.1:$(cat "$t/port")
export TG_API=$api NTFY_API=$api BOT_JSON=$t/bot.json TOPIC_FILE=$t/topic
echo '{"token":"1:AAA","owner":42}' > "$BOT_JSON"; echo sometopic > "$TOPIC_FILE"
bad=0
check() { if [ "$2" = "$3" ]; then echo "ok   $1"; else echo "FAIL $1: expected '$3', got '$2'"; bad=1; fi; }
seen() { grep -c -- "$1" "$t/log" 2>/dev/null; }

bash "$notify" "Диск" "текст с \"кавычками\"
и второй строкой" 5; check "both work" $? 0
check "Telegram got it for the owner" "$(seen '/bot1:AAA/sendMessage.*"chat_id":"42"')" 1
check "priority 5 is marked" "$(seen '🚨 Диск')" 1
check "ntfy got it" "$(seen '/sometopic P=5')" 1
: > "$t/log"; bash "$notify" "t" "@/etc/hostname" 2; check "a leading @ is text, not a file" "$(seen '@/etc/hostname')" 2
check "low priority is silent" "$(seen '"disable_notification":true')" 1
NTFY_API=$api/broken bash "$notify" t m; check "ntfy down, Telegram works" $? 0
TG_API=$api/broken bash "$notify" t m 2>/dev/null; check "Telegram down, ntfy works" $? 0
check "Telegram failure is reported" "$(TG_API=$api/broken bash "$notify" t m 2>&1)" "notify: Telegram did not take the message"
TG_API=$api/broken NTFY_API=$api/broken bash "$notify" t m 2>/dev/null; check "both down is an error" $? 1
echo '{"token":"1:AAA","owner":null}' > "$BOT_JSON"; : > "$t/log"; bash "$notify" t m; check "no owner yet: ntfy only" "$(wc -l < "$t/log")" 1
exit $bad
