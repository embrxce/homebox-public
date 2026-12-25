"""Проверка записи на настоящей Windows (CI): служба и приёмник рядом, на localhost. Аргумент: путь к blackbox.exe."""
import json, os, subprocess, sys, tempfile, time, winreg
from pathlib import Path

import blackbox as b

root = Path(tempfile.mkdtemp())
pc = root / "pc"
pc.mkdir()
token = "ci"
(pc / "blackbox.ini").write_text(f"host=127.0.0.1\nport={b.FEED}\ntoken={token}\n")
(root / "conf.json").write_text(json.dumps({"token": token}))
env = {**os.environ, "BLACKBOX_DATA": str(root / "data"), "BLACKBOX_CONF": str(root / "conf.json")}
serve = lambda: subprocess.Popen([sys.executable, str(Path(b.__file__))], env=env)
start = b.now() - 60000
records = lambda: b.Store(root / "data").read(start, b.now() + 60000)


def until(what, test, seconds=40):
    end = time.time() + seconds
    while time.time() < end:
        if x := test():
            return x
        time.sleep(0.5)
    rs = records()
    print({k: sum(r["k"] == k for r in rs) for k in {r["k"] for r in rs}}, [r for r in rs if r["k"] == "fail"], rs[-5:])
    sys.exit(f"НЕ ВЫШЛО: {what}")


server = serve()
time.sleep(1)
box = subprocess.Popen([sys.argv[1], str(pc), "3600"])
try:
    until("список уже работающих процессов", lambda: [r for r in records() if r["k"] == "ps"] and [r for r in records() if r["k"] == "sys"])
    time.sleep(3)
    for i in range(20):
        subprocess.run(["cmd.exe", "/c", f"exit {i + 40}"])
    done = b.now()
    got = until("20 коротких процессов с кодами выхода", lambda: (lambda rs: rs if set(range(40, 60)) <= {r["exit"] for r in rs if r["k"] == "ps-" and r["name"].lower() == "cmd.exe"} else None)(records()))
    print("короткие процессы пойманы, от последнего до записи на homebox", b.now() - done, "мс вместе с чтением файла")
    line = [r for r in got if r["k"] == "ps+" and "exit 45" in (r.get("cmd") or "")]
    assert line and line[0]["ppid"] == os.getpid(), line
    assert line[0].get("user"), line

    subprocess.run(["cmd.exe", "/c", "rem --password=hunter2secret"])
    until("вырезанный пароль", lambda: [r for r in records() if "rem --password=***" in (r.get("cmd") or "")])
    assert "hunter2secret" not in json.dumps(records())

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\HomeboxCheck") as k:
        winreg.SetValueEx(k, "mark", 0, winreg.REG_SZ, "тайна")
    got = until("запись в реестр", lambda: [r for r in records() if r["k"] == "reg" and r.get("val") == "mark"])
    print("реестр:", got[0])
    assert "HomeboxCheck" in got[0]["key"], got[0]
    assert "тайна" not in json.dumps(records(), ensure_ascii=False)

    subprocess.run(["eventcreate", "/T", "ERROR", "/ID", "77", "/L", "SYSTEM", "/D", "homebox-check"], check=True)
    until("ошибка в журнале", lambda: [r for r in records() if r["k"] == "log" and r["id"] == 77])
    until("драйверы ядра", lambda: any(r["k"] == "drv" and r["path"].lower().endswith("ntoskrnl.exe") or r["path"].lower().endswith(".sys") for r in records() if r["k"] == "drv"))

    # homebox пропал и вернулся: записанное за это время досылается, номера не повторяются
    server.kill()
    server.wait()
    subprocess.run(["cmd.exe", "/c", "exit 99"])
    time.sleep(3)
    server = serve()
    until("долг после обрыва", lambda: [r for r in records() if r["k"] == "ps-" and r["exit"] == 99])
    seq = [r["s"] for r in records()]
    assert len(seq) == len(set(seq)), "повторы"

    time.sleep(65)
    rs = records()
    me = [r for r in rs if r["k"] == "me"]
    trace = [r for r in rs if r["k"] == "trace"]
    print("служба:", me[-1], "| секунд работы:", (me[-1]["t"] - rs[0]["t"]) // 1000, "| трассировка:", trace[-1:], "| сбои датчиков:", [r for r in rs if r["k"] == "fail"])
    print("пример sys:", [r for r in rs if r["k"] == "sys"][-1])
    print("записей:", {k: sum(r["k"] == k for r in rs) for k in sorted({r["k"] for r in rs})})
    vit = [r for r in rs if r["k"] == "sys"]
    assert all(k in vit[-1] for k in ("cpu", "dpc", "irq", "rd", "wr", "lat", "queue")), vit[-1]
    assert sum(r["wr"] for r in vit) > 0 and max(r["dpc"] + r["irq"] for r in vit) < 100, "диск или драйверы показывают ерунду"
    assert me[-1]["mb"] < 150
    # Худшая задержка на общей машине GitHub случайна, поэтому проверяем середину: без принудительной отдачи буферов она около 500 мс.
    assert trace and trace[-1]["bad"] == 0 and trace[-1]["lost"] == 0 and trace[-1]["mid"] < 300, trace
finally:
    box.kill()
    server.kill()
    subprocess.run(["logman", "stop", "HomeboxBlackbox", "-ets"], capture_output=True)
    subprocess.run(["logman", "stop", "HomeboxBlackboxReg", "-ets"], capture_output=True)
print("Всё прошло")
