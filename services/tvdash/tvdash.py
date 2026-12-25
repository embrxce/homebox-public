#!/usr/bin/env python3
"""tvdash: данные и страница дашборда для телевизора. Только 127.0.0.1, без секретов.

Проверки идут в фоновом потоке раз в 10 секунд, страница получает готовый
снимок из памяти, поэтому частые запросы сервер не нагружают.
"""
import glob
import json
import os
import socket
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("TVDASH_PORT", "8098"))
WWW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "www")
PC = os.environ.get("TVDASH_PC", "192.168.1.20")
DNS = os.environ.get("TVDASH_DNS", "127.0.0.1")
BACKUP = os.environ.get("TVDASH_BACKUP", "/srv/backup/server/latest.tar.gz")
EVERY = 10


def http_ok(url):
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except (OSError, ValueError):
        return False


def tcp_ms(host, port):
    """Время установки TCP-соединения в мс или None."""
    t = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=3):
            return round((time.monotonic() - t) * 1000)
    except OSError:
        return None


def dns_ok(server):
    """Запрос A example.com: отвечает ли AdGuard на самом деле, а не просто открыт порт."""
    q = struct.pack(">HHHHHH", 0x7464, 0x0100, 1, 0, 0, 0) + b"\x07example\x03com\x00\x00\x01\x00\x01"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(3)
        try:
            s.sendto(q, (server, 53))
            r = s.recv(512)
        except OSError:
            return False
    return r[:2] == q[:2] and r[3] & 15 == 0


def ping_ok(host):
    try:
        return subprocess.run(["ping", "-c1", "-W2", host], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


CHECKS = [
    ("Блокировка рекламы", lambda: dns_ok(DNS)),
    ("Пароли", lambda: http_ok("http://127.0.0.1:8081/alive")),
    ("Фильмы", lambda: http_ok("http://127.0.0.1:8096/health")),
    ("Видео на ТВ", lambda: tcp_ms("127.0.0.1", 8097) is not None),
    ("Общие папки", lambda: tcp_ms("127.0.0.1", 445) is not None),
    ("Мониторинг", lambda: http_ok("http://127.0.0.1:3000/api/health")),
]


def cpu_times():
    with open("/proc/stat") as f:
        v = [int(x) for x in f.readline().split()[1:9]]
    return sum(v), v[3] + v[4]


def cpu_temp():
    for z in glob.glob("/sys/class/thermal/thermal_zone*"):
        try:
            if open(z + "/type").read().strip() == "x86_pkg_temp":
                return round(int(open(z + "/temp").read()) / 1000)
        except (OSError, ValueError):
            pass
    return None


def meminfo():
    with open("/proc/meminfo") as f:
        m = {k: int(v.split()[0]) for k, v in (line.split(":") for line in f)}
    return m["MemTotal"] * 1024, m["MemAvailable"] * 1024


def mtime(path):
    try:
        return int(os.stat(path).st_mtime)
    except OSError:
        return None


def version():
    return str(max(mtime(p) or 0 for p in glob.glob(WWW + "/*")))


def snapshot(prev_cpu):
    total, idle = cpu_times()
    dt = total - prev_cpu[0]
    mem_total, mem_free = meminfo()
    st = os.statvfs("/")
    with open("/proc/uptime") as f:
        up = int(float(f.read().split()[0]))
    return (total, idle), {
        "time": int(time.time()),
        "version": version(),
        "services": [{"name": n, "ok": c()} for n, c in CHECKS],
        "pc": ping_ok(PC),
        "internet_ms": tcp_ms("1.1.1.1", 443),
        "cpu": round(100 * (1 - (idle - prev_cpu[1]) / dt)) if dt > 0 else None,
        "temp": cpu_temp(),
        "mem_total": mem_total, "mem_free": mem_free,
        "disk_total": st.f_blocks * st.f_frsize, "disk_free": st.f_bavail * st.f_frsize,
        "uptime": up,
        "backup": mtime(BACKUP),
    }


state = {}
page_seen = time.monotonic()  # когда страница на телевизоре последний раз просила данные


def loop():
    global state
    prev = cpu_times()
    time.sleep(1)
    while True:
        try:
            prev, state = snapshot(prev)
        except Exception as e:  # один сбой не должен остановить обновление
            print("snapshot:", repr(e), flush=True)
        time.sleep(EVERY)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=WWW, **kw)

    def do_GET(self):
        global page_seen
        if self.path == "/api/alive":  # для tvdash-watch
            self.send_response(200 if time.monotonic() - page_seen < 60 else 503)
            self.send_header("Content-Length", "0")
            return self.end_headers()
        path, _, query = self.path.partition("?")
        if path != "/api/status":
            return super().do_GET()
        if query == "tv":
            page_seen = time.monotonic()
        body = json.dumps(state, ensure_ascii=False).encode()
        self.send_response(200 if state else 503)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    threading.Thread(target=loop, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
