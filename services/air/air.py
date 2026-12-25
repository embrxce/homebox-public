#!/usr/bin/env python3
"""Чем ты дышишь: пыль PM2.5 за окном и в комнате, когда открыть окно. И «тряхнуло или показалось».

За окном: замеры датчиков sensor.community рядом, а если их нет, прогноз CAMS через Open-Meteo.
В комнате: числа с экрана очистителя. Их раз в 10 минут читает камера homebox (eye.py), а ещё можно прислать боту («окно 35»).
Землетрясения спрашиваются у EMSC и USGS, только когда об этом спросили.
Страница и API на :8108. История лежит в VictoriaMetrics, своей базы нет.
"""
import collections, datetime as dt, http.client, json, math, os, re, statistics, sys, threading, time
import urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import eye

PORT = 8108
LAT, LON = 43.24, 76.89                 # ПРИМЕР. Впиши центр своего города, а не адрес дома: эти числа уходят на чужие серверы
NEAR = 15                               # км, дальше датчик уже про другой воздух
TZ = None                               # часовой пояс сервера
VM = os.environ.get("VM_URL", "http://127.0.0.1:8428")
METEO = os.environ.get("METEO_URL", "https://air-quality-api.open-meteo.com")
SENSORS = os.environ.get("SENSORS_URL", "https://data.sensor.community")
EMSC = os.environ.get("EMSC_URL", "https://www.seismicportal.eu")
USGS = os.environ.get("USGS_URL", "https://earthquake.usgs.gov")
AGENT = "homebox-air/1.0"
GOOD, FAIR, BAD, AWFUL = 15, 35, 55, 125        # мкг/м³. 15: суточная норма ВОЗ; 35, 55, 125: границы индекса EPA
ROOM_TTL = 3 * 3600                     # число с экрана старше трёх часов уже ничего не говорит


def get(url, timeout=20):
    """JSON или None, если сервер ответил пустотой (так EMSC говорит «ничего не было»)."""
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read(8_000_000)
    return json.loads(body) if body.strip() else None


def km(lat, lon):
    a, b = math.radians(LAT), math.radians(lat)
    h = math.sin((b - a) / 2) ** 2 + math.cos(a) * math.cos(b) * math.sin(math.radians(lon - LON) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def clock(ts):
    return f"{dt.datetime.fromtimestamp(ts, TZ):%H:%M}"


# ---------- воздух ----------
def forecast():
    """[(время, PM2.5)] по часам: сутки назад и двое вперёд."""
    q = urllib.parse.urlencode({"latitude": LAT, "longitude": LON, "hourly": "pm2_5", "past_days": 1, "forecast_days": 3, "timeformat": "unixtime"})
    h = get(f"{METEO}/v1/air-quality?{q}")["hourly"]
    return [(t, float(v)) for t, v in zip(h["time"], h["pm2_5"]) if v is not None]


def sensors():
    """Середина по уличным датчикам рядом: (PM2.5, сколько датчиков, км до ближнего) или None."""
    seen = collections.defaultdict(list)
    for x in get(f"{SENSORS}/airrohr/v1/filter/area={LAT},{LON},{NEAR}") or []:
        place = x.get("location") or {}
        if place.get("indoor"):
            continue
        for v in x.get("sensordatavalues") or []:
            try:
                value, far = float(v["value"]), km(float(place["latitude"]), float(place["longitude"]))
            except (KeyError, TypeError, ValueError):
                continue
            if v.get("value_type") == "P2" and 0 < value < 900:      # 999,9 это зашкаливший датчик
                seen[x["sensor"]["id"]].append((value, far))
    if not seen:
        return None
    return (statistics.median(statistics.median(v for v, _ in s) for s in seen.values()), len(seen), min(s[0][1] for s in seen.values()))


def level(pm):
    return "чисто" if pm <= GOOD else "терпимо" if pm <= FAIR else "грязно" if pm <= BAD else "очень грязно" if pm <= AWFUL else "опасно"


def better(now, ahead):
    """Когда станет лучше: ('until', час) первые два чистых часа подряд, ('least', час, PM) просто лучший час, None."""
    for (t, a), (_, b) in zip(ahead, ahead[1:]):
        if a <= FAIR and b <= FAIR:
            return "until", t
    t, pm = min(ahead, key=lambda x: x[1], default=(0, now))
    return ("least", t, pm) if pm <= 0.7 * now else None


def advice(now, ahead, room=None):
    """(вывод, пояснение). now: PM2.5 за окном, ahead: ближайшие часы, room: PM2.5 в комнате."""
    if now <= GOOD:
        return "Открывай окно", "На улице чисто."
    if room and now < 0.8 * room:
        return "Открывай окно", "На улице чище, чем в комнате." + ("" if now <= FAIR else " Но и там грязно, поэтому потом закрой, и пусть работает очиститель.")
    if now <= FAIR:
        return "Можно ненадолго", "Воздух терпимый: проветри минут 15 и закрой."
    when = better(now, ahead)
    if when and when[0] == "until":
        return f"Не открывай до {clock(when[1])}", "Потом станет терпимо. А пока пусть работает очиститель."
    if when:
        return "Не открывай", f"Меньше всего пыли будет около {clock(when[1])}, примерно {when[2]:.0f}. А пока пусть работает очиститель."
    return "Не открывай", "За сутки заметно лучше не станет. Пусть работает очиститель."


class Air:
    def __init__(self):
        self.hours, self.hours_at, self.near, self.near_at, self.room = [], 0, None, 0, None

    def refresh(self, now=None):
        """Прогноз раз в час, датчики раз в 10 минут. Источник упал: живём на прошлых данных, пока они не устарели."""
        now = now or time.time()
        if now - self.hours_at > 3600:
            try:
                self.hours, self.hours_at = forecast(), now
            except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as e:
                print("прогноз:", type(e).__name__, file=sys.stderr, flush=True)
        try:
            if got := sensors():        # датчик шлёт числа с перерывами, до часа верим последнему
                self.near, self.near_at = got, now
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as e:
            print("датчики:", type(e).__name__, file=sys.stderr, flush=True)
        s = self.street(now)
        if s:
            self.save("street", s["pm"], now)

    def street(self, now):
        model = [v for t, v in self.hours if t <= now < t + 3600]
        if self.near and now - self.near_at < 3600:
            pm, n, far = self.near
            return {"pm": round(pm, 1), "kind": "sensors", "count": n, "km": round(far, 1), "model": model[0] if model else None}
        return {"pm": model[0], "kind": "model", "model": model[0]} if model else None

    def ahead(self, now):
        """Прогноз на сутки, подтянутый к тому, что датчики показывают сейчас."""
        s = self.street(now)
        k = min(4, max(0.25, s["pm"] / s["model"])) if s and s["model"] else 1
        return [(t, round(v * k, 1)) for t, v in self.hours if now < t <= now + 86400]

    def set_room(self, pm, now=None, temp=None, hum=None, seen=False):
        """seen: число прочитала камера, а не ввёл человек."""
        now = now or time.time()
        self.room = {"pm": pm, "at": int(now), "temp": temp, "hum": hum, "seen": seen}
        self.save("room", pm, now)
        for name, v in (("air_temp", temp), ("air_humidity", hum)):
            if v is not None:
                self.save("room", v, now, name)

    def glance(self):
        """Посмотреть камерой на экран очистителя. Не разобрал: молчим, старое число само устареет."""
        try:
            got = eye.look()
        except OSError as e:
            return print("камера:", type(e).__name__, file=sys.stderr, flush=True)
        if got:
            self.set_room(got["pm"], temp=got["temp"], hum=got["hum"], seen=True)
        return got

    def state(self, now=None):
        now = now or time.time()
        s, ahead = self.street(now), self.ahead(now)
        room = self.room if self.room and now - self.room["at"] < ROOM_TTL else None
        if not s:
            return {"ok": False, "title": "Не знаю", "why": "Источники данных о воздухе сейчас не отвечают.", "room": room, "ahead": []}
        title, why = advice(s["pm"], ahead, room and room["pm"])
        return {"ok": True, "title": title, "why": why, "street": s | {"level": level(s["pm"])}, "ahead": ahead,
                "room": room and room | {"level": level(room["pm"])}, "now": int(now)}

    def text(self, now=None):
        d = self.state(now)
        if not d["ok"]:
            return f"🤷 {d['title']}. {d['why']}"
        s, r = d["street"], d["room"]
        out = [f"{'🟢' if d['title'].startswith('Откр') else '🟡' if d['title'].startswith('Можно') else '🔴'} {d['title']}", d["why"], "",
               f"За окном: {s['pm']:.0f}, {s['level']}"]
        out.append(f"В комнате: {r['pm']:.0f}, {r['level']} (в {clock(r['at'])})" + "".join(f", {r[k]:.0f} {u}" for k, u in (("temp", "°C"), ("hum", "% влажности")) if r[k] is not None) if r else "В комнате: не знаю. Пришли число с очистителя, например: окно 12")
        return "\n".join(out + ["", source(s)])

    def save(self, place, value, now, name="air_pm25"):
        """История нужна только графику, без неё всё работает."""
        body = f'{name}{{place="{place}"}} {value} {int(now * 1000)}\n'.encode()
        try:
            urllib.request.urlopen(urllib.request.Request(f"{VM}/api/v1/import/prometheus", data=body), timeout=5).close()
        except (OSError, http.client.HTTPException) as e:
            print("история:", type(e).__name__, file=sys.stderr, flush=True)

    def history(self, now=None):
        now = now or time.time()
        out = {"street": [], "room": []}
        try:
            q = urllib.parse.urlencode({"match[]": "air_pm25", "start": int(now - 86400), "end": int(now)})
            with urllib.request.urlopen(f"{VM}/api/v1/export?{q}", timeout=5) as r:
                for line in r:
                    d = json.loads(line)
                    out.setdefault(d["metric"]["place"], []).extend([t // 1000, v] for t, v in zip(d["timestamps"], d["values"]))
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            pass
        return {k: sorted(v) for k, v in out.items()}


def source(s):
    if s["kind"] == "model":
        return "Это прогноз по городу, а не замер: датчиков рядом сейчас нет."
    return f"Замер: датчиков рядом {s['count']}, ближний в {s['km']:.0f} км от центра."


# ---------- землетрясения ----------
WINDS = ["севере", "северо-востоке", "востоке", "юго-востоке", "юге", "юго-западе", "западе", "северо-западе"]


def shaking(mag, far, depth):
    """Сила в баллах у тебя в городе по уравнению Шебалина со средними коэффициентами. Грубо, плюс-минус балл."""
    return 1.5 * mag - 3.5 * math.log10(max(1, math.hypot(far, depth))) + 3


def quakes(since):
    """События за время с since вокруг твоего города из обеих баз. OSError, если не ответила ни одна."""
    start = f"{dt.datetime.fromtimestamp(since, dt.timezone.utc):%Y-%m-%dT%H:%M:%S}"
    urls = (f"{EMSC}/fdsnws/event/1/query?format=json&lat={LAT}&lon={LON}&maxradius=15&start={start}&limit=200",
            f"{USGS}/fdsnws/event/1/query?format=geojson&latitude={LAT}&longitude={LON}&maxradiuskm=1650&starttime={start}&limit=200")
    out, failed = [], 0
    for url in urls:
        try:
            for f in (get(url) or {}).get("features") or []:
                p, (lon, lat, depth) = f["properties"], f["geometry"]["coordinates"][:3]
                if p.get("mag") is None:
                    continue
                t = p["time"] / 1000 if isinstance(p["time"], (int, float)) else dt.datetime.fromisoformat(p["time"].replace("Z", "+00:00")).timestamp()
                far, depth = km(lat, lon), abs(depth or 10)          # EMSC пишет глубину со знаком минус
                y = math.sin(math.radians(lon - LON)) * math.cos(math.radians(lat))
                x = math.cos(math.radians(LAT)) * math.sin(math.radians(lat)) - math.sin(math.radians(LAT)) * math.cos(math.radians(lat)) * math.cos(math.radians(lon - LON))
                out.append({"mag": float(p["mag"]), "at": int(t), "km": round(far), "side": WINDS[round(math.degrees(math.atan2(y, x)) / 45) % 8],
                            "felt": round(shaking(float(p["mag"]), far, depth), 1)})
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException) as e:
            failed += 1
            print("землетрясения:", type(e).__name__, file=sys.stderr, flush=True)
    if failed == len(urls):
        raise OSError("обе базы молчат")
    return out


def shook(now=None, window=1800):
    """Ответ на «тряхнуло?» за последние полчаса."""
    now = now or time.time()
    try:
        got = quakes(now - window)
    except OSError:
        return {"found": None, "text": "Базы землетрясений сейчас не отвечают, проверить не могу."}
    if not got:
        return {"found": False, "text": "В базах за последние полчаса ничего нет. Свежий толчок появляется там через несколько минут."}
    q = max(got, key=lambda x: x["felt"])
    where = f"магнитуда {q['mag']:.1f}, {q['km']} км от города на {q['side']}, в {clock(q['at'])}"
    if q["felt"] >= 2.5:
        return {"found": True, "text": f"Да, тряхнуло: {where}. Здесь примерно {q['felt']:.0f} балла." if q["felt"] < 4.5 else
                f"Да, тряхнуло сильно: {where}. Здесь примерно {q['felt']:.0f} баллов."}
    return {"found": False, "text": f"Скорее показалось. Ближайшее по силе: {where}, здесь такое обычно не чувствуют."}


# ---------- страница ----------
class Page(BaseHTTPRequestHandler):
    air = None

    def allowed(self):
        # Только обращение по адресу или имени homebox: чужой сайт в браузере не подменит DNS и не прочитает ответ.
        return re.fullmatch(r"(\d+\.\d+\.\d+\.\d+|localhost|homebox(\.[\w.-]+)?)(:\d+)?", self.headers.get("Host", ""))

    def do_GET(self):
        if not self.allowed():
            return self.send_error(403)
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            return self.reply((Path(__file__).parent / "page.html").read_bytes(), "text/html")
        if m := re.fullmatch(r"/fonts/([\w-]+\.woff2)", path):
            font = Path(__file__).parent / "fonts" / m[1]
            return self.reply(font.read_bytes(), "font/woff2") if font.exists() else self.send_error(404)
        if path == "/api/air":
            return self.reply(self.air.state() | {"text": self.air.text(), "history": self.air.history()})
        if path == "/api/shook":
            return self.reply(shook())
        return self.send_error(404)

    def do_POST(self):
        # application/json чужая страница без разрешения отправить не может, поэтому подделать число из браузера нельзя.
        if not self.allowed() or self.headers.get("Content-Type") != "application/json" or self.path != "/api/room":
            return self.send_error(403)
        try:
            pm = json.loads(self.rfile.read(min(200, int(self.headers.get("Content-Length", 0)))))["pm"]
        except (ValueError, KeyError, TypeError):
            return self.send_error(400)
        if type(pm) not in (int, float) or not 0 <= pm <= 999:
            return self.send_error(400)
        self.air.set_room(pm)
        return self.reply(self.air.state() | {"text": self.air.text()})

    def reply(self, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", kind if kind.startswith("font") else kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=86400" if kind.startswith("font") else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def watch(air):
    while True:
        try:
            air.refresh()
        except Exception as e:
            print("обновление:", type(e).__name__, file=sys.stderr, flush=True)
        if eye.CAMERA:
            try:
                air.glance()
            except Exception as e:
                print("глаз:", type(e).__name__, file=sys.stderr, flush=True)
        time.sleep(600)


def main():
    if sys.argv[1:] == ["check"]:       # одним запуском: что отвечают источники прямо сейчас
        a = Air()
        a.save = lambda *x: None
        a.refresh()
        return print(a.text(), "", shook(window=86400)["text"], sep="\n")
    if sys.argv[1:] == ["look"]:        # что глаз видит на экране очистителя прямо сейчас
        return print(eye.look())
    air = Page.air = Air()
    threading.Thread(target=watch, args=(air,), daemon=True).start()
    return ThreadingHTTPServer(("0.0.0.0", PORT), Page).serve_forever()


if __name__ == "__main__":
    main()
