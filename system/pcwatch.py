#!/usr/bin/env python3
"""homebox side of the PC watchdog: alerts via ntfy on BSOD, hang/offline, hot GPU, unhealthy disk."""
import json, os, subprocess, time, datetime
S = "/var/lib/pcwatch/status.json"; ST = "/var/lib/pcwatch/state.json"; LOG = "/var/lib/pcwatch/events.log"
def notify(t, m, p="4"):
    subprocess.run(["/usr/local/bin/notify", t, m, p])
    open(LOG, "a").write(f"{datetime.datetime.now():%F %T} {t}: {m}\n")
st = json.load(open(ST)) if os.path.exists(ST) else {"offline": False}
up = subprocess.run(["ping", "-c2", "-W2", "192.168.1.20"], capture_output=True).returncode == 0
age = time.time() - os.path.getmtime(S) if os.path.exists(S) else 1e9
if age > 15 * 60:
    if not st["offline"]:
        notify("ПК", "ПК не отвечает: " + ("выключен или нет сети" if not up else "сеть есть, но отчётов нет — возможно завис"), "4")
        st["offline"] = True
else:
    if st["offline"]:
        notify("ПК", "ПК снова на связи", "2"); st["offline"] = False
    d = json.load(open(S, encoding="utf-8-sig"))
    if d.get("bsodNew"): notify("ПК: СИНИЙ ЭКРАН", "Был BSOD, ПК перезагрузился", "5")
    elif d.get("unexpectedShutdownNew"): notify("ПК", "Неожиданное выключение/перезагрузка ПК", "4")
    if d.get("wheaNew"): notify("ПК", f"Аппаратные ошибки WHEA: {d['wheaNew']}", "4")
    g = (d.get("gpu") or "").split(",")
    if g and g[0].strip().replace(".","",1).isdigit() and float(g[0]) >= 85 and not st.get("hot"):
        notify("ПК", f"Видеокарта горячая: {g[0].strip()}°C", "4"); st["hot"] = True
    elif g and g[0].strip().replace(".","",1).isdigit() and float(g[0]) < 80: st["hot"] = False
    for k in d.get("disks", []):
        if k.get("health") not in ("Healthy", None) and not st.get("disk_" + k["name"]):
            notify("ПК: ДИСК", f"{k['name']}: {k['health']} — срочно бэкап!", "5"); st["disk_" + k["name"]] = True
json.dump(st, open(ST, "w"))
