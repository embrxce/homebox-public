#!/usr/bin/env python3
"""Живое состояние homebox для сайта.

  livestatus.py            собрать и отправить
  livestatus.py --dry-run  собрать и показать, ничего не отправляя

Сервер сам отправляет один файл status.json в отдельный публичный репозиторий, сайт читает его оттуда.
Внутрь никто не ходит: ни порта, ни Funnel, ни адреса сервера на сайте нет. Ключ открывает только этот репозиторий.
"""
import collections, datetime as dt, json, os, re, shutil, socket, statistics, struct, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

HOME = Path.home()
STATE = Path(os.environ.get("LIVE_STATE", HOME / ".local/share/livestatus/state.json"))
KEY = Path(os.environ.get("LIVE_KEY", HOME / ".config/livestatus/key"))
KNOWN = Path(__file__).with_name("known_hosts")
REMOTE = os.environ.get("LIVE_REMOTE", "git@github.com:YOUR_GITHUB/homelab-status.git")
PING_LOG = Path(os.environ.get("PING_LOG", "/var/log/pinglog.log"))
BACKUP = Path(os.environ.get("BACKUP", "/srv/backup/server/latest.tar.gz"))
LAN = os.environ.get("LAN_IP", "192.168.1.10")
ROUTER, WORLD = "192.168.1.1", ("8.8.8.8", "1.1.1.1")
INTERVAL, STEP, HOURS = 600, 5, 24          # секунды между отправками; минуты в точке графика; часы на графике
SLOW_DNS = 200                              # мс, тот же порог, что в healthwatch
WARN_AFTER = 36                             # столько неудач подряд (6 часов) считаем сбоем, а не обрывом Wi-Fi
SECRET = re.compile(r"\d{1,3}(\.\d{1,3}){3}|\.ts\.net|([0-9a-f]{2}:){5}[0-9a-f]{2}|@|/home/|/srv/", re.I)


# ---------- службы ----------
def run(*cmd, **kw):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60, **kw)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 1, "", type(e).__name__)


def http_ok(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return "ok" if r.status == 200 else "down"
    except (OSError, ValueError):
        return "down"


def port_ok(host, port):
    try:
        socket.create_connection((host, port), 3).close()
        return "ok"
    except OSError:
        return "down"


def dns(host, port=53):
    """Настоящий запрос google.com к своему DNS. Первый греет кэш, считается второй."""
    ask = struct.pack(">6H", 7, 0x100, 1, 0, 0, 0) + b"\6google\3com\0" + struct.pack(">2H", 1, 1)
    ms = None
    for _ in range(2):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(3)
            start = time.monotonic()
            try:
                s.sendto(ask, (host, port))
                got = s.recv(512)
            except OSError:
                return "down"
            ms = (time.monotonic() - start) * 1000
            if len(got) < 12 or got[:2] != ask[:2] or got[3] & 15 or got[6:8] == b"\0\0":
                return "down"
    return "degraded" if ms > SLOW_DNS else "ok"


def active(*units, user=False):
    r = run("systemctl", *(["--user"] if user else []), "is-active", *units)
    return "ok" if r.stdout.split() == ["active"] * len(units) else "down"


def services():
    return {"dns": dns(LAN), "passwords": http_ok("http://127.0.0.1:8081/alive"), "media": http_ok("http://127.0.0.1:8096/health"),
            "files": port_ok(LAN, 445), "watch": active("netwatch.timer", "pcwatch.timer", "healthwatch.timer"),
            "pult": active("pult.service", user=True)}


# ---------- сеть ----------
def tail(path, size):
    with open(path, "rb") as f:
        f.seek(0, 2)
        cut = max(0, f.tell() - size)
        f.seek(cut)
        lines = f.read().decode("utf-8", "replace").splitlines()
    return lines[1:] if cut else lines


def network(lines, now):
    """Сутки точками по STEP минут: пинг наружу (медиана) и сколько минут с потерями дома и у провайдера.
    Дом: потери до роутера, сервер стоит на Wi-Fi. Провайдер: до роутера чисто, а снаружи теряют оба адреса."""
    end = int(now // (STEP * 60)) * STEP * 60
    start, n = end - HOURS * 3600, HOURS * 60 // STEP
    by = collections.defaultdict(dict)
    for x in lines:
        m = re.fullmatch(r"(\d{4}-\d\d-\d\d \d\d:\d\d):\d\d (\S+) loss=([\d.]+)% avg=(\S+)ms", x)
        if m:
            by[m[1]][m[2]] = (float(m[3]), None if m[4] == "NA" else float(m[4]))
    ping, home, isp, seen = [[] for _ in range(n)], [0] * n, [0] * n, 0
    for minute, hosts in by.items():
        i = int((dt.datetime.strptime(minute, "%Y-%m-%d %H:%M").timestamp() - start) // (STEP * 60))
        if not 0 <= i < n or ROUTER not in hosts or not all(h in hosts for h in WORLD):
            continue
        seen += 1
        if hosts[ROUTER][0] > 0:
            home[i] += 1
        elif min(hosts[h][0] for h in WORLD) > 0:
            isp[i] += 1
        if hosts[WORLD[0]][1] is not None:
            ping[i].append(hosts[WORLD[0]][1])
    if not seen:
        return None
    return {"start": iso(start), "step_min": STEP, "minutes": seen, "home": home, "isp": isp,
            "ping_ms": [round(statistics.median(p)) if p else None for p in ping]}


# ---------- остальное ----------
def iso(t):
    return dt.datetime.fromtimestamp(int(t), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def restore_test(state):
    """Последняя проверка восстановления. После перезагрузки systemd о ней забывает, поэтому помним сами."""
    r = run("systemctl", "show", "restore-test.service", "-p", "Result", "-p", "ExecMainExitTimestamp", "--timestamp=unix")
    got = dict(x.split("=", 1) for x in r.stdout.splitlines() if "=" in x)
    if m := re.fullmatch(r"@(\d+)", got.get("ExecMainExitTimestamp", "")):
        state["restore"] = {"at": iso(int(m[1])), "ok": got.get("Result") == "success"}
    return state.get("restore")


def collect(state, now=None):
    now = now or time.time()
    mem = {x.split(":")[0]: int(x.split()[1]) for x in Path("/proc/meminfo").read_text().splitlines()}
    disk = shutil.disk_usage("/")
    try:
        net = network(tail(PING_LOG, 1_500_000), now)
    except OSError:
        net = None
    try:
        backup = iso(BACKUP.stat().st_mtime)
    except OSError:
        backup = None
    return {"schema": 1, "generated_at": iso(now), "interval_s": INTERVAL,
            "up_since": iso(now - float(Path("/proc/uptime").read_text().split()[0])), "services": services(), "network": net,
            "backup": {"at": backup, "restore_test": restore_test(state)},
            "memory_mb": {"available": mem["MemAvailable"] // 1024, "total": mem["MemTotal"] // 1024},
            "disk_used_pct": round(100 * disk.used / disk.total)}


def pack(data):
    """Последний заслон: в файл не должно попасть ничего похожего на адрес, имя узла или путь."""
    text = json.dumps(data, separators=(",", ":"))
    if m := SECRET.search(text):
        raise SystemExit(f"не отправляю: в данных есть лишнее ({m[0][:4]}…)")
    return text


def publish(text):
    """Один коммит без истории, каждый раз поверх прежнего: репозиторий не растёт."""
    env = {**os.environ, "GIT_SSH_COMMAND": f"ssh -i '{KEY}' -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=15 "
                                            f"-o StrictHostKeyChecking=yes -o UserKnownHostsFile='{KNOWN}'",
           "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_GLOBAL": "/dev/null",
           **{f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "homebox"), ("EMAIL", "homebox@users.noreply.github.com"))}}
    with tempfile.TemporaryDirectory() as d:
        Path(d, "status.json").write_text(text)
        for cmd in (["init", "-q", "-b", "main"], ["add", "status.json"], ["commit", "-q", "-m", "status"], ["push", "-q", "--force", REMOTE, "main"]):
            r = run("git", *cmd, cwd=d, env=env)
            if r.returncode:
                return f"git {cmd[0]}: {r.stderr.strip()[-300:]}"
    return ""


def main():
    try:
        state = json.loads(STATE.read_text())
    except (OSError, ValueError):
        state = {}
    text = pack(collect(state))
    if "--dry-run" in sys.argv:
        print(text)
        return 0
    error = publish(text)
    state["failed"] = state.get("failed", 0) + 1 if error else 0
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state))
    if error:
        print(f"не отправлено ({state['failed']} подряд): {error}", file=sys.stderr)
    return 1 if state["failed"] == WARN_AFTER else 0      # один раз, чтобы не писать каждые 10 минут


if __name__ == "__main__":
    sys.exit(main())
