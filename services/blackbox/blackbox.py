#!/usr/bin/env python3
"""Чёрный ящик домашнего ПК, сторона homebox.

Порт 8103 принимает поток от службы на ПК (pc/blackbox/blackbox.cs) и сразу пишет его на диск. Порт 8102 показывает страницу.
Когда ПК возвращается после внезапной остановки, собирает последние минуты, разбирает их и шлёт короткий итог в Telegram.

Два порта и только стандартная библиотека. Настройки: ~/.config/blackbox.json (600): token, pc (адрес ПК в домашней сети).
"""
import datetime, gzip, hashlib, hmac, json, os, re, secrets, socket, subprocess, sys, threading, time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DATA = Path(os.environ.get("BLACKBOX_DATA", Path.home() / ".local/share/blackbox"))
CONF = Path(os.environ.get("BLACKBOX_CONF", Path.home() / ".config/blackbox.json"))
WEB, FEED = int(os.environ.get("BLACKBOX_WEB", 8102)), int(os.environ.get("BLACKBOX_FEED", 8103))
SETTLE = float(os.environ.get("BLACKBOX_SETTLE", 90))      # сколько ждать записей Windows о сбое после загрузки
NOTIFY = os.environ.get("BLACKBOX_NOTIFY", "/usr/local/bin/notify")
POWER = Path(os.environ.get("BLACKBOX_POWER", "/sys/class/power_supply"))
TZ = None          # часовой пояс сервера
BULK = {"reg", "top", "sys", "gpu"}                         # много и нужны недолго, остальное хранится дольше
KEEP_EVENTS, KEEP_BULK = 180, 21                            # дней
LOW_DISK = 40 << 30                                         # меньше свободного: подробности хранятся 3 дня
now = lambda: int(time.time() * 1000)
clock = lambda ms, f="%H:%M:%S": datetime.datetime.fromtimestamp(ms / 1000, TZ).strftime(f)


# ---------------------------------------------------------------- хранение
class Store:
    def __init__(self, root):
        self.root, self.files, self.lock = root, {}, threading.Lock()
        (root / "log").mkdir(parents=True, exist_ok=True)
        (root / "incidents").mkdir(exist_ok=True)
        os.chmod(root, 0o700)

    def path(self, day, bulk):
        return self.root / "log" / f"{day}.{'bulk' if bulk else 'events'}.jsonl"

    def add(self, line, rec, run):
        day, bulk = clock(rec["t"], "%Y-%m-%d"), rec["k"] in BULK
        with self.lock:
            f = self.files.get((day, bulk))
            if not f:
                if len(self.files) > 6:
                    for x in self.files.values():
                        x.close()
                    self.files.clear()
                p = self.path(day, bulk)
                f = self.files[day, bulk] = open(p, "a", encoding="utf-8")
                if p.stat().st_size:      # homebox выключился на полуслове: оборванная строка не должна испортить следующую
                    with open(p, "rb") as end:
                        end.seek(-1, 2)
                        if end.read(1) != b"\n":
                            f.write("\n")
            f.write(f'{line[:-1]},"r":"{run}"}}\n')

    def close(self):
        with self.lock:
            for f in self.files.values():
                f.close()
            self.files.clear()

    def flush(self):
        with self.lock:
            for f in self.files.values():
                f.flush()

    def read(self, start, end, kinds=None, bulk=True, tail=None):
        """Записи за промежуток, по порядку времени. tail: читать только конец файла, столько байт.

        Записи ложатся на диск раньше, чем номер последней из них: иначе сбой homebox терял бы данные. Поэтому после сбоя
        ПК может прислать хвост второй раз, и повторы отсеиваются здесь по запуску и номеру.
        """
        self.flush()
        out, seen, day = [], set(), datetime.datetime.fromtimestamp(start / 1000, TZ).date()
        while day <= datetime.datetime.fromtimestamp(end / 1000, TZ).date():
            for b in ([False, True] if bulk else [False]):
                p = self.path(day.isoformat(), b)
                zipped = Path(f"{p}.gz")
                if not p.exists() and not zipped.exists():
                    continue
                with (open(p, "rb") if p.exists() else gzip.open(zipped, "rb")) as f:
                    if tail and p.exists() and p.stat().st_size > tail:
                        f.seek(-tail, 2)
                        f.readline()
                    for line in f:
                        if kinds and not any(k in line for k in kinds):
                            continue
                        try:
                            r = json.loads(line)
                        except ValueError:
                            continue
                        if start <= r["t"] <= end and (r["r"], r["s"]) not in seen:
                            seen.add((r["r"], r["s"]))
                            out.append(r)
            day += datetime.timedelta(days=1)
        out.sort(key=lambda r: (r["t"], r["s"]))
        return out

    def tidy(self):
        """Раз в сутки: сжать прошедшие дни, убрать старые."""
        free = os.statvfs(self.root)
        bulk_days = 3 if free.f_bavail * free.f_frsize < LOW_DISK else KEEP_BULK
        today = datetime.datetime.now(TZ).date()
        for p in sorted((self.root / "log").iterdir()):
            m = re.match(r"(\d{4}-\d\d-\d\d)\.(bulk|events)\.jsonl(\.gz)?$", p.name)
            if not m:
                continue
            age = (today - datetime.date.fromisoformat(m[1])).days
            if age > (bulk_days if m[2] == "bulk" else KEEP_EVENTS):
                p.unlink()
            elif age > 1 and not m[3]:
                with self.lock:
                    f = self.files.pop((m[1], m[2] == "bulk"), None)
                    if f:
                        f.close()
                    # Долг мог прийти уже после сжатия: дописываем вторым куском, gzip такое читает как одно целое.
                    with open(p, "rb") as src, gzip.open(f"{p}.gz", "ab", 6) as dst:
                        while part := src.read(1 << 20):
                            dst.write(part)
                    p.unlink()


# ---------------------------------------------------------------- разбор
BUGCHECK = {
    0x0A: "драйвер обратился к запрещённой памяти", 0x1A: "ошибка управления памятью, часто неисправная планка", 0x1E: "программа ядра выполнила недопустимую операцию",
    0x24: "ошибка файловой системы NTFS или диска", 0x3B: "сбой в системном вызове, обычно драйвер", 0x50: "обращение к несуществующей странице памяти: драйвер или планка памяти",
    0x7A: "Windows не смогла прочитать свою память с диска: диск или кабель", 0x7E: "драйвер упал с необработанной ошибкой", 0x7F: "процессор поймал недопустимую ситуацию: железо или разгон",
    0x9F: "драйвер не справился со сном или пробуждением", 0xC2: "драйвер испортил память ядра", 0xC5: "драйвер испортил память ядра", 0xD1: "драйвер обратился к запрещённой памяти",
    0xEF: "завершился важный системный процесс", 0xF4: "завершился важный системный процесс, часто из-за диска", 0xF7: "драйвер вышел за границы своей памяти",
    0x101: "одно из ядер процессора перестало отвечать", 0x109: "кто-то изменил код ядра: драйвер или память", 0x10E: "видеодрайвер неверно работал с видеопамятью",
    0x116: "видеокарта не ответила, и драйвер не смог её перезапустить", 0x117: "видеокарта не ответила вовремя", 0x119: "ошибка планировщика видеокарты", 0x124: "процессор сообщил об аппаратной ошибке",
    0x133: "драйвер слишком долго держал процессор", 0x139: "повреждены данные ядра: драйвер или память", 0x13A: "повреждена память ядра", 0x154: "ошибка сжатой памяти: диск или планка памяти",
    0x1CA: "система перестала отвечать", 0x1E2: "Windows остановлена долгим нажатием кнопки питания",
}
CRASHED = {0xC0000005: "обращение к чужой памяти", 0xC0000409: "повреждение стека", 0xC0000374: "повреждение кучи", 0xC00000FD: "переполнение стека", 0xC0000017: "не хватило памяти",
           0xC000012D: "не хватило памяти", 0xC0000006: "не прочиталось с диска", 0x80000003: "аварийная остановка", 0xE0434352: "ошибка .NET", 0xC000001D: "недопустимая команда процессора"}


def number(v):
    try:
        return int(str(v), 0)
    except ValueError:
        return 0


def plural(n, one, few, many):
    n = abs(int(n))
    return f"{n} {one if n % 10 == 1 and n % 100 != 11 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many}"


def base(path):
    return re.split(r"[\\/]", path or "")[-1]


def diagnose(last, boot, before, after, mains=(), lan=None, router=None):
    """Чистая функция: улики на входе, вывод на выходе.

    last: последний пульс, boot: старт ядра (часы ПК, мс). before: записи до сбоя, after: после загрузки.
    mains: [(мс, есть ли сеть 220 В у homebox)], lan: сколько секунд после пульса сетевая карта ПК ещё отвечала (None: не проверяли),
    router: отвечал ли в этот момент роутер (None: не проверяли).
    """
    log = lambda rs, src, ids: [r for r in rs if r["k"] == "log" and src in r.get("src", "") and r["id"] in ids]
    gap = (boot - last) / 1000
    k41 = [r for r in log(after, "Kernel-Power", {41}) if r["t"] >= boot - 5000]
    data = k41[0].get("data", {}) if k41 else {}
    code = number(data.get("BugcheckCode", 0))
    params = [data.get(f"BugcheckParameter{i}") for i in range(1, 5)]
    if not code:
        for r in log(after, "SystemErrorReporting", {1001}):
            m = re.search(r"0x([0-9a-f]{8})\b", json.dumps(r.get("data", {})) + (r.get("text") or ""), re.I)
            if r["t"] >= boot - 5000 and m:
                code = int(m[1], 16)
    # В этом поле Windows хранит последнее нажатие вообще, оно бывает вчерашним: верим только нажатию рядом со сбоем.
    press = number(data.get("PowerButtonTimestamp", 0))
    press = (press - 116444736000000000) // 10000 if press else 0
    pressed = str(data.get("LongPowerButtonPressDetected", "")).lower() == "true" or last - 15000 <= press <= boot
    dark = [t for t, on in mains if not on and abs(t - last) <= 15000]
    leaving = [r for r in before if r["k"] == "log" and last - r["t"] <= 300000 and (
        ("Kernel-Power" in r["src"] and r["id"] in (109, 187)) or ("User32" in r["src"] and r["id"] == 1074) or ("EventLog" in r["src"] and r["id"] == 6006) or ("Kernel-General" in r["src"] and r["id"] == 13))]
    whea = [r for r in before + after if r["k"] == "log" and "WHEA" in r["src"] and r["lvl"] in (1, 2, 3) and r["t"] > last - 3600000]

    v = {"code": f"0x{code:X}" if code else None, "params": params if code else None}
    if code:
        v |= {"kind": "bsod", "title": f"Синий экран 0x{code:X}", "sure": "точно",
              "why": f"Windows сама остановила систему и записала код 0x{code:X}: {BUGCHECK.get(code, 'расшифровки этого кода у меня нет')}."}
    elif pressed:
        v |= {"kind": "button", "title": "Выключили кнопкой питания", "sure": "точно", "why": "Windows записала нажатие кнопки питания в момент остановки. Обычно так делают, когда ПК завис."}
    elif dark:
        v |= {"kind": "mains", "title": "Пропало электричество", "sure": "точно",
              "why": f"homebox в {clock(dark[0])} тоже остался без 220 В и перешёл на батарею. ПК ни при чём."}
    elif leaving:
        v |= {"kind": "leaving", "title": "Сбой во время обычного выключения", "sure": "точно", "why": "Выключение или перезагрузку уже запросили, но Windows не дошла до конца."}
    elif lan is not None and lan >= 4:
        v |= {"kind": "hang", "title": "ПК завис", "sure": "вероятно",
              "why": f"Программы замолчали, а сетевая карта отвечала ещё {plural(lan, 'секунду', 'секунды', 'секунд')}. Питание было, остановилась сама Windows: чаще всего это драйвер."}
    elif gap > 170:
        v |= {"kind": "off", "title": "ПК погас и включился не сразу", "sure": "не доказано",
              "why": f"От последнего сигнала до запуска прошло {plural(gap / 60, 'минута', 'минуты', 'минут') if gap >= 90 else plural(gap, 'секунда', 'секунды', 'секунд')}. Так бывает, если пропало питание самого ПК "
                     "или он намертво завис и его перезапустили позже."}
    else:
        v |= {"kind": "reset", "title": "Мгновенный сброс без синего экрана", "sure": "вероятно",
              "why": "Питание или сигнал сброса пропали быстрее, чем Windows успела что-либо записать. Так ведут себя блок питания, плата, контакты, кнопка сброса и иногда память или процессор. "
                     "Обычная программа так сделать не может."}

    sys_ = [r for r in before if r["k"] == "sys" and r["t"] > last - 600000]
    gpu = [r for r in before if r["k"] == "gpu" and r["t"] > last - 600000]
    signs, clean = [], []
    sign = lambda weight, text, at=None: signs.append({"w": weight, "text": text, "t": at})
    if whea:
        sign(3, f"Железо само сообщило об ошибке: {(whea[-1].get('text') or 'WHEA')[:200]}", whea[-1]["t"])
    else:
        clean.append("аппаратных ошибок WHEA не записано")
    disk = [r for r in before if r["k"] == "log" and r["src"].lower() in ("disk", "storahci", "stornvme", "ntfs", "microsoft-windows-ntfs") and r["lvl"] in (1, 2, 3) and r["t"] > last - 3600000]
    if disk:
        sign(3, f"За час до сбоя диск сообщал об ошибках: {len(disk)}. Последняя: {(disk[-1].get('text') or '')[:160]}", disk[-1]["t"])
    else:
        clean.append("диски не жаловались")
    video = [r for r in before if r["k"] == "log" and (r["src"] in ("nvlddmkm", "Display")) and r["t"] > last - 3600000]
    if video:
        sign(3, f"За час до сбоя видеодрайвер сообщал об ошибках: {len(video)}", video[-1]["t"])
    else:
        clean.append("видеодрайвер не жаловался")
    if sys_:
        s = sys_[-1]
        if s.get("limit") and s.get("commit", 0) / s["limit"] > 0.93:
            sign(3, f"Память почти кончилась: занято {s['commit'] / 1024:.1f} из {s['limit'] / 1024:.1f} ГБ", s["t"])
        else:
            clean.append("памяти хватало")
        dpc = [r for r in sys_[-10:] if (r.get("dpc") or 0) + (r.get("irq") or 0) > 15]
        if len(dpc) >= 3:
            sign(2, "Последние секунды драйверы сильно нагружали процессор", dpc[0]["t"])
        if s.get("pool", 0) > 3000:
            sign(2, f"Драйверы заняли {s['pool'] / 1024:.1f} ГБ памяти ядра, похоже на утечку", s["t"])
    if gpu:
        hot = max(gpu, key=lambda r: r.get("temp") or 0)
        if (hot.get("temp") or 0) >= 87:
            sign(2, f"Видеокарта нагрелась до {hot['temp']:.0f} °C", hot["t"])
        else:
            clean.append(f"видеокарта не перегревалась (максимум {hot.get('temp') or 0:.0f} °C)")
        if hot.get("why") and number(gpu[-1]["why"]) & 0x80:
            sign(3, "Видеокарта сама сообщила о проблеме с питанием (Power Brake)", gpu[-1]["t"])
        near = [r.get("watt") or 0 for r in gpu if r["t"] > last - 60000]
        if len(near) > 4 and near[-1] > 40 and near[-1] - min(near[-4:-1]) > 25:
            sign(2, f"Прямо перед сбоем потребление видеокарты прыгнуло до {near[-1]:.0f} Вт", gpu[-1]["t"])
    for r in [r for r in before if r["k"] == "drv+" and r["t"] > last - 900000][-3:]:
        sign(2, f"За {plural((last - r['t']) / 1000, 'секунду', 'секунды', 'секунд') if last - r['t'] < 90000 else plural((last - r['t']) / 60000, 'минуту', 'минуты', 'минут')} до сбоя загрузился драйвер {base(r['path'])}", r["t"])
    for r in [r for r in before if r["k"] == "ps-" and r["t"] > last - 300000 and (r["exit"] & 0xFFFFFFFF) in CRASHED][-3:]:
        sign(1, f"Незадолго до сбоя упала программа {r['name']}: {CRASHED[r['exit'] & 0xFFFFFFFF]}", r["t"])
    for r in [r for r in before if r["k"] == "ps+" and r["t"] > last - 15000][-3:]:
        sign(1, f"За {max(0, last - r['t']) / 1000:.1f}".replace(".", ",") + f" с до сбоя запустилась программа {r['name']}", r["t"])
    if router is False:
        sign(1, "В тот же момент пропал и роутер: проверь, не было ли скачка напряжения")
    elif v["kind"] != "mains" and mains and mains[-1][1]:
        clean.append("электричество в квартире не пропадало: homebox работал от сети")
    signs.sort(key=lambda s: -s["w"])

    step = {"bsod": "Разобрать дамп памяти: он может назвать драйвер по имени.", "button": "Вспомнить, что было на экране. Если ПК завис, смотри последние программы и драйверы ниже.",
            "mains": "Ничего чинить не нужно. От этого спасает только ИБП.", "leaving": "Посмотреть, какая программа или драйвер не дали выключиться.",
            "hang": "Проверить драйверы, которые загрузились или работали в последние минуты.",
            "off": "Проверить кабель питания, розетку и блок питания. Если такое повторится, сравнить нагрузку в моменты сбоев.",
            "reset": "Проверить питание: кабели к плате, процессору и видеокарте, другую розетку, другой блок. Память проверяется отдельным тестом."}[v["kind"]]
    v |= {"gap": round(gap, 1), "signs": signs, "clean": clean, "step": step}
    if sys_ or gpu:
        v["load"] = {"cpu": sys_[-1].get("cpu") if sys_ else None, "gpu": gpu[-1].get("load") if gpu else None, "watt": gpu[-1].get("watt") if gpu else None, "temp": gpu[-1].get("temp") if gpu else None}
    return v


def alive(records, run):
    """Какие процессы жили в конце: проигрываем старты и завершения этого запуска."""
    table = {}
    for r in records:
        if r.get("r") != run:
            continue
        if r["k"] in ("ps", "ps+"):
            table[r["pid"]] = r
        elif r["k"] == "ps-":
            table.pop(r["pid"], None)
    return table


# ---------------------------------------------------------------- приём
class Box:
    def __init__(self, conf, root=DATA):
        self.conf, self.store, self.lock = conf, Store(root), threading.RLock()
        self.file = root / "state.json"
        st = json.loads(self.file.read_text()) if self.file.exists() else {}
        self.have, self.last = st.get("have", {}), st.get("last") or {}
        self.mains, self.lan, self.router = st.get("mains", []), st.get("lan", {}), st.get("router", {})
        self.latest, self.link = {}, None
        self.recent = deque(maxlen=60)

    def save(self):
        with self.lock:
            self.have = dict(sorted(self.have.items())[-40:])
            text = json.dumps({"have": self.have, "last": self.last, "mains": self.mains[-50:], "lan": self.lan, "router": self.router})
        self.store.flush()
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(text)
        tmp.replace(self.file)

    # -- поток от ПК
    def talk(self, sock):
        sock.settimeout(8)
        f = sock.makefile("r", encoding="utf-8", errors="replace", newline="\n")
        nonce = secrets.token_hex(16)
        sock.sendall(json.dumps({"nonce": nonce}).encode() + b"\n")
        hello = json.loads(f.readline(4096) or "{}")
        want = hmac.new(self.conf["token"].encode(), nonce.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(want, str(hello.get("auth", ""))) or not re.fullmatch(r"\d{17}", str(hello.get("run", ""))):
            return
        with self.lock:
            if self.link:
                try:
                    self.link.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            self.link = sock
            prev, run = dict(self.last), hello["run"]
            sock.sendall(json.dumps({"have": 1, **self.have}).encode() + b"\n")
            if prev.get("run") != run:
                self.last = {"run": run, "boot": hello["boot"], "t": hello["now"], "rx": now(), "bye": None}
                self.lan, lan = {}, self.lan
                self.router, router = {}, self.router
                # Ядро стартовало после последнего пульса: ПК перезагружался. Иначе перезапустилась только служба.
                if prev and hello["boot"] > prev["t"] - 5000:
                    threading.Thread(target=self.returned, args=(prev, hello["boot"], lan, router), daemon=True).start()
        stop = threading.Event()

        def ack():
            while not stop.wait(1):
                try:
                    sock.sendall(b'{"ack":1}\n')
                except OSError:
                    return
        threading.Thread(target=ack, daemon=True).start()
        try:
            self.feed(f, run)
        finally:
            stop.set()
            with self.lock:
                if self.link is sock:
                    self.link = None
            self.save()

    def feed(self, f, run):
        source = run
        while line := f.readline(1 << 20):
            line = line.rstrip("\n")
            try:
                r = json.loads(line)
                if r.get("k") == "debt":
                    if not re.fullmatch(r"\d{17}", r["run"]):
                        return
                    source = r["run"]
                    continue
                if r.get("k") == "live":
                    source = run
                    continue
                seq, t, k = int(r["s"]), int(r["t"]), str(r["k"])
            except (ValueError, KeyError, TypeError):
                continue
            with self.lock:
                if seq <= self.have.get(source, 0):
                    continue
                self.have[source] = seq
                if source == self.last["run"]:
                    self.last["rx"] = now()
                    if k == "hb":
                        self.last["t"] = max(self.last["t"], t)
                        continue
                    if k == "bye":
                        self.last["bye"] = r.get("why")
                    if k == "power":
                        self.last["sleep"] = r.get("what") == "Suspend"
                    if k in ("sys", "gpu", "me", "trace", "fail"):
                        self.latest[k] = r
                    if k in ("ps+", "ps-", "drv+") or (k == "log" and not r.get("old")):
                        self.recent.append(r)
            if k != "hb":
                self.store.add(line, r, source)

    # -- ПК вернулся
    def returned(self, prev, boot, lan, router):
        planned = bool(prev.get("bye")) or prev.get("sleep")
        time.sleep(SETTLE)
        if planned:
            crash = [r for r in self.store.read(boot - 5000, now(), [b'"k":"log"'], bulk=False) if r.get("id") == 41 and "Kernel-Power" in r.get("src", "")]
            if not crash:
                return
        self.report(prev, boot, lan, router, planned, True)
        time.sleep(SETTLE * 6)      # дамп памяти Windows иногда описывает позже
        self.report(prev, boot, lan, router, planned, False)

    def report(self, prev, boot, lan, router, planned, tell):
        last, run = prev["t"], prev["run"]
        begin = int(datetime.datetime.strptime(run, "%Y%m%d%H%M%S%f").replace(tzinfo=datetime.timezone.utc).timestamp() * 1000)
        before = [r for r in self.store.read(last - 3600000, last + 5000, tail=60 << 20) if r["r"] == run]
        last = max([last] + [r["t"] for r in before if r["k"] != "log"])
        after = [r for r in self.store.read(last, boot + 900000, [b'"k":"log"'], bulk=False, tail=60 << 20) if r["r"] != run or r["t"] > last]
        procs = alive(self.store.read(begin - 5000, last, [b'"k":"ps'], bulk=False), run)
        seconds = None      # без проверки до сбоя молчание карты ничего не значит
        if lan.get("was") and (lan.get("ok") or lan.get("gone")):
            seconds = round((lan["ok"] - prev["rx"]) / 1000) if lan.get("ok") else 0
        v = diagnose(last, boot, before, after, self.mains, seconds, router.get("ok"))
        if planned:
            v["why"] += " Ящик в этот момент был остановлен, поэтому последних секунд нет."
        busy = {}
        for r in before:
            if r["k"] == "top" and r["t"] > last - 60000:
                busy |= {p[0]: p for p in r["p"]} if r.get("full") else {p[0]: p for p in r["p"] if p[0]}
        day = clock(last, "%Y%m%d-%H%M%S")
        inc = {"id": day, "t": last, "boot": boot, "run": run, "verdict": v,
               "events": [r for r in before if r["t"] > last - 180000 and r["k"] not in ("sys", "gpu", "top", "me", "trace")][-3000:],
               "sys": [r for r in before if r["k"] == "sys" and r["t"] > last - 600000], "gpu": [r for r in before if r["k"] == "gpu" and r["t"] > last - 600000],
               "procs": [{**{k: p.get(k) for k in ("pid", "ppid", "name", "user", "path", "cmd", "t")}, "use": busy.get(pid)} for pid, p in procs.items()],
               "after": [r for r in after if r["t"] >= boot - 5000][:200]}
        path = self.store.root / "incidents" / f"{day}.json.gz"
        tmp = path.with_suffix(".tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(inc, f, ensure_ascii=False)
        tmp.replace(path)
        if tell:
            # Текст уходит и в публичный ntfy: только вывод, без имён программ и адресов.
            subprocess.run([NOTIFY, "Чёрный ящик ПК", f"ПК остановился сам в {clock(last)}. {v['title']} ({v['sure']}). Последние секунды: страница чёрного ящика.", "4"], check=False)

    # -- сторож: 220 В у homebox и отвечает ли сетевая карта ПК, когда программы уже молчат
    def watch(self):
        n, tidy = 0, ""
        while True:
            n += 1
            on = mains_on()
            with self.lock:
                last = dict(self.last)
                if on is not None and (not self.mains or self.mains[-1][1] != on):
                    self.mains.append([now(), on])
            quiet = now() - last["rx"] if last else 0
            waiting = last and not last.get("bye") and not last.get("sleep") and 1500 < quiet < 900000
            if waiting or n % 30 == 0:
                if self.conf.get("pc"):
                    ok = answers(self.conf["pc"], 445)
                    with self.lock:
                        if not waiting:
                            self.lan = {"was": ok}      # карта вообще отвечает на такие проверки
                        elif ok and quiet < 30000 and self.lan.get("gone") is None:
                            self.lan["ok"] = now()
                        elif not ok:
                            self.lan.setdefault("gone", now())
                if waiting and "ok" not in self.router and (gate := gateway()):
                    self.router = {"ok": answers(gate, 53) or answers(gate, 80)}
                elif not waiting:
                    self.router = {}
            if n % 5 == 0:
                self.save()
            day = clock(now(), "%Y-%m-%d")
            if day != tidy and clock(now(), "%H") == "04":
                tidy = day
                self.store.tidy()
            time.sleep(1)

    def incidents(self):
        out = []
        for p in sorted((self.store.root / "incidents").glob("*.json.gz"), reverse=True):
            with gzip.open(p, "rt", encoding="utf-8") as f:
                x = json.load(f)
            out.append({"id": x["id"], "t": x["t"], **{k: x["verdict"].get(k) for k in ("kind", "title", "sure", "load", "code")}})
        return out

    def state(self):
        with self.lock:
            return {"now": now(), "last": {k: v for k, v in self.last.items()}, "live": bool(self.link) and now() - self.last.get("rx", 0) < 5000, "latest": self.latest, "recent": list(self.recent)[::-1]}


def mains_on():
    try:
        for p in POWER.iterdir():
            if (p / "type").read_text().strip() == "Mains":
                return (p / "online").read_text().strip() == "1"
    except OSError:
        pass
    return None


def gateway():
    try:
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            f = line.split()
            if f[1] == "00000000":
                return socket.inet_ntoa(bytes.fromhex(f[2])[::-1])
    except OSError:
        pass
    return None


def answers(host, port):
    """Ответ даёт ядро, а не программа, поэтому он есть и у зависшей системы. Отказ в соединении тоже ответ."""
    try:
        socket.create_connection((host, port), 0.8).close()
        return True
    except ConnectionRefusedError:
        return True
    except OSError:
        return False


# ---------------------------------------------------------------- страница
class Page(BaseHTTPRequestHandler):
    box = None

    def do_GET(self):
        # Только обращение по адресу или имени homebox: чужой сайт в браузере не сможет прочитать журнал через подмену DNS.
        if not re.fullmatch(r"(\d+\.\d+\.\d+\.\d+|localhost|homebox(\.[\w.-]+)?)(:\d+)?", self.headers.get("Host", "")):
            return self.send_error(403)
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/":
                return self.reply((Path(__file__).parent / "page.html").read_bytes(), "text/html")
            if m := re.fullmatch(r"/fonts/([\w-]+\.woff2)", u.path):
                font = Path(__file__).parent / "fonts" / m[1]
                if font.exists():
                    return self.reply(font.read_bytes(), "font/woff2")
            if u.path == "/api/state":
                return self.reply(self.box.state())
            if u.path == "/api/incidents":
                return self.reply(self.box.incidents())
            if u.path == "/api/incident" and re.fullmatch(r"\d{8}-\d{6}", q.get("id", "")):
                p = self.box.store.root / "incidents" / f"{q['id']}.json.gz"
                if p.exists():
                    return self.reply(gzip.decompress(p.read_bytes()))
            if u.path == "/api/find":
                return self.reply(self.find(q))
        except (ValueError, KeyError):
            return self.send_error(400)
        self.send_error(404)

    def find(self, q):
        """Поиск по суткам: процесс, драйвер, ключ реестра, текст ошибки."""
        day = datetime.datetime.strptime(q["day"], "%Y-%m-%d").replace(tzinfo=TZ)
        start, words = int(day.timestamp() * 1000), q.get("q", "").lower().split()
        kinds = {"ps": [b'"k":"ps+"', b'"k":"ps-"'], "drv": [b'"k":"drv'], "log": [b'"k":"log"'], "reg": [b'"k":"reg"']}[q.get("kind", "ps")]
        rows = []
        for r in reversed(self.box.store.read(start, start + 86399999, kinds, bulk=q.get("kind") == "reg")):
            text = " ".join(str(r.get(k) or "") for k in ("name", "path", "cmd", "key", "val", "src", "text", "user", "pid")).lower()
            if all(w in text for w in words):
                rows.append(r)
                if len(rows) >= 300:
                    break
        return rows

    def reply(self, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", kind if kind.startswith("font") else kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def listen(box):
    s = socket.create_server(("0.0.0.0", FEED), reuse_port=False)
    slots = threading.BoundedSemaphore(8)

    def one(c):
        try:
            with c:
                box.talk(c)
        except (OSError, ValueError, KeyError) as e:
            print("поток прерван:", type(e).__name__, file=sys.stderr)
        finally:
            slots.release()
    while True:
        c, _ = s.accept()
        if slots.acquire(blocking=False):
            threading.Thread(target=one, args=(c,), daemon=True).start()
        else:
            c.close()


def main():
    box = Page.box = Box(json.loads(CONF.read_text()))
    threading.Thread(target=box.watch, daemon=True).start()
    threading.Thread(target=listen, args=(box,), daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", WEB), Page).serve_forever()


if __name__ == "__main__":
    main()
