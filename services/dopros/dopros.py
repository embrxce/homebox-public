#!/usr/bin/env python3
"""Допрос вещей: кто из домашних устройств кому звонит, по DNS-журналу AdGuard Home.

Страница :8112 (только Tailscale): допрос, детектор лжи, обыск приложения, намордник.
Виден только адрес, который вещь искала. Что она отправила, не видно. Записываются лишь вещи, которые хозяин отметил сам:
адреса, которые искали остальные устройства в квартире, не сохраняются и не показываются.

Без sudo, только стандартная библиотека. Вход в AdGuard: ~/.config/dopros.json (600), его создаёт `dopros.py login`.
"""
import base64, datetime as dt, getpass, json, os, re, socket, sqlite3, statistics, subprocess, sys, threading, time
import http.client, urllib.error, urllib.parse, urllib.request
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from who import BAD, KINDS, base, who

DATA = Path(os.environ.get("DOPROS_DATA", Path.home() / ".local/share/dopros"))
CONF = Path(os.environ.get("DOPROS_CONF", Path.home() / ".config/dopros.json"))
PORT = int(os.environ.get("DOPROS_PORT", 8112))
NOTIFY = os.environ.get("DOPROS_NOTIFY", "/usr/local/bin/notify")
LAN = os.environ.get("DOPROS_LAN", "192.168.1.")
SELF = {LAN + "1", LAN + "109"}                     # роутер и сам homebox: не вещи
TZ = None                                           # часовой пояс сервера
KEEP = 60 * 86400                                   # сколько хранить записи
POLL, FAST, PRESENCE = 60, 5, 60                    # секунд; FAST во время обыска
BACK = 86400                                        # сколько журнала прочитать, когда вещь отметили
SAME = 5                                            # IPv4 и IPv6 одного адреса за 5 секунд: одно обращение
RAID = 120
HOST = re.compile(r"(?=.{4,253}$)([a-z0-9_]([a-z0-9_-]{0,61}[a-z0-9_])?\.)+[a-z][a-z0-9-]{1,62}")
TYPES = {"tv": "телевизор", "phone": "телефон", "pc": "компьютер", "speaker": "колонка", "other": "вещь"}
MARK = "! dopros: правила ниже ставит и убирает служба «допрос вещей»"
now = lambda: int(time.time())


class Refused(Exception):
    """Понятный человеку отказ: текст показывается на странице."""


def clock(t, f="%H:%M"):
    return dt.datetime.fromtimestamp(t, TZ).strftime(f)


def midnight(t):
    return int(dt.datetime.fromtimestamp(t, TZ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def plural(n, one, few, many):
    return f"{n} {one if n % 10 == 1 and n % 100 != 11 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many}"


def times(n):
    return plural(n, "раз", "раза", "раз")


def span(sec):
    m = max(1, round(sec / 60))
    return plural(m, "минуту", "минуты", "минут") if m < 90 else plural(round(m / 60), "час", "часа", "часов")


# ---------------------------------------------------------------- AdGuard
class AdGuard:
    def __init__(self):
        self.pause = 0                              # после отказа во входе не стучимся: AdGuard блокирует за подбор

    def call(self, path, body=None, conf=None, **query):
        if not conf:
            if time.time() < self.pause:
                raise Refused("AdGuard не принял пароль. Введи его заново: python3 ~/apps/dopros/dopros.py login")
            try:
                conf = json.loads(CONF.read_text())
            except FileNotFoundError:
                raise Refused("Нет входа в AdGuard. На homebox нужно один раз выполнить: python3 ~/apps/dopros/dopros.py login") from None
        url = conf["url"] + "/control/" + path + ("?" + urllib.parse.urlencode(query) if query else "")
        head = {"Authorization": "Basic " + base64.b64encode(f"{conf['user']}:{conf['password']}".encode()).decode()}
        if body is not None:
            head["Content-Type"] = "application/json"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, None if body is None else json.dumps(body).encode(), head), timeout=30) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):
                self.pause = time.time() + 900
                raise Refused("AdGuard не принял пароль. Введи его заново: python3 ~/apps/dopros/dopros.py login") from None
            raise Refused(f"AdGuard ответил ошибкой {e.code}") from None
        except (OSError, http.client.HTTPException):
            raise Refused("AdGuard не отвечает") from None
        try:
            return json.loads(raw) if raw.strip()[:1] in (b"{", b"[") else None
        except ValueError:
            raise Refused("AdGuard прислал непонятный ответ") from None

    def log(self, since, search=None):
        """Записи журнала новее since, от новых к старым, страницами."""
        older = None
        for _ in range(400):
            q = {"limit": 500, **({"older_than": older} if older else {}), **({"search": search} if search else {})}
            page = self.call("querylog", **q) or {}
            for r in page.get("data") or []:
                t = stamp(r["time"])
                if t < since:
                    return
                yield t, r
            if not page.get("oldest") or page["oldest"] == older or stamp(page["oldest"]) < since:
                return
            older = page["oldest"]

    def rules(self):
        r = self.call("filtering/status")
        if not isinstance(r, dict) or "user_rules" not in r:
            raise Refused("AdGuard не отдал свои правила, ничего не меняю")
        return r["user_rules"] or []


def stamp(s):
    """Время AdGuard с наносекундами -> секунды."""
    m = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d+)?(Z|[+-]\d\d:\d\d)", s)
    return dt.datetime.fromisoformat(m[1] + m[3].replace("Z", "+00:00")).timestamp() + float(m[2] or 0)


def neighbours():
    """Кто сейчас в домашней сети: адрес -> (MAC, отвечает ли). MAC наружу не отдаётся."""
    try:
        out = subprocess.run(["ip", "-4", "neigh"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return {}
    found = {}
    for line in out.splitlines():
        p = line.split()
        if p and p[0].startswith(LAN) and p[0] not in SELF and "lladdr" in p:
            found[p[0]] = (p[p.index("lladdr") + 1].lower(), p[-1] == "REACHABLE")
    return found


def poke(ips):
    """Пустой пакет заставляет ядро спросить адрес заново. ping здесь нельзя: служба работает с NoNewPrivileges."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for ip in ips:
            try:
                s.sendto(b"", (ip, 9))
            except OSError:
                pass


# ---------------------------------------------------------------- хранение и сбор
SCHEMA = """
CREATE TABLE IF NOT EXISTS device(id INTEGER PRIMARY KEY, name TEXT, kind TEXT, mac TEXT UNIQUE, ip TEXT, since INTEGER);
CREATE TABLE IF NOT EXISTS call(dev INTEGER, host TEXT, slot INTEGER, blocked INTEGER, PRIMARY KEY(dev, host, slot)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS call_time ON call(dev, slot);
CREATE TABLE IF NOT EXISTS seen(dev INTEGER, minute INTEGER, PRIMARY KEY(dev, minute)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS trial(id INTEGER PRIMARY KEY, dev INTEGER, claim TEXT, start INTEGER, end INTEGER, told INTEGER DEFAULT 0, result TEXT);
CREATE TABLE IF NOT EXISTS raid(id INTEGER PRIMARY KEY, dev INTEGER, app TEXT, start INTEGER, end INTEGER, result TEXT);
CREATE TABLE IF NOT EXISTS muzzle(id INTEGER PRIMARY KEY, dev INTEGER, host TEXT, start INTEGER, until INTEGER, UNIQUE(dev, host));
CREATE TABLE IF NOT EXISTS rule(text TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS mark(key TEXT PRIMARY KEY, value TEXT);
"""
OURS = "$client="                                   # так выглядит в журнале блокировка намордником
LIST, MUZZLE = 1, 2


class Dopros:
    def __init__(self, root=DATA, guard=None, around=neighbours):
        root.mkdir(parents=True, exist_ok=True)
        os.chmod(root, 0o700)
        self.sql = sqlite3.connect(root / "dopros.db", check_same_thread=False, isolation_level=None)
        self.sql.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;" + SCHEMA)
        self.lock, self.guarded, self.polling = threading.RLock(), threading.Lock(), threading.Lock()
        self.guard, self.around, self.net, self.trouble = guard or AdGuard(), around, {}, ""
        self.wake = threading.Event()

    def q(self, text, *args):
        with self.lock:
            return self.sql.execute(text, args).fetchall()

    def device(self, dev):
        r = self.q("SELECT id, name, kind, mac, ip, since FROM device WHERE id=?", dev)
        if not r:
            raise Refused("Такой вещи нет")
        return dict(zip(("id", "name", "kind", "mac", "ip", "since"), r[0]))

    # ---- журнал
    def store(self, dev, t, r):
        host = ((r.get("question") or {}).get("name") or "").lower().rstrip(".")
        if not HOST.fullmatch(host) or host.endswith((".arpa", ".local", ".lan", ".home", ".internal")):
            return
        blocked = 0
        if str(r.get("reason", "")).startswith("Filtered"):
            blocked = MUZZLE if any(OURS in (x.get("text") or "") for x in r.get("rules") or []) else LIST
        self.q("INSERT INTO call VALUES(?,?,?,?) ON CONFLICT DO UPDATE SET blocked=max(blocked, excluded.blocked)", dev, host, int(t) // SAME, blocked)
        self.q("INSERT OR IGNORE INTO seen VALUES(?,?)", dev, int(t) // 60)

    def poll(self):
        with self.polling:
            began = time.time()
            last = self.q("SELECT value FROM mark WHERE key='poll'")
            since = max(float(last[0][0]) - 15, began - BACK) if last else began - 60
            mine = {ip: d for d, ip in self.q("SELECT id, ip FROM device WHERE ip IS NOT NULL")}
            if mine:
                rows = [(mine[r["client"]], t, r) for t, r in self.guard.log(since) if r.get("client") in mine]
                with self.lock:
                    self.sql.execute("BEGIN")
                    try:
                        for row in rows:
                            self.store(*row)
                    finally:
                        self.sql.execute("COMMIT")
            else:
                self.guard.call("status")
            self.q("INSERT OR REPLACE INTO mark VALUES('poll', ?)", str(began))

    def look(self, wait=9):
        """Кто в сети. Если адрес вещи занял кто-то другой, запись останавливается: чужое устройство не должно попасть в журнал."""
        poke({ip for ip, in self.q("SELECT ip FROM device WHERE ip IS NOT NULL")} | set(self.net))
        time.sleep(wait)                            # ядру нужно до 8 секунд, чтобы понять, что адрес не отвечает
        self.net = net = self.around()
        where = {mac: ip for ip, (mac, live) in sorted(net.items(), key=lambda x: x[1][1])}
        moved = False
        for dev, mac, ip in self.q("SELECT id, mac, ip FROM device"):
            new = where.get(mac) or (None if ip in net else ip)
            if new != ip:
                self.q("UPDATE device SET ip=? WHERE id=?", new, dev)
                moved = True
            if new in net and net[new][1]:
                self.q("INSERT OR IGNORE INTO seen VALUES(?,?)", dev, now() // 60)
        if moved:
            self.sync()

    def tick(self):
        """Сроки: намордники, обыски, проверки, старые записи."""
        t = now()
        if self.q("DELETE FROM muzzle WHERE until AND until<=? RETURNING id", t) or self.dirty():
            self.sync()
        for rid, dev, start, end in self.q("SELECT id, dev, start, end FROM raid WHERE result IS NULL AND end<=?", t):
            self.poll()
            self.q("UPDATE raid SET result=? WHERE id=?", json.dumps(self.search(dev, start, end), ensure_ascii=False), rid)
        for tid, dev, start, end in self.q("SELECT id, dev, start, end FROM trial WHERE result IS NULL AND end<=?", t):
            v = self.verdict(dev, start, end)
            self.q("UPDATE trial SET result=? WHERE id=?", json.dumps(v, ensure_ascii=False), tid)
            if end - start >= 3600:                 # короткую проверку ждут у экрана, о длинной напоминаем. Без адресов: только итог.
                try:
                    subprocess.run([NOTIFY, "Детектор лжи", f"{self.device(dev)['name']}: {v['title']}", "2"], timeout=30, capture_output=True)
                except (OSError, subprocess.TimeoutExpired, Refused):
                    pass
        self.q("DELETE FROM call WHERE slot<?", (t - KEEP) // SAME)
        self.q("DELETE FROM seen WHERE minute<?", (t - KEEP) // 60)

    # ---- вещи
    def add(self, ip, name, kind):
        name = " ".join(str(name).split())[:40]
        if not name or kind not in TYPES:
            raise Refused("Дай вещи имя")
        if ip not in self.net:
            raise Refused("Этой вещи сейчас нет в сети. Включи её и попробуй через минуту")
        if self.q("SELECT 1 FROM device WHERE mac=?", self.net[ip][0]):
            raise Refused("Эта вещь уже в списке")
        dev = self.q("INSERT INTO device(name, kind, mac, ip, since) VALUES(?,?,?,?,?) RETURNING id", name, kind, self.net[ip][0], ip, now())[0][0]
        threading.Thread(target=self.backfill, args=(dev, ip), daemon=True).start()
        return {"id": dev}

    def backfill(self, dev, ip):
        """Последние сутки из журнала, чтобы вещи было что рассказать сразу."""
        try:
            for t, r in self.guard.log(time.time() - BACK, f'"{ip}"'):
                if r.get("client") == ip:
                    self.store(dev, t, r)
            self.q("UPDATE device SET since=coalesce((SELECT min(slot)*? FROM call WHERE dev=?), since) WHERE id=?", SAME, dev, dev)
        except Refused as e:
            self.trouble = str(e)

    def forget(self, dev):
        self.device(dev)
        self.q("DELETE FROM muzzle WHERE dev=?", dev)
        self.sync()
        for table in ("call", "seen", "trial", "raid"):
            self.q(f"DELETE FROM {table} WHERE dev=?", dev)
        self.q("DELETE FROM device WHERE id=?", dev)

    # ---- выборки
    def rows(self, dev, start, end):
        """Собеседники за промежуток. Когда у сайта больше четырёх поддоменов, они идут одной строкой."""
        got = self.q("SELECT host, count(*), min(slot), max(slot), sum(blocked=?), sum(blocked=?) FROM call WHERE dev=? AND slot>=? AND slot<? GROUP BY host",
                     LIST, MUZZLE, dev, start // SAME, -(-end // SAME))
        many = defaultdict(int)
        for h, *_ in got:
            many[base(h), who(h)] += 1
        out = {}
        for h, n, a, b, listed, muzzled in got:
            owner, kind = who(h)
            wide = many[base(h), (owner, kind)] > 4 and who(base(h)) == (owner, kind)
            key = base(h) if wide else h
            r = out.setdefault(key, {"host": key, "owner": owner, "kind": kind, "n": 0, "first": a * SAME, "last": 0, "listed": 0, "muzzled": 0})
            r["n"] += n
            r["first"], r["last"] = min(r["first"], a * SAME), max(r["last"], b * SAME)
            r["listed"] += listed
            r["muzzled"] += muzzled
        shut = {h for h, in self.q("SELECT host FROM muzzle WHERE dev=?", dev)}
        for r in out.values():
            if r["listed"] and r["kind"] in ("?", "maker"):
                r["kind"] = "spy"
                r["bylist"] = True                  # так решил список AdGuard, а не наша таблица
            r["bad"], r["label"] = r["kind"] in BAD, "реклама или слежка" if r.get("bylist") else KINDS[r["kind"]]
            r["shut"] = any(r["host"] == h or r["host"].endswith("." + h) for h in shut)
        return sorted(out.values(), key=lambda r: (-r["n"], r["host"]))

    def minutes(self, dev, start, end):
        return self.q("SELECT count(*) FROM seen WHERE dev=? AND minute>=? AND minute<?", dev, start // 60, -(-end // 60))[0][0]

    # ---- допрос
    QUESTIONS = {"today": "С кем говоришь сегодня?", "tattle": "Кому докладываешь обо мне?", "night": "Чем занимаешься по ночам?",
                 "often": "К кому бегаешь чаще всего?", "new": "Кто у тебя новенький?", "hide": "Кого недоговариваешь?"}

    def ask(self, dev, what, word=""):
        d, t = self.device(dev), now()
        day = midnight(t)
        if word:
            return self.about(d, word)
        if what not in self.QUESTIONS:
            raise Refused("Такого вопроса нет")
        if not self.q("SELECT 1 FROM call WHERE dev=? LIMIT 1", dev):
            return {"say": "Молчу. В журнале homebox обо мне нет ни строчки.",
                    "note": "Либо вещь никому не звонила, либо спрашивает адреса мимо homebox: на телефоне так делает «Частный DNS» и VPN, на ПК свой DNS."}
        if what == "today":
            rows = self.rows(dev, day, t)
            bad = [r for r in rows if r["bad"]]
            if not rows:
                return {"say": "Сегодня ни с кем. День только начался или я сплю."}
            return {"say": f"Сегодня у меня {plural(len(rows), 'собеседник', 'собеседника', 'собеседников')}. Чаще всего зову {name(rows[0])}: {times(rows[0]['n'])}."
                    + (f" Из них {plural(len(bad), 'собирает данные или крутит', 'собирают данные или крутят', 'собирают данные или крутят')} рекламу." if bad else " Рекламы и слежки среди них не вижу."), "rows": rows}
        if what == "tattle":
            rows = [r for r in self.rows(dev, t - 7 * 86400, t) if r["bad"]]
            if not rows:
                return {"say": "За неделю никому. По крайней мере никому из тех, кого homebox знает в лицо.", "note": "Спроси ещё «Кого недоговариваешь?»: там неопознанные."}
            total, stopped = sum(r["n"] for r in rows), sum(r["listed"] + r["muzzled"] for r in rows)
            say = f"За неделю {times(total)}. Главный слушатель: {name(rows[0])}, {rows[0]['label']}."
            say += " Ни один звонок не прошёл, homebox всё оборвал." if stopped == total else f" {times(stopped).capitalize()} homebox меня оборвал, {times(total - stopped)} прошло." if stopped else " И никто меня не остановил."
            return {"say": say, "rows": rows}
        if what == "night":
            a, b = day + 3600, min(t, day + 6 * 3600)
            if t < a + 1800:
                a, b = a - 86400, day - 18 * 3600
            rows = self.rows(dev, a, b)
            on = self.minutes(dev, a, b)
            when = f"Записи с {clock(a)} до {clock(b)}, {clock(a, '%d.%m')}."
            if not rows:
                return {"say": f"Не сплю {span(on * 60)}, но никому не звоню." if on else "Ночью я не в сети.", "note": when}
            return {"say": f"Пока ты спишь, у меня {plural(sum(r['n'] for r in rows), 'звонок', 'звонка', 'звонков')}. Больше всего достаётся {name(rows[0])}.", "rows": rows, "note": when}
        if what == "often":
            best = None
            for r in self.rows(dev, t - 86400, t)[:15]:
                slots = [s for s, in self.q("SELECT DISTINCT slot FROM call WHERE dev=? AND (host=? OR host LIKE ?) AND slot>=? ORDER BY slot", dev, r["host"], "%." + r["host"], (t - 86400) // SAME)]
                gaps = [(b - a) * SAME for a, b in zip(slots, slots[1:]) if (b - a) * SAME > 20]
                if len(gaps) >= 5:
                    mid = statistics.median(gaps)
                    steady = sum(abs(g - mid) <= mid * .15 for g in gaps) / len(gaps)
                    if steady >= .6 and (not best or len(gaps) > best[2]):
                        best = (r, mid, len(gaps))
            rows = self.rows(dev, t - 86400, t)[:10]
            if best:
                return {"say": f"К {name(best[0])}, как по будильнику: примерно раз в {span(best[1])}. Человек так не нажимает, это я сама по себе.", "rows": [best[0]] + [r for r in rows if r["host"] != best[0]["host"]], "note": "За последние сутки."}
            return {"say": f"К {name(rows[0])}: {times(rows[0]['n'])} за сутки. Расписания у меня нет." if rows else "За сутки ни к кому.", "rows": rows}
        if what == "new":
            if t - d["since"] < 3 * 86400:
                return {"say": f"Рано спрашивать. Ты слушаешь меня только с {clock(d['since'], '%d.%m, %H:%M')}, для тебя я весь новенький.", "note": "Ответ появится через трое суток записей."}
            edge = t - min(7 * 86400, (t - d["since"]) // 2)
            old = {r["host"] for r in self.rows(dev, d["since"], edge)} | {base(h) for h, in self.q("SELECT DISTINCT host FROM call WHERE dev=? AND slot<?", dev, edge // SAME)}
            rows = [r for r in self.rows(dev, edge, t) if r["host"] not in old and base(r["host"]) not in old]
            return {"say": f"С {clock(edge, '%d.%m')} появилось {plural(len(rows), 'новое знакомство', 'новых знакомства', 'новых знакомств')}. Самое шумное: {name(rows[0])}." if rows else f"С {clock(edge, '%d.%m')} никого, круг общения прежний.", "rows": rows}
        rows = [r for r in self.rows(dev, t - 7 * 86400, t) if r["kind"] == "?"]
        return {"say": f"Есть {plural(len(rows), 'адрес', 'адреса', 'адресов')}, по которым homebox не знает хозяина. Чаще других {rows[0]['host']}." if rows else "Никого. Всех моих собеседников за неделю homebox знает.", "rows": rows,
                "note": "Неопознанный не значит плохой: таблица известных хозяев короткая." if rows else ""}

    def about(self, d, word):
        word = word.strip().lower()[:60]
        if len(word) < 2:
            raise Refused("Напиши хотя бы две буквы адреса или компании")
        rows = [r for r in self.rows(d["id"], d["since"] - BACK, now()) if word in r["host"] or word in r["owner"].lower() or word in r["label"]]
        since = f"Записи с {clock(d['since'], '%d.%m, %H:%M')}."
        if not rows:
            return {"say": f"«{word}»? Впервые слышу.", "note": since + " Если прошло через VPN или мимо homebox, этого здесь нет."}
        return {"say": f"Да. {times(sum(r['n'] for r in rows)).capitalize()}, последний раз {clock(max(r['last'] for r in rows), '%d.%m в %H:%M')}.", "rows": rows, "note": since}

    # ---- детектор лжи
    def verdict(self, dev, start, end):
        d, end = self.device(dev), min(end, now())
        rows, on = self.rows(dev, start, end), self.minutes(dev, start, end)
        bad, odd = [r for r in rows if r["bad"]], [r for r in rows if r["kind"] in ("?", "maker")]
        out = {"on": on, "rows": bad + odd, "calls": sum(r["n"] for r in rows)}
        before = max(d["since"], start - 86400)
        was = self.minutes(dev, before, start)
        if was >= 30 and on >= 10:
            count = lambda rs: sum(r["n"] for r in rs if r["bad"])
            out["rate"] = [round(count(self.rows(dev, before, start)) * 60 / was, 1), round(count(bad) * 60 / on, 1)]
        if bad:
            n = sum(r["n"] for r in bad)
            return {**out, "code": "lie", "title": "Попалась", "why": f"Обещает молчать, а сама {times(n)} искала адреса сбора данных и рекламы. Чаще всего: {name(bad[0])}."}
        if on < 10:
            return {**out, "code": "off", "title": "Нечего проверять", "why": f"Вещь была в сети {plural(on, 'минуту', 'минуты', 'минут')}. Нужно хотя бы десять."}
        if not rows:
            return {**out, "code": "mute", "title": "Молчит", "why": f"{span(on * 60).capitalize()} в сети и ни одного адреса. Либо правда молчит, либо звонит мимо homebox: журнал этого не различает."}
        if odd:
            return {**out, "code": "odd", "title": "Темнит", "why": "Известных адресов слежки нет, но есть служебные или неопознанные. По одному адресу нельзя сказать, зачем вещь туда ходит."}
        return {**out, "code": "clean", "title": "Не врёт", "why": f"{span(on * 60).capitalize()} в сети, {plural(out['calls'], 'звонок', 'звонка', 'звонков')}, и ни одного известного адреса сбора данных или рекламы."}

    def begin_trial(self, dev, claim, minutes):
        self.device(dev)
        if minutes not in (15, 180, 1440):
            raise Refused("Такого срока нет")
        if self.q("SELECT 1 FROM trial WHERE dev=? AND result IS NULL", dev):
            raise Refused("Проверка этой вещи уже идёт")
        self.q("INSERT INTO trial(dev, claim, start, end) VALUES(?,?,?,?)", dev, " ".join(str(claim).split())[:120] or "Ничего о тебе не собираю", now(), now() + minutes * 60)

    def stop_trial(self, tid):
        self.q("UPDATE trial SET end=? WHERE id=? AND result IS NULL", now(), tid)
        self.poll()
        self.tick()

    def trials(self, dev):
        return [{"id": i, "claim": c, "start": a, "end": b, "live": r is None, **(json.loads(r) if r else self.verdict(dev, a, b))}
                for i, c, a, b, r in self.q("SELECT id, claim, start, end, result FROM trial WHERE dev=? ORDER BY id DESC LIMIT 20", dev)]

    # ---- обыск приложения
    def search(self, dev, start, end):
        noise = self.noise(dev, start)
        rows = self.rows(dev, start, end)
        fresh = [r for r in rows if r["host"] not in noise]
        return {"rows": fresh, "noise": [r for r in rows if r["host"] in noise], "bad": sum(r["bad"] for r in fresh)}

    def noise(self, dev, start):
        """Фон: кто звучал за две минуты до обыска или почти каждый час в последние сутки."""
        hosts = {h for h, in self.q("SELECT DISTINCT host FROM call WHERE dev=? AND slot>=? AND slot<?", dev, (start - RAID) // SAME, start // SAME)}
        hosts |= {h for h, in self.q("SELECT host FROM call WHERE dev=? AND slot>=? AND slot<? GROUP BY host HAVING count(DISTINCT slot*?/3600)>=6", dev, (start - 86400) // SAME, start // SAME, SAME)}
        return hosts | {base(h) for h in hosts if who(base(h)) == who(h)}

    def begin_raid(self, dev, app):
        self.device(dev)
        app = " ".join(str(app).split())[:40]
        if not app:
            raise Refused("Напиши, какое приложение обыскиваем")
        if self.q("SELECT 1 FROM raid WHERE result IS NULL"):
            raise Refused("Один обыск уже идёт")
        self.poll()
        self.q("INSERT INTO raid(dev, app, start, end) VALUES(?,?,?,?)", dev, app, now(), now() + RAID)
        self.wake.set()

    def raids(self, dev):
        return [{"id": i, "app": app, "start": a, "end": b, "live": r is None, **(json.loads(r) if r else self.search(dev, a, now()))}
                for i, app, a, b, r in self.q("SELECT id, app, start, end, result FROM raid WHERE dev=? ORDER BY id DESC LIMIT 30", dev)]

    # ---- намордник
    def wanted(self):
        return [f"||{h}^$client='{ip}',important" for h, ip in self.q("SELECT host, ip FROM muzzle JOIN device ON device.id=dev WHERE ip IS NOT NULL ORDER BY muzzle.id")]

    def dirty(self):
        return set(self.wanted()) != {r for r, in self.q("SELECT text FROM rule")} - {MARK}

    def sync(self):
        """Привести свои правила в AdGuard к нужному виду. Чужие строки остаются как были, в том же порядке."""
        with self.guarded:
            want, ours = self.wanted(), {r for r, in self.q("SELECT text FROM rule")}
            have = self.guard.rules()
            new = [r for r in have if r not in ours and r != MARK] + ([MARK] + want if want else [])
            if new != have:
                for r in want:                      # запомнить до записи: оборвётся связь, правило всё равно найдётся и уберётся
                    self.q("INSERT OR IGNORE INTO rule VALUES(?)", r)
                self.guard.call("filtering/set_rules", {"rules": new})
                if self.guard.rules() != new:
                    raise Refused("AdGuard сохранил правила не так, как просили. Проверь «Пользовательские правила» в его панели")
            self.q("DELETE FROM rule")
            for r in want:
                self.q("INSERT INTO rule VALUES(?)", r)

    def muzzle(self, dev, host, hours):
        d = self.device(dev)
        if hours not in (0, 1, 24):
            raise Refused("Такого срока нет")
        if not d["ip"]:
            raise Refused("Вещи сейчас нет в сети, надеть не на кого")
        if not HOST.fullmatch(host) or not self.q("SELECT 1 FROM call WHERE dev=? AND (host=? OR host LIKE ?) LIMIT 1", dev, host, "%." + host):
            raise Refused("Эта вещь такой адрес не искала")
        self.q("INSERT INTO muzzle(dev, host, start, until) VALUES(?,?,?,?) ON CONFLICT DO UPDATE SET until=excluded.until", dev, host, now(), hours and now() + hours * 3600)
        try:
            self.sync()
            for _ in range(20):                     # AdGuard применяет правила не мгновенно
                seen = self.guard.call("filtering/check_host", name=host, client=d["ip"]) or {}
                if str(seen.get("reason", "")).startswith("Filtered"):
                    return {"ok": True}
                time.sleep(.5)
            raise Refused("AdGuard принял правило, но адрес всё равно открывается. Намордник снят")
        except Refused:
            self.q("DELETE FROM muzzle WHERE dev=? AND host=?", dev, host)
            try:
                self.sync()
            except Refused:
                pass                                # tick повторит: dirty() увидит лишнее правило
            raise

    def unmuzzle(self, mid):
        self.q("DELETE FROM muzzle WHERE id=?", mid)
        self.sync()

    def muzzles(self, dev):
        out = []
        for mid, host, start, until in self.q("SELECT id, host, start, until FROM muzzle WHERE dev=? ORDER BY id DESC", dev):
            tries, last = self.q("SELECT count(*), max(slot) FROM call WHERE dev=? AND blocked=? AND slot>=? AND (host=? OR host LIKE ?)", dev, MUZZLE, start // SAME, host, "%." + host)[0]
            owner, kind = who(host)
            out.append({"id": mid, "host": host, "owner": owner, "label": KINDS[kind], "start": start, "until": until, "tries": tries, "last": last and last * SAME})
        return out

    # ---- состояние
    def state(self):
        t, devices = now(), []
        for i, name_, kind, mac, ip, since in self.q("SELECT id, name, kind, mac, ip, since FROM device ORDER BY id"):
            rows = self.rows(i, midnight(t), t)
            last = self.q("SELECT max(minute)*60 FROM seen WHERE dev=?", i)[0][0]
            devices.append({"id": i, "name": name_, "kind": TYPES[kind], "live": bool(last and t - last < 200), "last": last, "since": since,
                            "calls": sum(r["n"] for r in rows), "bad": sum(r["n"] for r in rows if r["bad"])})
        macs = {m for m, in self.q("SELECT mac FROM device")}
        return {"now": t, "devices": devices, "trouble": self.trouble, "questions": self.QUESTIONS, "types": TYPES,
                "others": sorted((ip for ip, (mac, live) in self.net.items() if live and mac not in macs), key=lambda x: int(x.rsplit(".", 1)[1]))}

    def run(self):
        def collect():
            while True:
                try:
                    self.poll()
                    self.tick()
                    self.trouble = ""
                except Refused as e:
                    self.trouble = str(e)
                except Exception as e:              # сбор не должен умереть из-за одной странной записи
                    self.trouble = "Служба споткнулась, подробности в журнале"
                    print("сбор:", type(e).__name__, e, file=sys.stderr)
                self.wake.wait(FAST if self.q("SELECT 1 FROM raid WHERE result IS NULL") else POLL)
                self.wake.clear()

        def presence():
            while True:
                try:
                    self.look()
                except Refused as e:
                    self.trouble = str(e)
                except Exception as e:
                    print("сеть:", type(e).__name__, e, file=sys.stderr)
                time.sleep(PRESENCE - 9)
        self.net = self.around()
        for f in (collect, presence):
            threading.Thread(target=f, daemon=True).start()


def name(r):
    return f"{r['owner']} ({r['host']})" if r["owner"] else r["host"]


# ---------------------------------------------------------------- страница
class Page(BaseHTTPRequestHandler):
    app = None
    timeout = 30

    def allowed(self):
        # Только обращение по адресу или имени homebox: чужой сайт в браузере не прочитает журнал через подмену DNS.
        return re.fullmatch(r"(\d+\.\d+\.\d+\.\d+|localhost|homebox(\.[\w.-]+)?)(:\d+)?", self.headers.get("Host", ""))

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        here = Path(__file__).parent
        if u.path == "/":
            return self.reply((here / "page.html").read_bytes(), "text/html; charset=utf-8")
        if (m := re.fullmatch(r"/fonts/([\w-]+\.woff2)", u.path)) and (here / "fonts" / m[1]).exists():
            return self.reply((here / "fonts" / m[1]).read_bytes(), "font/woff2")
        a = self.app
        self.answer({"/api/state": a.state, "/api/ask": lambda: a.ask(int(q["dev"]), q.get("q", ""), q.get("word", "")), "/api/trials": lambda: a.trials(int(q["dev"])),
                     "/api/raids": lambda: a.raids(int(q["dev"])), "/api/muzzles": lambda: a.muzzles(int(q["dev"]))}.get(u.path))

    def do_POST(self):
        # Свой заголовок чужая страница без разрешения сервера послать не может.
        if not self.allowed() or self.headers.get("X-Dopros") != "1":
            return self.send_error(403)
        a = self.app
        try:
            size = int(self.headers.get("Content-Length", 0))
            b = json.loads(self.rfile.read(size)) if 0 < size < 4096 else {}
            if not isinstance(b, dict):
                raise ValueError
        except ValueError:
            return self.send_error(400)
        self.answer({"/api/device": lambda: a.add(b["ip"], b["name"], b["kind"]), "/api/forget": lambda: a.forget(int(b["dev"])),
                     "/api/trial": lambda: a.begin_trial(int(b["dev"]), b.get("claim", ""), b["minutes"]), "/api/trial/stop": lambda: a.stop_trial(int(b["id"])),
                     "/api/raid": lambda: a.begin_raid(int(b["dev"]), b["app"]), "/api/muzzle": lambda: a.muzzle(int(b["dev"]), str(b["host"]), b["hours"]),
                     "/api/unmuzzle": lambda: a.unmuzzle(int(b["id"]))}.get(self.path))

    def answer(self, f):
        if not f:
            return self.send_error(404)
        try:
            body, code = f(), 200
        except Refused as e:
            body, code = {"error": str(e)}, 409
        except (ValueError, KeyError, TypeError):
            return self.send_error(400)
        self.reply(json.dumps(body if body is not None else {"ok": True}, ensure_ascii=False).encode(), "application/json; charset=utf-8", code)

    def reply(self, body, kind, code=200):
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                     ("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def login():
    conf = {"url": os.environ.get("ADGUARD_URL", "http://127.0.0.1:8080"), "user": input("Логин AdGuard: ").strip(), "password": getpass.getpass("Пароль AdGuard (не виден): ")}
    try:
        AdGuard().call("status", conf=conf)
    except Refused as e:
        sys.exit("Не подошло: " + ("неверный логин или пароль" if "пароль" in str(e) else str(e)))
    CONF.parent.mkdir(parents=True, exist_ok=True)
    CONF.unlink(missing_ok=True)
    with open(os.open(CONF, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(conf, f)
    print("Вход сохранён в", CONF)


def main():
    if sys.argv[1:] == ["login"]:
        return login()
    app = Dopros()
    if sys.argv[1:] == ["off"]:                     # снять все намордники, перед удалением службы
        app.q("DELETE FROM muzzle")
        try:
            app.sync()
        except Refused as e:
            sys.exit(str(e))
        return print("Намордники сняты")
    Page.app = app
    app.run()
    ThreadingHTTPServer(("0.0.0.0", PORT), Page).serve_forever()


if __name__ == "__main__":
    main()
