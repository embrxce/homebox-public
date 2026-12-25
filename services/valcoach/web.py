"""Страница тренера: http://<homebox>:8099, для экрана на стене есть /api/display.

Данные считает этот файл, рисует page.html. Шрифты лежат рядом, портреты агентов и карты
сервер один раз скачивает с media.valorant-api.com и дальше отдаёт из своего кэша.
"""
import json, os, re, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import valcoach as v

HERE = Path(__file__).parent
ART = os.environ.get("VALCOACH_ART", "https://media.valorant-api.com")
FX_PATH = re.compile(r"/fx/([a-z]+)\.(mp4|mp3|json)")
ART_PATH = re.compile(r"/art/((?:agents/[0-9a-f-]{36}/(?:fullportrait|displayicon))|(?:maps/[0-9a-f-]{36}/splash))\.png")
FONT_PATH = re.compile(r"/fonts/((?:sofia-sans|sofia-sans-extra-condensed)-(?:latin|cyrillic)\.woff2)")
QUEUES = [("competitive", "Рейтинг"), ("unrated", "Без рейтинга"), ("all", "Все режимы")]
SHOWN = 60                 # столько матчей страница получает целиком, остальные строкой, подробности по клику


def table(items):
    return [dict(name=str(k), n=n, win=round(w)) for k, n, w in items]


def board(p, ref):
    """Таблица матча: все игроки с той же оценкой, лучшие сверху."""
    ps = [dict(x, me=i == 0) for i, x in enumerate([p["me"], *p["others"]])]
    keys = ("name", "agent", "ally", "me", "k", "d", "a", "hs", "tap", "fk", "fd", "adr", "kast")
    return sorted((dict({k: x[k] for k in keys}, score=v.score(x, ref)["total"]) for x in ps), key=lambda x: -x["score"])


def one(m, net, ref):
    s, p = m["score"], m["perf"]
    return dict(id=m["match_id"], queue=m["queue"], when=f"{v.local(m['started']):%d.%m %H:%M}", day=f"{v.local(m['started']):%d.%m.%Y}", map=m["map"], agent=m["agent"], result=m["result"], won=m["won"], lost=m["lost"],
                k=m["kills"], d=m["deaths"], a=m["assists"], adr=m["me"]["adr"], hs=m["me"].get("hs"), tap=m["me"].get("tap"), kast=m["me"]["kast"],
                rr=m["change"], elo=m["elo"], tier=m["tier"], tier_rr=m["rr"], ping=net and net["ping"], bad=net and net["bad"],
                score=s, hk=p and p["me"].get("hk"), fk=p and p["me"]["fk"], fd=p and p["me"]["fd"], clutch=p and p["me"]["clutch"], rounds=p and p["rounds"],
                agent_id=p and p["agent_id"], map_id=p and p["map_id"], n=p and p["me"]["n"], place=p and v.places(p["me"], ref), board=p and board(p, ref))


def brief(m):
    return dict(id=m["match_id"], lite=1, day=f"{v.local(m['started']):%d.%m.%Y}", map=m["map"], agent=m["agent"], result=m["result"], won=m["won"], lost=m["lost"], score=dict(total=m["score"]["total"]),
                hs=m["me"].get("hs"), tap=m["me"].get("tap"), k=m["kills"], d=m["deaths"], fd=m["perf"]["me"]["fd"], hk=m["perf"]["me"].get("hk"))


def match(c, mid):
    m = next((m for m in v.rows(c, "all") if m["match_id"] == mid), None)
    return m and one(m, None, v.reference(c))


def aim(c):
    """KovaaK's для вкладки «Тренировка»: сценарии и дни, когда было хотя бы три попытки."""
    runs, days = v.aim_progress(c), {}
    for x in runs.values():
        for r in x:
            d = f"{v.local(r['at']):%d.%m.%Y}"
            days[d] = days.get(d, 0) + 1
    return dict(days=[d for d, n in days.items() if n >= 3], last=max((r["at"] for x in runs.values() for r in x), default=None) and f"{v.local(max(r['at'] for x in runs.values() for r in x)):%d.%m.%Y}",
                runs={k: [dict(day=f"{v.local(r['at']):%d.%m.%Y}", first=r["first"], acc=r["acc"], score=round(r["score"], 1)) for r in x[-60:]] for k, x in runs.items() if len(x) >= 3}, total=sum(map(len, runs.values())))


def data(c, queue):
    ms = v.rows(c, queue)
    now, sync = int(time.time()), v.kv(c, "synced")
    out = dict(queue=queue, queues=QUEUES, synced=f"{v.local(int(sync)):%d.%m %H:%M}" if sync else None, weights=v.WEIGHTS, min=v.MIN_MATCHES, matches=[])
    if not ms:
        return out
    last, idx = ms[:v.WINDOW], v.ping_index()
    nets = {m["match_id"]: v.net(m, idx) for m in ms}
    known = [m for m in ms if nets[m["match_id"]]]
    cur = next((m for m in ms if m["tier"]), None)
    cmp_ = [dict(key=x["key"], name=x["name"], unit=x["unit"], me=x["me"], lobby=x["lobby"],
                 verdict="мало матчей" if x["n"] < v.MIN_MATCHES else "отстаёшь" if x["t"] < -1.6 else "лучше лобби" if x["t"] > 1.6 else "как у всех") for x in v.compare(last)]
    top, of, since = v.best_games(c)
    ref = v.reference(c)
    who = next((m["perf"]["me"] for m in ms if m["perf"]), {})
    newest = next((m for m in (ms if queue == "all" else v.rows(c, "all", 5)) if m["perf"]), ms[0])
    out["last"] = dict(agent=newest["agent"], agent_id=newest["perf"] and newest["perf"]["agent_id"])   # тема страницы: последний агент в любом режиме
    out["aim"] = aim(c)
    out["flicks"], adv = v.flick_view(c), json.loads(v.kv(c, "advice") or "null")
    if out["flicks"]:
        out["flicks"]["line"] = [dict(x, day=f"{v.local(x.pop('at')):%d.%m.%Y}") for x in out["flicks"]["line"]]
    out["duels"] = v.duel_view(c)
    if out["duels"]:
        out["duels"]["line"] = [dict(x, day=f"{v.local(x.pop('at')):%d.%m.%Y}") for x in out["duels"]["line"]]
    out["advice"] = adv and dict(adv, at=f"{v.local(adv['at']):%d.%m.%Y}")
    out["player"] = dict(name=who.get("name"), tag=who.get("tag"))
    out.update(matches=[one(m, nets[m["match_id"]], ref) for m in ms[:SHOWN]], older=[brief(m) for m in ms[SHOWN:] if m["score"]], total=len(ms), window=len(last), goal=v.goal(c, now), rank=cur and dict(tier=cur["tier"], rr=cur["rr"]),
               contact=v.contact(last), clutches=v.clutches(ms), guns=[g for g in v.aim_by_gun(last) if g[1] >= 5], compare=cmp_, ref=dict(avg=ref.get("avg")), best=dict(games=[one(m, None, ref) for m in top], of=of, since=f"{v.local(since):%d.%m.%Y}") if top else None,
               maps=table(v.groups(ms, lambda m: m["map"])), agents=table(v.groups(ms, lambda m: m["agent"]))[:8], hours=table(v.groups(ms, v.daypart)),
               net=table(v.groups(known, lambda m: "с потерями" if nets[m["match_id"]]["lag"] else "ровный")))
    return out


def page(c, queue, demo=""):
    blob = json.dumps(dict(data(c, queue), demo=demo), ensure_ascii=False).replace("<", "\\u003c")
    return (HERE / "page.html").read_text().replace("/*DATA*/null", blob)


def art(rel):
    """Картинка из кэша, а в первый раз с media.valorant-api.com."""
    f = v.HOME / "art" / (rel.replace("/", "_") + ".png")
    if not f.exists():
        req = urllib.request.Request(f"{ART}/{rel}.png", headers={"User-Agent": "valcoach/1.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            b = r.read(8_000_000)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(f".{time.monotonic_ns()}")
        tmp.write_bytes(b)
        tmp.replace(f)
    return f.read_bytes()


def display(c):
    ms = v.rows(c, limit=v.WINDOW)
    cur = next((m for m in ms if m["tier"]), None)
    g = v.goal(c, int(time.time()))
    return dict(rank=cur and cur["tier"], rr=cur and cur["rr"], last_change=cur and cur["change"], last_map=ms[0]["map"] if ms else None,
                winrate=round(v.winrate(ms)) if ms else None,
                score=round(sum(s) / len(s)) if (s := [m["score"]["total"] for m in ms if m["score"]]) else None, last_score=ms[0]["score"] and ms[0]["score"]["total"] if ms else None,
                hs=ms and v.mean(ms, "hs") or None, tap=ms and v.mean(ms, "tap") or None, goal=g and dict(name=g["name"], now=g["now"], target=g["target"]))


class H(BaseHTTPRequestHandler):
    def reply(self, body, kind, cache="no-store"):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        forever = "public, max-age=2592000"
        if x := FONT_PATH.fullmatch(u.path):
            return self.reply((HERE / "fonts" / x[1]).read_bytes(), "font/woff2", forever)
        if u.path == "/fx.js":
            return self.reply((HERE / "fx.js").read_bytes(), "text/javascript; charset=utf-8", "no-cache")
        if x := FX_PATH.fullmatch(u.path):
            f = HERE / "fx" / f"{x[1]}.{x[2]}"
            kind = {"mp4": "video/mp4", "mp3": "audio/mpeg", "json": "application/json"}[x[2]]
            return self.reply(f.read_bytes(), kind, "public, max-age=3600") if f.exists() else self.send_error(404)
        if x := ART_PATH.fullmatch(u.path):
            try:
                return self.reply(art(x[1]), "image/png", forever)
            except OSError:
                return self.send_error(404)
        if u.path not in ("/", "/api/display", "/api/match"):
            return self.send_error(404)
        c = v.db()
        try:
            if u.path == "/":
                q = parse_qs(u.query).get("q", ["competitive"])[0]
                out, kind = page(c, q if q in dict(QUEUES) else "competitive"), "text/html"
            elif u.path == "/api/match":
                m = match(c, parse_qs(u.query).get("id", [""])[0])
                if not m:
                    return self.send_error(404)
                out, kind = json.dumps(m, ensure_ascii=False), "application/json"
            else:
                out, kind = json.dumps(display(c), ensure_ascii=False), "application/json"
        finally:
            c.close()
        self.reply(out.encode(), kind + "; charset=utf-8")

    def log_message(self, *a):
        pass


def serve(port=8099):
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
