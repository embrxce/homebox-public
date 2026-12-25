#!/usr/bin/env python3
"""Telegram-бот для tvcast.

Кидаешь ссылку, и она играет на LG. Есть команды для ТВ и /status сервера.
Long polling, входящих портов не нужно. Токен и ID владельца лежат только
в локальном файле секретов (не в git):

    /home/claude/.config/tvcast/bot.json  (права 600)
    {"token": "123:ABC", "owner": null}

Первый, кто напишет /start, пока owner пустой, становится владельцем.
Всех остальных бот молча игнорирует.
"""
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request

SECRETS = os.environ.get("TVCAST_BOT_SECRETS", os.path.expanduser("~/.config/tvcast/bot.json"))
TVCAST = os.environ.get("TVCAST_URL", "http://127.0.0.1:8097")

HELP = """Кидай ссылку (YouTube или другой сайт), и она включится на LG.
Страница http://192.168.1.10:8097/tv должна быть открыта на ТВ.

/dlna <ссылка> — включить без страницы /tv (через DLNA)
/browser [адрес] — открыть браузер на ТВ (по умолчанию YouTube)
/type <текст> — набрать текст в браузере
/stop — остановить
/pause, /play — пауза и продолжение (для DLNA)
/vol+ /vol- — громкость (DLNA)
/status — что играет и как сервер"""


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def load():
    with open(SECRETS, encoding="utf-8") as f:
        return json.load(f)


def save(cfg):
    tmp = SECRETS + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        json.dump(cfg, f)
    os.replace(tmp, SECRETS)


class Bot:
    def __init__(self, token):
        self.base = f"https://api.telegram.org/bot{token}/"

    def api(self, method, http_timeout=40, **params):
        data = urllib.parse.urlencode(params).encode()
        try:
            with urllib.request.urlopen(self.base + method, data=data, timeout=http_timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            # В ошибке был бы URL с токеном: пишем в лог только код.
            raise RuntimeError(f"Telegram {method}: HTTP {e.code}") from None
        except OSError as e:
            raise RuntimeError(f"Telegram {method}: сеть ({type(e).__name__})") from None

    def send(self, chat, text):
        self.api("sendMessage", chat_id=chat, text=text[:4000], disable_web_page_preview="true")


def tv(path, **form):
    data = urllib.parse.urlencode(form).encode()
    try:
        with urllib.request.urlopen(TVCAST + path, data=data if form or path != "/api/state" else None,
                                    timeout=20) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return json.load(e)
        except ValueError:
            return {"msg": f"tvcast ответил {e.code}"}
    except OSError:
        return {"msg": "tvcast не отвечает"}


def server_status():
    s = tv("/api/state")
    lines = [f"ТВ: {s.get('status', '?')}" + (f" — {s['title']}" if s.get("title") else "")]
    if s.get("error"):
        lines.append("Ошибка: " + s["error"])
    try:
        load1 = open("/proc/loadavg").read().split()[0]
        mem = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
        up = float(open("/proc/uptime").read().split()[0])
        du = shutil.disk_usage("/")
        lines.append(f"homebox: нагрузка {load1}, свободно памяти {mem['MemAvailable'] // 1024} МБ, "
                     f"диск свободно {du.free // 2**30} ГБ, работает {int(up // 86400)} д {int(up % 86400 // 3600)} ч")
    except (OSError, KeyError, ValueError):
        pass
    for unit in ("tvcast", "docker"):
        st = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True).stdout.strip()
        lines.append(f"{unit}: {st or '?'}")
    return "\n".join(lines)


URL = re.compile(r"https?://\S+", re.I)


def handle(text):
    text = text.strip()
    cmd, _, arg = text.partition(" ")
    cmd = cmd.split("@")[0].lower()
    arg = arg.strip()
    if cmd in ("/start", "/help"):
        return HELP
    if cmd == "/status":
        return server_status()
    if cmd == "/stop":
        tv("/api/livestop")
        r = tv("/api/stop")
        return "Остановил" if r.get("msg") == "ОК" else "Остановил поток на /tv"
    if cmd in ("/pause", "/play"):
        return tv("/api/" + cmd[1:]).get("msg", "?")
    if cmd in ("/vol+", "/volup"):
        return tv("/api/volup").get("msg", "?")
    if cmd in ("/vol-", "/voldown"):
        return tv("/api/voldown").get("msg", "?")
    if cmd == "/browser":
        return tv("/api/browser", url=arg).get("msg", "?")
    if cmd == "/type":
        return tv("/api/type", text=arg).get("msg", "?") if arg else "Напиши текст после /type"
    if cmd == "/dlna":
        m = URL.search(arg)
        if not m:
            return "Нужна ссылка после /dlna"
        return tv("/api/cast", url=m.group(0), mode="dlna").get("msg", "?") + " (DLNA, качаю и включаю)"
    m = URL.search(text)
    if m:
        r = tv("/api/cast", url=m.group(0), mode="live")
        if r.get("msg") != "Принято":
            return r.get("msg", "?")
        return "Принято. Включится на странице /tv через несколько секунд."
    return "Не понял. Кинь ссылку или /help"


def main():
    cfg = load()
    bot = Bot(cfg["token"])
    owner = cfg.get("owner")
    log("бот запущен, владелец", "задан" if owner else "ещё не задан (ждёт /start)")
    offset = 0
    while True:
        try:
            upd = bot.api("getUpdates", http_timeout=70, offset=offset, timeout=50)
        except RuntimeError as e:
            log(e)
            time.sleep(10)
            continue
        for u in upd.get("result", []):
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            uid = (msg.get("from") or {}).get("id")
            chat = (msg.get("chat") or {}).get("id")
            text = msg.get("text") or ""
            if not uid or not text or (msg.get("chat") or {}).get("type") != "private":
                continue
            if owner is None and text.strip().startswith("/start"):
                owner = uid
                cfg["owner"] = uid
                save(cfg)
                log("владелец закреплён")
                bot.send(chat, "Готово, теперь бот слушается только тебя.\n\n" + HELP)
                continue
            if uid != owner:
                continue  # чужим не отвечаем совсем
            try:
                bot.send(chat, handle(text))
            except Exception as e:
                log("ошибка:", type(e).__name__, e)


if __name__ == "__main__":
    main()
