"""Свои пули из повторов Valorant: куда летит каждая по сравнению с головой врага.

На входе папка с одним матчем (выгрузка vrfkit): info.json, shots.csv, damage.csv, crouch.csv, move_me.csv, move_others*.csv.
Сантиметры и градусы. Своего игрока выгрузка зовёт me, остальных p1..p9.
Видимость врага из повтора не узнать, поэтому берём только стычки, где урон между двумя игроками подтверждён.
"""
import bisect, csv, json, math, statistics
from array import array
from collections import defaultdict
from pathlib import Path

LAG = 105             # на столько мс враг на экране отстаёт от записи: при этом сдвиге попадания в голову ложатся точнее всего
EYE, HEAD, CROUCH = 76, 76, 68    # высота глаз и центра головы над точкой игрока
RADIUS = 11           # радиус головы
GAP = 450             # пауза, после которой выстрел снова первый
WINDOW = 1500         # урон между игроками в этих пределах от выстрела делает стычку подтверждённой
BACK, FLICK = 360, 2  # за сколько мс до выстрела ищем начало рывка и с какого угла это рывок
NEAR = 6              # дальше этого угла от прицела враг не считается целью без попадания
RUN = 150             # см/с, быстрее этого первый патрон уже неточный
COLS = "x", "y", "z", "yaw", "pitch", "vx", "vy"
MIN = 15              # меньше стычек, и вывода нет
GUNS = {"Classic", "Frenzy", "Ghost", "Sheriff", "Bandit", "Stinger", "Spectre", "Bulldog", "Guardian", "Phantom", "Vandal", "Ares", "Odin"}


def table(f):
    with open(f, encoding="utf-8", newline="") as h:
        return list(csv.DictReader(h))


def turn(a):
    return (a + 180) % 360 - 180


class Track:
    """Положение одного игрока во времени. Плоские массивы: записей сотни тысяч, а у службы 250 МБ памяти."""
    def __init__(self):
        self.t, self.v = array("q"), array("f")

    def add(self, r):
        self.t.append(int(r["time_ms"]))
        self.v.extend(float(r.get(k) or 0) for k in COLS)

    def row(self, i):
        return self.v[i * len(COLS):(i + 1) * len(COLS)]

    def at(self, t):
        i = bisect.bisect_right(self.t, t)
        if i == 0 or i == len(self.t) or self.t[i] - self.t[i - 1] > 400:      # между раундами и после смерти записи нет
            return None
        a, b, k = self.row(i - 1), self.row(i), (t - self.t[i - 1]) / (self.t[i] - self.t[i - 1])
        out = [p + (q - p) * k for p, q in zip(a, b)]
        out[3], out[4] = a[3] + turn(b[3] - a[3]) * k, turn(a[4] + turn(b[4] - a[4]) * k)
        return out


class Match:
    def __init__(self, d):
        d = Path(d)
        self.info = json.loads((d / "info.json").read_text(encoding="utf-8"))
        self.tracks = defaultdict(Track)
        for f in [d / "move_me.csv", *sorted(d.glob("move_others*.csv"))]:       # строки в файлах идут по времени
            with open(f, encoding="utf-8", newline="") as h:
                for r in csv.DictReader(h):
                    self.tracks[r.get("player") or "me"].add(r)
        if any(a > b for x in self.tracks.values() for a, b in zip(x.t, x.t[1:])):
            raise ValueError("записи движения не по порядку")
        self.low = defaultdict(lambda: ([], []))
        for r in sorted(table(d / "crouch.csv"), key=lambda r: int(r["time_ms"])):
            t, s = self.low[r["player"]]
            t.append(int(r["time_ms"])); s.append(r["crouch_held"] in ("1", "True", "true"))
        self.damage = [dict(r, t=int(r["time_ms"])) for r in table(d / "damage.csv")]
        self.dead = {(r["round"], r["victim"]): r["t"] for r in self.damage if r["killed"] in ("1", "True", "true")}
        self.shots = sorted((dict(r, t=int(r["time_ms"])) for r in table(d / "shots.csv") if r["player"] == "me" and r["weapon"] in GUNS and r["pellet"] in ("", "1")), key=lambda r: r["t"])
        self.enemies = [p for p, team in self.info["teams"].items() if team != self.info["teams"]["me"]]

    def head(self, p, t, eye):
        """Куда надо смотреть из eye, чтобы попасть в голову p: угол по горизонтали, по вертикали и расстояние."""
        q = self.tracks[p].at(t - LAG)
        if not q:
            return None
        ts, st = self.low[p]
        i = bisect.bisect_right(ts, t - LAG) - 1
        w = q[0] - eye[0], q[1] - eye[1], q[2] + (CROUCH if i >= 0 and st[i] else HEAD) - eye[2]
        m = math.hypot(*w)
        return (math.degrees(math.atan2(w[1], w[0])), math.degrees(math.asin(w[2] / m)), m) if m else None

    def off(self, p, t, yaw, pitch, eye):
        """Насколько взгляд или пуля мимо головы: вправо и вверх в градусах, расстояние. Плюс это правее и выше."""
        h = self.head(p, t, eye)
        return h and (turn(yaw - h[0]) * math.cos(math.radians(h[1])), pitch - h[1], h[2])     # yaw в игре растёт вправо

    def view(self, p, t):
        a = self.tracks["me"].at(t)
        return a and self.off(p, t, a[3], a[4], (a[0], a[1], a[2] + EYE))

    def bullet(self, p, s):
        x, y, z = (float(s["dir_" + k]) for k in "xyz")
        return self.off(p, s["t"], math.degrees(math.atan2(y, x)), math.degrees(math.asin(max(-1, min(1, z)))), tuple(float(s["start_" + k]) for k in "xyz"))


def duels(m):
    """По словарю на каждую подтверждённую стычку: где был прицел на первом патроне, как к нему пришёл и куда ушли все пули."""
    bursts, out = [], []
    for s in m.shots:
        if not bursts or s["t"] - bursts[-1][-1]["t"] >= GAP:
            bursts.append([])
        bursts[-1].append(s)
    for b in bursts:
        s, t, rnd = b[0], b[0]["t"], b[0]["round"]
        fight = {r["victim"] if r["attacker"] == "me" else r["attacker"] for r in m.damage if r["round"] == rnd and abs(r["t"] - t) <= WINDOW and "me" in (r["attacker"], r["victim"])} & set(m.enemies)
        hits = [r for r in m.damage if r["round"] == rnd and r["attacker"] == "me" and r["victim"] in m.enemies and r["weapon"] == s["weapon"] and t - 20 <= r["t"] <= b[-1]["t"] + 20]
        if hits:
            p = hits[0]["victim"]
        else:
            near = [(math.hypot(*o[:2]), q) for q in fight if m.dead.get((rnd, q), 1e12) > t and (o := m.bullet(q, s))]
            if not near or min(near)[0] > NEAR:
                continue
            p = min(near)[1]
        now, shot, a = m.view(p, t), m.bullet(p, s), m.tracks["me"].at(t)
        if not now or not shot:
            continue
        path = [(o, k) for k in range(0, BACK, 8) if (o := m.view(p, t - k))]
        far, ms = max(path, key=lambda x: math.hypot(*x[0][:2]))
        size, r = math.hypot(*far[:2]), math.degrees(math.atan(RADIUS / now[2]))
        ux, uy = (-far[0] / size, -far[1] / size) if size else (1, 0)
        along, side = now[0] * ux + now[1] * uy, now[1] * ux - now[0] * uy
        first = next((h["bone"] for h in hits if abs(h["t"] - t) <= 25), None)
        kind = None if size < FLICK else "ok" if first == "Head" else "over" if along > r else "under" if along < -r else "ok" if abs(side) <= r else "side"
        cm = lambda o: [round(math.radians(o[0]) * o[2]), round(math.radians(o[1]) * o[2])]
        end = m.dead.get((rnd, p), 1e12)
        out.append(dict(round=int(rnd), gun=s["weapon"], m=round(now[2] / 100, 1), size=round(size, 1), ms=ms, kind=kind, along=round(along, 2), cm=round(math.radians(along) * now[2]),
                        speed=round(math.hypot(a[5], a[6])), first="head" if first == "Head" else "body" if first else None, kill=any(h["killed"] in ("1", "True", "true") for h in hits),
                        shots=[cm(o) for x in b if x["t"] <= end + 5 and (o := m.bullet(p, x))]))
    return out


def summary(ds):
    if len(ds) < MIN:
        return None
    pc = lambda a, b: round(100 * a / b) if b else None
    def part(xs):
        fl = [d for d in xs if d["kind"]]
        return dict(n=len(xs), flicks=len(fl), head=pc(sum(d["first"] == "head" for d in xs), len(xs)), hit=pc(sum(bool(d["first"]) for d in xs), len(xs)), run=pc(sum(d["speed"] > RUN for d in xs), len(xs)),
                    **{k: pc(sum(d["kind"] == k for d in fl), len(fl)) for k in ("over", "under", "ok", "side")})
    some = lambda xs: part(xs) if len(xs) >= 8 else None
    fl = [d for d in ds if d["kind"]]
    return dict(part(ds), short=round(statistics.median([-d["cm"] for d in fl if d["kind"] == "under"] or [0])), still=some([d for d in ds if d["speed"] <= RUN]), moving=some([d for d in ds if d["speed"] > RUN]),
                far={k: some([d for d in ds if a <= d["m"] < b]) for k, a, b in (("ближе 10 метров", 0, 10), ("10–20 метров", 10, 20), ("дальше 20 метров", 20, 999))},
                sizes={k: some([d for d in fl if a <= d["size"] < b]) for k, a, b in (("рывок до 5°", 0, 5), ("рывок 5–10°", 5, 10), ("рывок больше 10°", 10, 999))})


def problem(s):
    """Главная ошибка: (код, заголовок, что происходит, что делать)."""
    over, under = s["over"] or 0, s["under"] or 0
    if under >= 40 and under >= 1.4 * over:
        return "under", "Жмёшь раньше, чем доводишь", f"В {under}% фликов первый патрон уходит, когда прицел ещё не дошёл до головы. Обычно не хватает {s['short']} см.", "Доведи до головы и только потом жми."
    if over >= 40 and over >= 1.4 * under:
        return "over", "Перелетаешь голову", f"В {over}% фликов прицел проскакивает голову, и первый патрон уходит за неё.", "Тормози чуть раньше, последний кусочек доводи пальцами."
    if s["run"] >= 30:
        return "run", "Стреляешь на ходу", f"В {s['run']}% стычек ты ещё бежишь, когда даёшь первый патрон.", "Нажми клавишу в обратную сторону, встань и стреляй."
    if over + under + (s["side"] or 0) >= 60:
        return "spread", "Флик каждый раз разный", f"Прицел приходит то дальше, то ближе головы: {over}% перелётов, {under}% недолётов.", "Сбавь темп и повторяй одно и то же движение."
    return "ok", "Флик ровный", f"{s['ok']}% фликов приходят прямо в голову.", "Держи точность и добавляй темп."
