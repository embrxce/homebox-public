#!/usr/bin/env python3
import json, os, subprocess, datetime, base64, urllib.request, statistics
now = datetime.datetime.now(); since = now - datetime.timedelta(hours=24)
L = []
# internet
rows = []
for line in open("/var/log/pinglog.log"):
    p = line.split()
    try: t = datetime.datetime.strptime(p[0]+" "+p[1], "%Y-%m-%d %H:%M:%S")
    except Exception: continue
    if t >= since: rows.append((p[2], float(p[3].split("=")[1].rstrip("%")), p[4].split("=")[1].rstrip("ms")))
for h in ("192.168.1.1", "8.8.8.8", "speedtest.tele2.net"):
    r = [x for x in rows if x[0] == h]
    if not r: continue
    avg = [float(x[2]) for x in r if x[2] != "NA"]
    bad = sum(1 for x in r if x[1] > 0)
    name = {'192.168.1.1': 'Роутер', '8.8.8.8': 'Google', 'speedtest.tele2.net': 'Швеция'}[h]
    ping = f"{statistics.mean(avg):.0f} мс" if avg else "нет ответа"
    L.append(f"{name}: пинг {ping}, потери в {bad} из {len(r)} минут")
# PC events
ev = "/var/lib/pcwatch/events.log"
evs = [l.strip() for l in open(ev)] if os.path.exists(ev) else []
evs = [l for l in evs if l[:10] >= since.strftime("%Y-%m-%d")]
L.append("ПК: " + ("; ".join(e[20:] for e in evs[-5:]) if evs else "без происшествий"))
# nightly backup check: only tonight's report counts (yesterday's success must not hide a silent failure)
bk = [e for e in evs if "Бэкап ПК" in e and e[:16] >= (now.strftime("%Y-%m-%d") + " 02:00")]
bk_ok = bool(bk) and "ОШИБКА" not in bk[-1] and "Не удалось" not in bk[-1]
L.append("Бэкап ПК: " + (bk[-1][20:] if bk else "НЕ ОТЧИТАЛСЯ за ночь — проверить!"))
# ad blocking
try:
    a = base64.b64encode(open("/etc/homebox-agh-auth").read().strip().encode()).decode()
    req = urllib.request.Request("http://127.0.0.1:8080/control/stats", headers={"Authorization": "Basic " + a})
    s = json.load(urllib.request.urlopen(req, timeout=10))
    L.append(f"Реклама: заблокировано {s['num_blocked_filtering']} из {s['num_dns_queries']} запросов")
except Exception as e: L.append("Реклама: статистика недоступна")
# server
df = subprocess.run(["df", "-h", "/"], capture_output=True, text=True).stdout.split("\n")[1].split()
bats = [f"/sys/class/power_supply/{d}/capacity" for d in os.listdir("/sys/class/power_supply") if d.startswith("BAT")]
bat = open(bats[0]).read().strip() if bats else "?"
smart = "OK" if "PASSED" in subprocess.run(["sudo", "smartctl", "-H", "/dev/sda"], capture_output=True, text=True).stdout else "ПРОВЕРИТЬ"
L.append(f"homebox: диск свободно {df[3]}, SMART {smart}, батарея {bat}%")
text = "\n".join(L)
os.makedirs("/home/claude/homebox/reports", exist_ok=True)
open(f"/home/claude/homebox/reports/{now:%Y-%m-%d}.md", "w").write(f"# Сводка {now:%d.%m %H:%M}\n\n" + "\n".join("- " + x for x in L) + "\n")
subprocess.run(["/usr/local/bin/notify", "Утренняя сводка" + ("" if bk_ok else " ⚠ бэкап"), text, "2" if bk_ok else "4"])
print(text)
