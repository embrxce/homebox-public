#!/usr/bin/env python3
"""valcoach: личный тренер по Valorant на homebox.

Складывает матчи в свою SQLite, сравнивает тебя с остальными игроками в твоих же матчах,
ставит цель на неделю и присылает разбор, когда ты наигрался. Только стандартная библиотека.

  valcoach setup   ввести Riot ID и ключ API (спрашивает в терминале)
  valcoach sync    забрать новые матчи (запускает таймер)
  valcoach focus aim   цель недели всегда про хедшоты (auto: самое слабое место)
  valcoach backfill   догрузить старые матчи, сколько отдаст API
  valcoach review  показать разбор последней сессии, никуда не отправляя
  valcoach report  цифры за неделю для разбора: матчи и KovaaK's
  valcoach advice  записать совет на страницу: заголовок первой строкой, дальше текст (stdin)
  valcoach web     страница на порту 8099
"""
import bisect, csv, getpass, gzip, json, math, os, re, sqlite3, statistics, subprocess, sys, time, zlib
import urllib.error, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import flicks
import replays

HOME = Path(os.environ.get("VALCOACH_HOME", Path.home() / ".local/share/valcoach"))
CONF = Path(os.environ.get("VALCOACH_CONF", Path.home() / ".config/valcoach/config.json"))
API = os.environ.get("VALCOACH_API", "https://api.henrikdev.xyz")
PINGLOG = os.environ.get("VALCOACH_PINGLOG", "/var/log/pinglog.log")
NOTIFY = os.environ.get("VALCOACH_NOTIFY", "/usr/local/bin/notify")
TZ = None  # часовой пояс сервера
REPLAYS = Path(os.environ.get("VALCOACH_REPLAYS", Path.home() / "vrf/csv"))   # разобранные повторы Valorant, папка на матч
KOVAAK = Path(os.environ.get("VALCOACH_KOVAAK", "/srv/backup/pc/KovaaK"))   # сюда ПК складывает результаты KovaaK's
PING_HOST = "8.8.8.8"
SESSION_GAP = 90 * 60      # перерыв длиннее этого начинает новую сессию
REVIEW_AFTER = 40 * 60     # столько тишины после матча, и сессия считается законченной
TRADE_MS = 5000            # за столько тиммейт должен отомстить, чтобы смерть считалась размененной
WINDOW = 20                # на стольких матчах строятся выводы
MIN_MATCHES = 8            # меньше этого выводов не делаем
PARSER = 7                 # поднять, когда меняются метрики: старые матчи пересчитаются из raw
SCALE_V = 6                # поднять, когда меняется сама оценка: шкала пересчитается, и старые оценки сдвинутся
AIM = ("tap", "hs")
SHOTGUNS = {"Judge", "Bucky", "Shorty"}
# Оружие Chamber API отдаёт без имени. Overdrive у Neon (95336ae4) тоже, но это луч, а не пули.
NAMELESS = {"856d9a7e-4b06-dc37-15dc-9d809c37cb90": "Headhunter", "39099fb5-4293-def4-1e09-2e9080ce7456": "Tour De Force"}

# Своя оценка матча, шкала абсолютная: 1000 это пик игры вообще, а не победа над лобби. Ноль и пик заданы числами
# и не зависят ни от тебя, ни от соперников. Пик по убийствам: рекорд VCT, PatMen 32/5 за 16 раундов при KAST 100%.
# Убийства делятся на корень из раундов: длинный матч стоит дороже короткого, но не пропорционально.
WEIGHTS = {"pm": 42, "hs": 20, "vol": 18, "tap": 10, "kast": 10}
SCALE = {"pm": (-1.5, 6.75), "vol": (2, 8), "hs": (15, 50), "tap": (20, 70), "kast": (60, 100)}   # (ноль, пик)
SHRINK = {"hs": ("hits", 25, 25), "tap": ("gk", 6, 35)}   # процент на малом числе попаданий тянется к обычному
FD_COST = 1.5              # первая смерть стоит дороже, чем даёт первое убийство
FC_POWER = 2               # первый контакт умножает шансы, поэтому сам по себе до 1000 не доводит
CLUTCH_STEP = .02          # выигранный 1 на 1 это два процента пути до пика
FULL = 13                  # в матче короче 13 раундов оценка тает: 8/1 за 4 раунда ещё ничего не доказывает
CAP = 400                  # умирал чаще, чем убивал: выше не бывает
REF_MATCHES = 30           # после стольких матчей шкала замораживается, чтобы старые оценки не плыли
GRADES = (("S", 700), ("A", 500), ("B", 330), ("C", 170))

# код: (название, больше ли лучше, единица, совет)
METRICS = {
    "kast": ("Полезные раунды (KAST)", True, "%", "Раунд полезен, если ты убил, помог, выжил или тебя разменяли. Играй ближе к тиммейту и не оставайся один без размена."),
    "adr": ("Урон за раунд", True, "", "Стреляй чаще с командой и добивай урон способностями, а не жди идеального момента."),
    "hs": ("Попадания в голову", True, "%", "10 минут на стрельбище перед каткой и прицел на уровне головы, когда выходишь из-за угла."),
    "tap": ("Убийства одной пулей в голову", True, "%", "Остановись, наведи на голову, дай один-два патрона и снова сместись. Не зажимай, если первый патрон ушёл мимо."),
    "fd": ("Смерть первым в раунде", False, "%", "Не выходи первым без флешки или инфы. Первые 20 секунд раунда просто останься жив."),
    "traded": ("Размененные смерти", True, "%", "Перед дракой посмотри, где тиммейт. Если он не успеет отомстить за 5 секунд, подожди."),
}


# ---------- база ----------
def db():
    HOME.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(HOME / "valcoach.db", timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript("""
    CREATE TABLE IF NOT EXISTS raw(match_id TEXT PRIMARY KEY, body BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS matches(
      match_id TEXT PRIMARY KEY, started INTEGER NOT NULL, ended INTEGER NOT NULL, queue TEXT, map TEXT, agent TEXT,
      result TEXT, won INTEGER, lost INTEGER, kills INTEGER, deaths INTEGER, assists INTEGER, party INTEGER,
      me TEXT NOT NULL, lobby TEXT NOT NULL, aim TEXT NOT NULL DEFAULT '{}', perf TEXT NOT NULL DEFAULT '{}');
    CREATE INDEX IF NOT EXISTS matches_started ON matches(started);
    CREATE TABLE IF NOT EXISTS mmr(match_id TEXT PRIMARY KEY, at INTEGER, tier TEXT, rr INTEGER, change INTEGER, elo INTEGER);
    CREATE TABLE IF NOT EXISTS goals(week TEXT PRIMARY KEY, metric TEXT, base REAL, target REAL);
    CREATE TABLE IF NOT EXISTS aim_runs(file TEXT PRIMARY KEY, at INTEGER NOT NULL, scenario TEXT NOT NULL, score REAL, acc REAL, first REAL, shots INTEGER, sens TEXT);
    CREATE TABLE IF NOT EXISTS flicks(file TEXT PRIMARY KEY, at INTEGER NOT NULL, scenario TEXT NOT NULL, data TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS duels(match_id TEXT PRIMARY KEY, at INTEGER NOT NULL, map TEXT, agent TEXT, data TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
    """)
    have = {r["name"] for r in c.execute("PRAGMA table_info(matches)")}
    for col in {"aim", "perf"} - have:
        c.execute(f"ALTER TABLE matches ADD COLUMN {col} TEXT NOT NULL DEFAULT '{{}}'")
    return c


def reparse(c, puuid):
    if kv(c, "parser") == str(PARSER):
        return
    for r in c.execute("SELECT match_id, body FROM raw").fetchall():
        try:
            save(c, parse(json.loads(gzip.decompress(r["body"])), puuid))
        except (KeyError, StopIteration, TypeError) as e:
            print(f"матч {r['match_id']} не пересчитан: {e!r}", file=sys.stderr)
    kv(c, "parser", PARSER)
    c.commit()


def kv(c, k, v=None):
    if v is None:
        r = c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return r["v"] if r else None
    c.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (k, str(v)))


# ---------- API ----------
class ApiError(Exception):
    pass


def api(path, key, tries=4, **params):
    url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
    for n in range(tries):
        try:
            req = urllib.request.Request(url, headers={"Authorization": key, "User-Agent": "valcoach/1.0"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.load(r)["data"]
        except urllib.error.HTTPError as e:
            if e.code == 429 or e.code >= 500:
                wait = e.headers.get("Retry-After") or e.headers.get("X-RateLimit-Reset") or ""
                time.sleep(min(int(wait), 90) if wait.isdigit() else 5 * 2 ** n)
                continue
            why = {401: "ключ не принят", 403: "ключ не принят", 404: "аккаунт или матчи не найдены"}.get(e.code, "ошибка запроса")
            raise ApiError(f"{why} (HTTP {e.code})") from None
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            err = e
            time.sleep(5 * 2 ** n)
    raise ApiError("API не отвечает, попробую в следующий раз")


def conf():
    try:
        return json.loads(CONF.read_text())
    except FileNotFoundError:
        sys.exit("Нет настроек. Запусти: valcoach setup")


def setup():
    name, _, tag = input("Riot ID (Ник#ТЕГ): ").strip().partition("#")
    if not name or not tag:
        sys.exit("Нужен вид Ник#ТЕГ")
    key = getpass.getpass("Ключ API (не отображается): ").strip()
    q = urllib.parse.quote
    try:
        a = api(f"/valorant/v2/account/{q(name, safe='')}/{q(tag, safe='')}", key)
    except ApiError as e:
        sys.exit(f"Не получилось: {e}")
    CONF.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(CONF, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"key": key, "puuid": a["puuid"], "region": a["region"], "riot_id": f"{a['name']}#{a['tag']}"}, f)
    os.chmod(CONF, 0o600)
    print(f"Готово: {a['name']}#{a['tag']}, регион {a['region']}. Матчи загрузятся за несколько минут.")


# ---------- разбор матча ----------
def epoch(s):
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


def pct(a, b):
    return 100 * a / b if b else None


def gun_kills(m):
    """{игрок: {оружие: [убийства, из них одной пулей в голову, попадания в голову, все попадания]}}.

    API отдаёт только попадания, суммой по жертве за раунд. Промахи и порядок пуль неизвестны,
    поэтому «одной пулей» значит: в эту жертву попала ровно одна твоя пуля, и она в голову.
    """
    hits = {}
    for r in m["rounds"]:
        for s in r.get("stats", ()):
            for d in s["damage_events"]:
                h = hits.setdefault((r["id"], s["player"]["puuid"], d["player"]["puuid"]), [0, 0])
                h[0] += d["headshots"]
                h[1] += d["headshots"] + d["bodyshots"] + d["legshots"]
    out = {}
    for k in m["kills"]:
        w = k.get("weapon") or {}
        gun = (w.get("name") or NAMELESS.get(w.get("id"))) if w.get("type") == "Weapon" else None
        head, total = hits.get((k["round"], k["killer"]["puuid"], k["victim"]["puuid"]), (0, 0))
        if not gun or gun in SHOTGUNS or not total or k["killer"]["team"] == k["victim"]["team"]:
            continue
        g = out.setdefault(k["killer"]["puuid"], {}).setdefault(gun, [0, 0, 0, 0])
        for i, x in enumerate((1, head == total == 1, head, total)):
            g[i] += x
    return out


def head_kills(m):
    """{игрок: [убийства, из них с попаданием в голову]}. Какая пуля добила, API не хранит, поэтому считаем убийства из оружия, где голова задета в этом раунде.

    Сверка с повторами на 311 убийствах: 84% против точных 81%.
    """
    head = {(r["id"], s["player"]["puuid"], d["player"]["puuid"]) for r in m["rounds"] for s in r.get("stats", ()) for d in s["damage_events"] if d["headshots"]}
    out = {}
    for k in m["kills"]:
        a, b = k["killer"], k["victim"]
        if a["team"] != b["team"]:
            g = out.setdefault(a["puuid"], [0, 0])
            g[0] += 1
            g[1] += (k.get("weapon") or {}).get("type") == "Weapon" and (k["round"], a["puuid"], b["puuid"]) in head
    return out


def player_metrics(m):
    """Показатели каждого игрока матча: {puuid: {метрика: число или None}}."""
    rounds = len(m["rounds"])
    P = {p["puuid"]: p for p in m["players"]}
    good = {p: set() for p in P}
    dead = {p: set() for p in P}
    first, traded = dict.fromkeys(P, 0), dict.fromkeys(P, 0)
    by_round = {}
    for k in m["kills"]:
        by_round.setdefault(k["round"], []).append(k)
    for r, ks in by_round.items():
        ks.sort(key=lambda k: k["time_in_round_in_ms"])
        opened = False
        for i, k in enumerate(ks):
            a, v = k["killer"], k["victim"]
            enemy = a["team"] != v["team"]
            if v["puuid"] in P:
                dead[v["puuid"]].add(r)
            if not enemy:
                continue
            if not opened and v["puuid"] in P:
                first[v["puuid"]] += 1
            opened = True
            if a["puuid"] in P:
                good[a["puuid"]].add(r)
            for s in k["assistants"]:
                if s["puuid"] in P:
                    good[s["puuid"]].add(r)
            for t in ks[i + 1:]:
                if t["time_in_round_in_ms"] - k["time_in_round_in_ms"] > TRADE_MS:
                    break
                if t["victim"]["puuid"] == a["puuid"] and t["killer"]["team"] == v["team"]:
                    if v["puuid"] in P:
                        traded[v["puuid"]] += 1
                        good[v["puuid"]].add(r)
                    break
    ids = {r["id"] for r in m["rounds"]} | set(by_round)
    out, guns = {}, gun_kills(m)
    for p, x in P.items():
        g = list(guns.get(p, {}).values())
        s = x["stats"]
        out[p] = {
            "kast": pct(len(good[p] | (ids - dead[p])), len(ids)),
            "adr": s["damage"]["dealt"] / rounds if rounds else None,
            "hs": pct(s["headshots"], s["headshots"] + s["bodyshots"] + s["legshots"]),
            "tap": pct(sum(w[1] for w in g), sum(w[0] for w in g)),
            "fd": pct(first[p], rounds),
            "traded": pct(traded[p], s["deaths"]),
        }
    return out


def performance(m, metrics, puuid):
    """Сырьё для оценки: {me: показатели, others: [показатели], rounds: мои раунды}.

    Клатч: ты остался последним живым против X врагов. Воскрешения (Clove, Sage) API не показывает,
    поэтому умерший, который позже снова умер или убил из оружия, считается живым всё это время.
    """
    P = {p["puuid"]: p for p in m["players"]}
    n = len(m["rounds"])
    out, guns, heads = {}, gun_kills(m), head_kills(m)
    for p, x in P.items():
        k, d = x["stats"]["kills"], x["stats"]["deaths"]
        out[p] = dict({q: metrics[p][q] for q in ("hs", "tap", "kast")}, pm=(k - d) / n ** .5 if n else 0, vol=k / n ** .5 if n else 0, kd=k / max(1, d), fk=0, fd=0, n=n, clutch=[], hk=pct(*heads.get(p, (0, 0))[::-1]),
                      adr=metrics[p]["adr"], hits=sum(x["stats"][h] for h in ("headshots", "bodyshots", "legshots")), gk=sum(w[0] for w in guns.get(p, {}).values()), acs=(x["stats"].get("score") or 0) / n if n else None, k=k, d=d, a=x["stats"]["assists"],
                      name=x.get("name") or "", tag=x.get("tag") or "", agent=x["agent"]["name"], ally=x["team_id"] == P[puuid]["team_id"])
    by_round = {}
    for k in m["kills"]:
        by_round.setdefault(k["round"], []).append(k)
    mine = []
    for r in m["rounds"]:
        alive = {}
        for p, x in P.items():
            alive.setdefault(x["team_id"], set()).add(p)
        first, last = None, {}
        me = dict(win=r.get("winning_team") == P[puuid]["team_id"], k=0, d=0, fc=0, x=0)
        ks = sorted(by_round.get(r["id"], ()), key=lambda k: k["time_in_round_in_ms"])
        for i, k in enumerate(ks):
            a, v = k["killer"], k["victim"]
            if a["team"] != v["team"]:
                if not first:
                    first = (a["puuid"], v["puuid"])
                me["k"] += a["puuid"] == puuid
            me["d"] |= v["puuid"] == puuid
            side = alive.get(v["team"], set())
            if not any(t["victim"]["puuid"] == v["puuid"] or t["killer"]["puuid"] == v["puuid"] and (t.get("weapon") or {}).get("type") == "Weapon"
                       and t["time_in_round_in_ms"] - k["time_in_round_in_ms"] > 1000 for t in ks[i + 1:]):
                side.discard(v["puuid"])
            foes = sum(len(s) for t, s in alive.items() if t != v["team"])
            if len(side) == 1 and foes and len(alive) == 2:
                last.setdefault(next(iter(side)), foes)
        for i, key in enumerate(("fk", "fd")):
            if first and first[i] in out:
                out[first[i]][key] += 1
        for p, x in last.items():
            out[p]["clutch"].append([x, r.get("winning_team") == P[p]["team_id"]])
        me["fc"] = 0 if not first else 1 if first[0] == puuid else -1 if first[1] == puuid else 0
        me["x"] = last.get(puuid, 0)
        me["d"] = int(me["d"])
        mine.append(me)
    return dict(me=out.pop(puuid), others=list(out.values()), rounds=mine, agent_id=P[puuid]["agent"].get("id"), map_id=m["metadata"]["map"].get("id"))


def clutch_points(cl):
    """0, если клатчей не было. Выиграл 1 на X: +20, +35, +50, +65, +80. Проиграл 1 на 1: -20, 1 на 2: -10, дальше без штрафа."""
    return max(-40, min(120, sum(5 + 15 * x if won else -10 * max(0, 3 - x) for x, won in cl)))


def way(k, x):
    """Какая часть пути от нуля до пика пройдена."""
    lo, hi = SCALE[k]
    return max(0, min(1, (x - lo) / (hi - lo)))


def score(p, ref):
    """Оценка 0-1000. ref нужен только для места среди игроков и чтобы понять, что в матче было главным."""
    got = {}
    for k in WEIGHTS:
        x = p[k]
        if x is None:
            continue
        if k in SHRINK:
            n, extra, usual = SHRINK[k]
            x = (x * p[n] + usual * extra) / (p[n] + extra)
        got[k] = way(k, x)
    all_ = sum(WEIGHTS[k] for k in got) or 1
    clutch = CLUTCH_STEP * clutch_points(p["clutch"]) / 20
    base = max(.001, min(.999, sum(WEIGHTS[k] * x for k, x in got.items()) / all_ + clutch))
    net = max(-.35, min(.35, (p["fk"] - FD_COST * p["fd"]) / p["n"])) if p["n"] else 0
    odds = math.exp(FC_POWER * net)
    free = 1000 * base * odds / (1 - base + base * odds) * min(1, p["n"] / FULL)
    cap = "kills" if p["pm"] < 0 and free > CAP else None
    raw = CAP if cap else free
    total = round(raw)
    grade = next((g for g, at in GRADES if total >= at), "D")
    # why: сколько очков каждая часть дала или отняла против обычного игрока
    why = {k: 1000 * WEIGHTS[k] / all_ * (x - way(k, ref["stats"][k][0])) for k, x in got.items() if k in ref["stats"]}
    why["kills"] = why.pop("pm", 0) + why.pop("vol", 0)
    why["clutch"], why["fc"] = 1000 * clutch, 1000 * (base * odds / (1 - base + base * odds) - base)
    better = bisect.bisect_left(ref.get("q", []), total)
    return dict(total=total, raw=raw, free=round(free), cap=cap, grade=grade, why={k: round(x) for k, x in why.items()}, better=min(99, max(1, better)))


PLACES = {"hs": 1, "hk": 1, "tap": 1, "kd": 1, "adr": 1, "kast": 1, "fk": 1, "fd": -1}   # -1: чем меньше, тем лучше


def shown(p, k):
    """Показатель игрока за матч. Первые убийства и смерти берём на раунд, чтобы длина матча не мешала."""
    return p[k] / p["n"] if k in ("fk", "fd") and p["n"] else p.get(k)


def places(p, ref):
    """{показатель: скольких процентов игроков твоих матчей ты обошёл}, как Top % в Tracker."""
    out = {}
    for k, q in ref.get("pct", {}).items():
        x = shown(p, k)
        if x is not None:
            b = (bisect.bisect_left(q, x) + bisect.bisect_right(q, x)) / 2 / len(q) * 100
            out[k] = min(99, max(1, round(b if PLACES[k] > 0 else 100 - b)))
    return out


def reference(c):
    """Шкала: средние и разброс всех остальных игроков твоих матчей."""
    ref = json.loads(kv(c, "ref") or "{}")
    keep = ref.get("v") == SCALE_V and ref["n"] >= REF_MATCHES
    if keep and all(k in ref["pct"] for k in PLACES):
        return ref
    q = "SELECT perf FROM matches WHERE perf!='{}'"
    got = c.execute(q + " AND queue='competitive' ORDER BY started").fetchall()
    if len(got) < MIN_MATCHES:
        got = c.execute(q).fetchall()
    pool = [p for r in got for p in json.loads(r["perf"])["others"]]
    old, ref = ref, dict(v=SCALE_V, n=len(got), stats={})
    for k in WEIGHTS:
        x = [p[k] for p in pool if p[k] is not None]
        if len(x) > 1:
            ref["stats"][k] = [statistics.mean(x), statistics.stdev(x)]
    ref["pct"], ref["avg"] = {}, {}
    for k in PLACES:
        x = sorted(shown(p, k) for p in pool if shown(p, k) is not None)
        if x:
            ref["pct"][k] = [round(x[int(i / 100 * (len(x) - 1))], 4) for i in range(101)]
            ref["avg"][k] = statistics.mean(x)
    if keep:        # появился новый показатель: добавляем только его, оценки остаются на месте
        for k in ("pct", "avg"):
            old[k] = {**ref[k], **old[k]}
        return old
    totals = sorted(score(p, ref)["total"] for p in pool)
    if totals:
        ref["q"] = [totals[int(i / 100 * (len(totals) - 1))] for i in range(100)]
    return ref


def parse(m, puuid):
    # После сдачи API дописывает несыгранные раунды до 13, они портят средние за раунд.
    m = dict(m, rounds=[r for r in m["rounds"] if r.get("result") != "Surrendered"])
    meta = m["metadata"]
    me = next(p for p in m["players"] if p["puuid"] == puuid)
    team = next((t for t in m["teams"] if t["team_id"] == me["team_id"]), None)
    won, lost = (team["rounds"]["won"], team["rounds"]["lost"]) if team else (0, 0)
    result = "win" if team and team["won"] else "draw" if won == lost else "loss"
    metrics = player_metrics(m)
    others = [v for p, v in metrics.items() if p != puuid]
    lobby = {}
    for k in METRICS:
        vals = [o[k] for o in others if o[k] is not None]
        lobby[k] = statistics.mean(vals) if vals else None
    start = epoch(meta["started_at"])
    s = me["stats"]
    return dict(match_id=meta["match_id"], started=start, ended=start + meta["game_length_in_ms"] // 1000,
                queue=meta["queue"]["id"], map=meta["map"]["name"], agent=me["agent"]["name"], result=result,
                won=won, lost=lost, kills=s["kills"], deaths=s["deaths"], assists=s["assists"],
                party=sum(p["party_id"] == me["party_id"] for p in m["players"]),
                me=json.dumps(metrics[puuid]), lobby=json.dumps(lobby),
                aim=json.dumps(gun_kills(m).get(puuid, {})),
                perf=json.dumps(performance(m, metrics, puuid)))


def save(c, row):
    c.execute(f"INSERT OR REPLACE INTO matches({','.join(row)}) VALUES({','.join('?' * len(row))})", tuple(row.values()))


def store(c, m, puuid):
    mid = m["metadata"]["match_id"]
    c.execute("INSERT OR REPLACE INTO raw VALUES(?,?)", (mid, gzip.compress(json.dumps(m).encode())))
    save(c, parse(m, puuid))


def pull(c, cf, start, pages, deep=False):
    """Листает историю по 10 матчей. deep не останавливается на уже сохранённых."""
    new = 0
    for page in range(pages):
        if page:
            time.sleep(float(os.environ.get("VALCOACH_PAUSE", 25)))   # ключ: 30 запросов в минуту, матч стоит один
        batch = api(f"/valorant/v4/by-puuid/matches/{cf['region']}/pc/{cf['puuid']}", cf["key"], size=10, start=start + page * 10)
        fresh = [m for m in batch if m["metadata"]["is_completed"] and
                 not c.execute("SELECT 1 FROM matches WHERE match_id=?", (m["metadata"]["match_id"],)).fetchone()]
        for m in fresh:
            try:
                store(c, m, cf["puuid"])
                new += 1
            except (KeyError, StopIteration, TypeError) as e:
                print(f"матч {m['metadata']['match_id']} не разобран: {e!r}", file=sys.stderr)
        c.commit()
        if len(batch) < 10 or not fresh and not deep:
            break
    return new


def backfill():
    cf, c = conf(), db()
    have = c.execute("SELECT count(*) n FROM raw").fetchone()["n"]
    new = pull(c, cf, have // 10 * 10, 200, deep=True)
    if new:   # шкала заново, уже по всей истории
        c.execute("DELETE FROM kv WHERE k='ref'")
        kv(c, "ref", json.dumps(reference(c)))
        c.commit()
    print(f"старых матчей добавлено: {new}")


def read_run(f):
    """Один результат KovaaK's. first: доля целей, снятых первым выстрелом. Для автоматического огня и трекинга его нет."""
    m = re.fullmatch(r"(.+) - Challenge - (\d{4}\.\d\d\.\d\d-\d\d\.\d\d\.\d\d) Stats\.csv", f.name)
    if not m:
        return None
    rows = list(csv.reader(f.read_text("utf-8-sig", "replace").splitlines()))
    end = {x[0].rstrip(":"): x[1] for x in rows if len(x) > 1 and x[0].endswith(":")}
    if "Score" not in end:
        return None
    kills = [(int(x[5]), int(x[6])) for x in rows if len(x) > 7 and x[0].isdigit()]
    hit, miss = int(float(end.get("Hit Count", 0))), int(float(end.get("Miss Count", 0)))
    single = len(kills) >= 10 and sum(h == 1 for _, h in kills) >= .95 * len(kills) and not re.search("pokeball|auto|track", m[1], re.I)
    at = int(datetime.strptime(m[2], "%Y.%m.%d-%H.%M.%S").replace(tzinfo=TZ).timestamp())
    return (f.name, at, m[1], float(end["Score"]), pct(hit, hit + miss), pct(sum(s == 1 for s, _ in kills), len(kills)) if single else None, hit + miss, f"{end.get('Sens Scale', '')} {end.get('Horiz Sens', '')}".strip())


def import_runs(c):
    """Новые результаты KovaaK's из папки в базу."""
    if not KOVAAK.is_dir():
        return 0
    have, new = {r["file"] for r in c.execute("SELECT file FROM aim_runs")}, 0
    for f in KOVAAK.glob("*Stats.csv"):
        if f.name in have or time.time() - f.stat().st_mtime < 5:
            continue
        try:
            run = read_run(f)
        except (OSError, ValueError, IndexError) as e:
            print(f"{f.name}: не прочитан, {e!r}", file=sys.stderr)
            continue
        if run:
            c.execute("INSERT INTO aim_runs VALUES(?,?,?,?,?,?,?,?)", run)
            new += 1
    c.commit()
    return new


def mouse_files(a, b):
    """Записи мыши, которые могут пересекаться с промежутком a..b (секунды Unix). Файл длится не дольше трёх минут."""
    out = []
    for f in (KOVAAK / "mouse").glob("*.aim.gz"):
        try:
            t = datetime.strptime(f.name[:15], "%Y%m%d-%H%M%S").replace(tzinfo=TZ).timestamp()
        except ValueError:
            continue
        if a - 200 <= t <= b:
            out.append(f)
    return sorted(out)


def import_flicks(c, now=None):
    """Разбирает флики в свежих попытках, к которым есть запись мыши. Запись может прийти позже результата, поэтому ждём её двое суток."""
    if not (KOVAAK / "mouse").is_dir():
        return 0
    now, new = now or time.time(), 0
    for r in c.execute("SELECT * FROM aim_runs WHERE at>? AND first IS NOT NULL AND file NOT IN (SELECT file FROM flicks)", (now - 2 * 86400,)).fetchall():
        try:
            kills, _, deg = flicks.read_kills(KOVAAK / r["file"], TZ)
            if not kills or not deg:
                continue
            a, b, moves = kills[0] / 1000 - 5, kills[-1] / 1000 + 3, []
            for f in mouse_files(a, b):
                moves += [m for m in flicks.read_mouse(f)[1] if a * 1000 <= m[0] <= b * 1000]
            got = flicks.flicks(sorted(moves), kills, deg)
        except (OSError, ValueError, IndexError, KeyError, zlib.error) as e:
            print(f"{r['file']}: флики не разобраны, {e!r}", file=sys.stderr)
            continue
        if len(got) >= flicks.MIN_SHOTS:
            c.execute("INSERT INTO flicks VALUES(?,?,?,?)", (r["file"], r["at"], r["scenario"], json.dumps(got)))
            new += 1
    c.commit()
    return new


def import_duels(c):
    """Повторы Valorant: папка на матч, готова, когда в ней есть info.json. Дату и карту берём из уже скачанного матча."""
    new = 0
    for f in sorted(REPLAYS.glob("*/info.json")):
        m = c.execute("SELECT match_id, started, map, agent FROM matches WHERE match_id=?", (f.parent.name,)).fetchone()
        if not m or c.execute("SELECT 1 FROM duels WHERE match_id=?", (m["match_id"],)).fetchone():
            continue
        try:
            got = replays.duels(replays.Match(f.parent))
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"{f.parent.name}: повтор не разобран, {e!r}", file=sys.stderr)
            continue
        c.execute("INSERT INTO duels VALUES(?,?,?,?,?)", (m["match_id"], m["started"], m["map"], m["agent"], json.dumps(got)))
        c.commit()
        new += 1
    return new


def duel_view(c, games=10):
    """Последние матчи одной сводкой, пули для картинки и ход по матчам. None, пока стычек мало."""
    rs = [dict(r, ds=json.loads(r["data"])) for r in c.execute("SELECT * FROM duels ORDER BY at")]
    last = [d for r in rs[-games:] for d in r["ds"]]
    s = replays.summary(last)
    if not s:
        return None
    line = []
    for r in rs:
        fl = [d for d in r["ds"] if d["kind"]]
        if len(fl) >= 8:
            share = lambda k: round(100 * sum(d["kind"] == k for d in fl) / len(fl))
            line.append(dict(at=r["at"], name=f"{r['map']}, {r['agent']}", under=share("under"), over=share("over"), ok=share("ok"), run=round(100 * sum(d["speed"] > replays.RUN for d in r["ds"]) / len(r["ds"]))))
    return dict(sum=s, games=min(games, len(rs)), total=len(rs), problem=replays.problem(s), radius=replays.RADIUS, line=line,
                first=[[*d["shots"][0], d["kind"] or "", d["first"] or ""] for d in last if d["shots"]][-300:], all=[[*x, "", ""] for d in last for x in d["shots"]][-600:])


def flick_view(c, runs=10):
    """Последние попытки одной сводкой, точки для картинки и ход по попыткам. None, пока записей нет."""
    rows = [dict(at=r["at"], scenario=r["scenario"], fs=json.loads(r["data"])) for r in c.execute("SELECT * FROM flicks ORDER BY at")]
    if not rows:
        return None
    last = [f for r in rows[-runs:] for f in r["fs"]]
    s = flicks.summary(last)
    return dict(sum=s, runs=min(runs, len(rows)), total=len(rows), problem=flicks.problem(s), near=flicks.NEAR, dots=[[f["land"], f["side"]] for f in last[-250:]], shots=[[f["x"], f["y"], int(f["first"])] for f in last[-250:]],
                line=[dict(at=r["at"], scenario=r["scenario"], **{k: x[k] for k in ("over", "under", "ok", "first", "fix", "rush", "bias")}) for r in rows[-60:] if (x := flicks.summary(r["fs"]))])


def aim_progress(c):
    """По каждому сценарию все попытки по порядку, самые частые первыми."""
    out = {}
    for r in c.execute("SELECT * FROM aim_runs ORDER BY at"):
        out.setdefault(r["scenario"], []).append(dict(at=r["at"], score=r["score"], acc=r["acc"], first=r["first"]))
    return dict(sorted(out.items(), key=lambda x: -len(x[1])))


def report(c, now):
    """Сжатый отчёт для недельного разбора: матчи и KovaaK's, эта неделя, прошлая и последние 60 дней."""
    week, ms, runs = 7 * 86400, rows(c), aim_progress(c)
    def games(a, b):
        x = [m for m in ms if a <= m["started"] < b]
        k = {q: mean(x, q) for q in ("hs", "tap", "kast", "adr", "fd")}
        k["hk"] = statistics.mean(z) if (z := [m["perf"]["me"]["hk"] for m in x if m["perf"] and m["perf"]["me"].get("hk") is not None]) else None
        return dict(n=len(x), win=round(winrate(x)) if x else None, score=round(statistics.mean(m["score"]["total"] for m in x)) if x else None, kd=round(sum(m["kills"] for m in x) / max(1, sum(m["deaths"] for m in x)), 2), **{q: v and round(v, 1) for q, v in k.items()})
    def aim(a, b):
        out = {}
        for name, x in runs.items():
            y = [r for r in x if a <= r["at"] < b]
            if y:
                out[name] = dict(n=len(y), **{q: round(statistics.mean(z), 1) for q in ("first", "acc", "score") if (z := [r[q] for r in y if r[q] is not None])})
        return out
    spans = dict(week=(now - week, now), before=(now - 2 * week, now - week), days60=(now - 60 * 86400, now))
    return dict(games={k: games(*x) for k, x in spans.items()}, kovaak={k: aim(*x) for k, x in spans.items()}, flicks={k: flicks.summary([f for r in c.execute("SELECT data FROM flicks WHERE at>=? AND at<?", x) for f in json.loads(r["data"])]) for k, x in spans.items()},
                duels={k: replays.summary([d for r in c.execute("SELECT data FROM duels WHERE at>=? AND at<?", x) for d in json.loads(r["data"])]) for k, x in spans.items()}, advice=json.loads(kv(c, "advice") or "null"), goal=goal(c, now), contact=contact([m for m in ms if m["started"] >= now - week]))


def sync(send=True):
    cf, c = conf(), db()
    import_runs(c)
    import_flicks(c)
    reparse(c, cf["puuid"])
    first = not c.execute("SELECT 1 FROM matches LIMIT 1").fetchone()
    new = pull(c, cf, 0, 10 if first else 3)
    # RR у свежего матча появляется не сразу, поэтому спрашиваем, пока он пуст.
    if new or any(m["change"] is None for m in rows(c, limit=3)):
        for h in api(f"/valorant/v2/by-puuid/mmr-history/{cf['region']}/pc/{cf['puuid']}", cf["key"])["history"]:
            c.execute("INSERT OR REPLACE INTO mmr VALUES(?,?,?,?,?,?)",
                      (h["match_id"], epoch(h["date"]), h["tier"]["name"], h["rr"], h["last_change"], h["elo"]))
    import_duels(c)
    kv(c, "ref", json.dumps(reference(c)))
    kv(c, "synced", int(time.time()))
    c.commit()
    print(f"новых матчей: {new}")
    if send:
        maybe_review(c)


# ---------- аналитика ----------
def rows(c, queue="competitive", limit=None):
    q = "SELECT m.*, r.change, r.elo, r.tier, r.rr FROM matches m LEFT JOIN mmr r USING(match_id)"
    args = []
    if queue != "all":
        q += " WHERE queue=?"
        args.append(queue)
    q += " ORDER BY started DESC"
    if limit:
        q += f" LIMIT {int(limit)}"
    out = []
    for r in c.execute(q, args):
        d = dict(r)
        d.update({k: json.loads(d[k]) for k in ("me", "lobby", "aim", "perf")})
        out.append(d)
    ref = reference(c)
    for d in out:
        d["score"] = score(d["perf"]["me"], ref) if d["perf"] else None
    return out


def mean(ms, k, side="me"):
    v = [m[side][k] for m in ms if m[side].get(k) is not None]
    return statistics.mean(v) if v else None


def compare(ms):
    """Ты против остальных игроков твоих матчей. t < 0 значит, что ты стабильно хуже."""
    out = []
    for k, (name, up, unit, tip) in METRICS.items():
        d = [(m["me"][k] - m["lobby"][k]) * (1 if up else -1) for m in ms if m["me"].get(k) is not None and m["lobby"].get(k) is not None]
        if not d:
            continue
        sd = statistics.stdev(d) if len(d) > 1 else 0
        t = statistics.mean(d) / (sd / math.sqrt(len(d))) if sd else 0
        out.append(dict(key=k, name=name, unit=unit, tip=tip, me=mean(ms, k), lobby=mean(ms, k, "lobby"), t=t, n=len(d)))
    return sorted(out, key=lambda x: x["t"])


def winrate(ms):
    return pct(sum(m["result"] == "win" for m in ms), len(ms))


def groups(ms, key):
    g = {}
    for m in ms:
        g.setdefault(key(m), []).append(m)
    return sorted(((k, len(v), winrate(v)) for k, v in g.items()), key=lambda x: -x[1])


def local(ts):
    return datetime.fromtimestamp(ts, TZ)


def daypart(m):
    h = local(m["started"]).hour
    return "утро, 6–12" if 6 <= h < 12 else "день, 12–18" if 12 <= h < 18 else "вечер, 18–24" if h >= 18 else "ночь, 0–6"


def ping_index():
    idx = {}
    try:
        with open(PINGLOG) as f:
            for line in f:
                p = line.split()
                if len(p) == 5 and p[2] == PING_HOST:
                    try:
                        t = int(datetime.strptime(p[0] + " " + p[1], "%Y-%m-%d %H:%M:%S").replace(tzinfo=TZ).timestamp()) // 60
                        avg = p[4][4:-2]
                        idx[t] = (float(p[3][5:-1]), None if avg == "NA" else float(avg))
                    except ValueError:
                        pass
    except OSError:
        pass
    return idx


def net(m, idx):
    """Домашний интернет во время матча. Замер идёт с сервера, а не с ПК."""
    w = [idx[t] for t in range(m["started"] // 60, m["ended"] // 60 + 1) if t in idx]
    if len(w) < 5:
        return None
    pings = [a for _, a in w if a is not None]
    bad = sum(loss > 0 for loss, _ in w)
    return dict(ping=statistics.mean(pings) if pings else None, bad=bad, minutes=len(w), lag=bad >= 3)


def monday(ts):
    d = local(ts)
    return (d - timedelta(days=d.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


def goal(c, now):
    """Цель недели. auto: самое стабильное отставание, полпути до среднего по лобби.
    aim: слабейший из показателей прицела, а если ты уже лучше лобби, то на десятую часть выше своего."""
    start = monday(now)
    week = start.strftime("%Y-%m-%d")
    ms = rows(c)
    g = c.execute("SELECT * FROM goals WHERE week=?", (week,)).fetchone()
    if not g:
        old = [m for m in ms if m["started"] < start.timestamp()][:WINDOW]
        base = old if len(old) >= MIN_MATCHES else ms[:WINDOW]
        cmp_ = compare(base)
        aim = kv(c, "focus") == "aim"
        if aim:
            cmp_ = [x for x in cmp_ if x["key"] in AIM]
        if len(base) < MIN_MATCHES or not cmp_ or not aim and cmp_[0]["t"] > -1:
            return None
        w = cmp_[0]
        target = (w["me"] + w["lobby"]) / 2
        if aim:
            target = max(target, w["me"] * 1.1)
        c.execute("INSERT INTO goals VALUES(?,?,?,?)", (week, w["key"], w["me"], target))
        c.commit()
        g = c.execute("SELECT * FROM goals WHERE week=?", (week,)).fetchone()
    name, up, unit, tip = METRICS[g["metric"]]
    cur = [m for m in ms if m["started"] >= start.timestamp()]
    val = mean(cur, g["metric"])
    done = val is not None and len(cur) >= 3 and (val >= g["target"] if up else val <= g["target"])
    return dict(name=name, unit=unit, tip=tip, base=g["base"], target=g["target"], bound="не меньше" if up else "не больше", now=val, n=len(cur), done=done)


def set_focus(c, mode):
    kv(c, "focus", mode)
    c.execute("DELETE FROM goals WHERE week=?", (monday(time.time()).strftime("%Y-%m-%d"),))
    c.commit()


def aim_by_gun(ms):
    g = {}
    for m in ms:
        for gun, x in m["aim"].items():
            g[gun] = [a + b for a, b in zip(g.get(gun, [0] * 4), x)]
    return sorted(((gun, k, pct(t, k), pct(h, n)) for gun, (k, t, h, n) in g.items()), key=lambda x: -x[1])


def best_games(c, n=5):
    """Лучшие игры за всё время. Короткие матчи (сдача в начале) не считаются: в них цифры случайны."""
    ms = [m for q in ("competitive", "unrated") for m in rows(c, q) if m["score"] and m["perf"]["me"]["n"] >= 13]
    return sorted(ms, key=lambda m: (-m["score"]["raw"], -m["score"]["free"]))[:n], len(ms), min((m["started"] for m in ms), default=None)


def contact(ms):
    """Первый контакт: в скольких раундах ты был в первой смерти раунда и сколько раз выиграл."""
    p = [m["perf"]["me"] for m in ms if m["perf"]]
    n, fk, fd = (sum(x[k] for x in p) for k in ("n", "fk", "fd"))
    return dict(rounds=n, won=fk, lost=fd, share=pct(fk + fd, n), win=pct(fk, fk + fd))


def clutches(ms):
    out = {x: [0, 0] for x in range(1, 6)}
    for m in ms:
        for x, won in (m["perf"]["me"]["clutch"] if m["perf"] else ()):
            out[min(x, 5)][0] += won
            out[min(x, 5)][1] += 1
    return out


def last_session(ms):
    s = ms[:1]
    for m in ms[1:]:
        if s[-1]["started"] - m["ended"] > SESSION_GAP:
            break
        s.append(m)
    return s


def num(x, unit=""):
    return "нет данных" if x is None else f"{x:.0f}{unit}"


def plural(n, one, few, many):
    return one if n % 10 == 1 and n % 100 != 11 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def review(c, now):
    ms = rows(c)
    if not ms:
        return None
    s = last_session(ms)
    before = ms[len(s):len(s) + WINDOW]
    w = sum(m["result"] == "win" for m in s)
    l = sum(m["result"] == "loss" for m in s)
    ch = [m["change"] for m in s if m["change"] is not None]
    title = f"Valorant: {w}:{l}" + (f", {sum(ch):+d} RR" if ch else "")
    L = []
    if kv(c, "focus") == "aim":
        usual = f", обычно {num(mean(before, 'hs'), '%')} и {num(mean(before, 'tap'), '%')}" if len(before) >= MIN_MATCHES else ""
        L.append(f"Прицел: в голову {num(mean(s, 'hs'), '%')} попаданий, одной пулей {num(mean(s, 'tap'), '%')} убийств{usual}.")
    s_ = [m for m in s if m["score"]]
    if s_:
        fc = contact(s_)
        L.append(f"Оценка: {num(statistics.mean(m['score']['total'] for m in s_))} из 1000. Первый контакт: выиграл {fc['won']}, проиграл {fc['lost']}.")
    best = max(s, key=lambda m: m["score"]["total"] if m["score"] else 0)
    L.append(f"Лучший матч: {best['map']}, {best['agent']}, {best['kills']}/{best['deaths']}/{best['assists']}" + (f", оценка {best['score']['total']} ({best['score']['grade']})." if best["score"] else "."))
    if len(before) >= MIN_MATCHES:
        drop = []
        for k, (name, up, unit, _) in METRICS.items():
            base = [m["me"][k] for m in before if m["me"].get(k) is not None]
            cur = mean(s, k)
            if cur is None or len(base) < MIN_MATCHES or not (sd := statistics.stdev(base)):
                continue
            z = (cur - statistics.mean(base)) / (sd / math.sqrt(len(s))) * (1 if up else -1)
            drop.append((z, f"{name}: {num(cur, unit)}, обычно {num(statistics.mean(base), unit)}"))
        if drop:
            lo, hi = min(drop), max(drop)
            if lo[0] < -1:
                L.append("Просело. " + lo[1] + ".")
            if hi[0] > 1:
                L.append("Лучше обычного. " + hi[1] + ".")
            if lo[0] >= -1 and hi[0] <= 1:
                L.append("Сыграл в своём обычном уровне.")
    else:
        L.append(f"Для сравнения нужно хотя бы {MIN_MATCHES} прошлых матчей, пока {len(before)}.")
    idx = ping_index()
    lag = [m for m in s if (n := net(m, idx)) and n["lag"]]
    if lag:
        L.append(f"Интернет терял пакеты в {len(lag)} из {len(s)} матчей ({', '.join(m['map'] for m in lag)}).")
    if g := goal(c, now):
        L.append(f"Цель недели. {g['name']}: сейчас {num(g['now'], g['unit'])}, нужно {g['bound']} {num(g['target'], g['unit'])}." + (" Держишь." if g["done"] else " " + g["tip"]))
    return title, "\n".join(L), s


def maybe_review(c):
    now = int(time.time())
    r = review(c, now)
    if not r:
        return
    title, text, s = r
    end = s[0]["ended"]
    if now - end < REVIEW_AFTER or now - end > 12 * 3600 or int(kv(c, "reviewed") or 0) >= end:
        return
    subprocess.run([NOTIFY, title, text, "2"], check=True, timeout=30)
    kv(c, "reviewed", end)
    c.commit()
    print("разбор отправлен")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "setup":
        setup()
    elif cmd == "sync":
        try:
            sync()
        except ApiError as e:
            sys.exit(str(e))
    elif cmd == "backfill":
        try:
            backfill()
        except ApiError as e:
            sys.exit(str(e))
    elif cmd == "focus" and sys.argv[2:] in (["aim"], ["auto"]):
        set_focus(db(), sys.argv[2])
        print("Цель недели теперь про хедшоты." if sys.argv[2] == "aim" else "Цель недели выбирается по самому слабому месту.")
    elif cmd == "review":
        r = review(db(), int(time.time()))
        print(f"{r[0]}\n{r[1]}" if r else "Рейтинговых матчей пока нет.")
    elif cmd == "report":
        print(json.dumps(report(db(), int(time.time())), ensure_ascii=False, indent=1))
    elif cmd == "advice":
        head, _, text = sys.stdin.read().strip().partition("\n")
        if not head or not text.strip():
            sys.exit("Нужен заголовок первой строкой и текст под ним.")
        c = db()
        kv(c, "advice", json.dumps(dict(at=int(time.time()), head=head.strip(), text=text.strip()), ensure_ascii=False))
        c.commit()
    elif cmd == "web":
        import web
        web.serve()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
