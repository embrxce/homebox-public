"""Разбор фликов в KovaaK's: запись мыши с ПК (pc/aimrec.cs) + время убийств из Stats.csv.

Цели стоят на месте, поэтому точка, где цель снята, и есть цель. От неё считаются:
  первый рывок: где рука остановилась или заметно сбросила скорость в первый раз (перелёт или недолёт);
  первый патрон: куда он ушёл относительно цели, вдоль флика и поперёк.
Всё в градусах, поэтому числа не зависят от DPI и подходят к Valorant.
"""
import bisect, csv, math, re, statistics, struct, zlib
from datetime import datetime, timedelta

YAW = {"valorant": .07, "csgo": .022, "cs2": .022, "source": .022, "quake": .022, "apex": .022, "apex legends": .022, "overwatch": .0066, "overwatch 2": .0066}   # градусов на отсчёт мыши при сенсе 1
MIN_DEG = 1.5        # короче это уже не флик
NEAR = .4            # в пределах 0,4° рывок считается точным: это примерно голова с 20 метров
MIN_SHOTS = 15       # меньше фликов в попытке не разбираем
START, STOP = 8., 4.   # градусов в секунду: рука поехала, рука почти встала (как в исследованиях движений мышью)
REC = struct.Struct("<HhhB")


def read_mouse(path):
    """(начало в мс Unix, [(мс, dx, dy, событие), ...]). Оборванный файл читается до обрыва."""
    raw = zlib.decompressobj(31).decompress(path.read_bytes())
    if raw[:4] != b"AIM1":
        raise ValueError("не запись мыши")
    t, out = struct.unpack_from("<q", raw, 4)[0], []
    start = t
    for dt, dx, dy, ev in REC.iter_unpack(raw[12:12 + (len(raw) - 12) // REC.size * REC.size]):
        t += dt
        out.append((t, dx, dy, ev))
    return start, out


def read_kills(path, tz):
    """(мс Unix каждого убийства, выстрелов на цель, градусов на отсчёт мыши) из Stats.csv."""
    rows = list(csv.reader(path.read_text("utf-8-sig", "replace").splitlines()))
    end = {x[0].rstrip(":"): x[1] for x in rows if len(x) > 1 and x[0].endswith(":")}
    m = re.search(r"(\d{4}\.\d\d\.\d\d-\d\d\.\d\d\.\d\d) Stats", path.name)
    done = datetime.strptime(m[1], "%Y.%m.%d-%H.%M.%S").replace(tzinfo=tz)
    kills, shots = [], []
    for x in rows:
        if len(x) > 7 and x[0].isdigit():
            h, mi, s = x[1].split(":")
            at = done.replace(hour=int(h), minute=int(mi), second=0) + timedelta(seconds=float(s))
            if at > done + timedelta(minutes=5):   # попытка через полночь
                at -= timedelta(days=1)
            kills.append(at.timestamp() * 1000)
            shots.append(int(x[5]))
    return kills, shots, per_count(end)


def per_count(end):
    name, sens = end.get("Sens Scale", "").strip().lower(), end.get("Horiz Sens") or end.get("Sens") or ""
    try:
        sens = float(sens)
        if name.startswith("cm/360") and float(end.get("DPI", 0)) > 0:
            return 360 / (sens / 2.54 * float(end["DPI"]))
    except ValueError:
        return None
    return YAW[name] * sens if name in YAW and sens > 0 else None


def match_clicks(clicks, kills):
    """Часы KovaaK's и записи расходятся на кадр-другой: ищет сдвиг, при котором больше всего убийств попадает на клик."""
    def near(d):
        out = []
        for i, k in enumerate(kills):
            j = bisect.bisect_left(clicks, k - d)
            c = min((x for x in (j - 1, j) if 0 <= x < len(clicks)), key=lambda x: abs(clicks[x] - k + d), default=None)
            if c is not None and abs(clicks[c] - k + d) <= 30:
                out.append((i, c))
        return out
    best = max(range(-1500, 1501, 20), key=lambda d: (len(near(d)), -abs(d)))
    gaps = [kills[i] - clicks[c] for i, c in near(best)]
    return near(statistics.median(gaps)) if gaps else []


def smooth(v, w=21):
    """Три прохода скользящего среднего, почти гауссов фильтр на 11 Гц. Дрожь сенсора убирает, доводку оставляет."""
    for _ in range(3):
        s, acc, h = [0.] * len(v), 0., w // 2
        for i in range(len(v) + h):
            if i < len(v):
                acc += v[i]
            if i >= w:
                acc -= v[i - w]
            if i >= h:
                s[i - h] = acc / w
        v = s
    return v


def first_stop(v):
    """Миллисекунда, где кончился первый рывок: скорость упала почти до нуля или рука снова начала разгоняться."""
    a = next((i for i, x in enumerate(v) if x > START), None)
    if a is None:
        return None
    top, i = v[a], a
    while i < len(v):
        top = max(top, v[i])
        if top > 5 * START and v[i] < max(STOP, .08 * top):
            return a, i
        # впадина: дальше скорость растёт хотя бы на 15% пика
        if v[i] < .5 * top and i + 1 < len(v) and v[i + 1] > v[i] and max(v[i:i + 60]) > v[i] + .15 * top:
            return a, i
        i += 1
    return a, len(v) - 1


def flicks(moves, kills, deg):
    """По одному словарю на каждую снятую цель. moves: записи read_mouse за попытку с запасом."""
    if not moves or not deg:
        return []
    t0, n = moves[0][0], moves[-1][0] - moves[0][0] + 1
    if n > 1_200_000:
        return []
    dx, dy, clicks = [0.] * n, [0.] * n, []
    for t, x, y, ev in moves:
        dx[t - t0] += x * deg
        dy[t - t0] -= y * deg      # вверх это плюс
        if ev & 1:
            clicks.append(t)
    px, py, a, b = [], [], 0., 0.
    for i in range(n):
        a += dx[i]; b += dy[i]
        px.append(a); py.append(b)
    vx, vy = smooth(dx), smooth(dy)
    speed = [math.hypot(p, q) * 1000 for p, q in zip(vx, vy)]
    pairs, out = match_clicks(clicks, kills), []
    at = lambda t: (px[t - t0], py[t - t0])
    for (i, c), (j, d) in zip(pairs, pairs[1:]):
        if j != i + 1 or d <= c or clicks[d] - clicks[c] > 3000:      # между целями пропуск, разбор был бы выдумкой
            continue
        s, e, t1, t2 = at(clicks[c]), at(clicks[d]), clicks[c], clicks[d]
        size = math.dist(s, e)
        if size < MIN_DEG:
            continue
        ux, uy = (e[0] - s[0]) / size, (e[1] - s[1]) / size
        rel = lambda p: ((p[0] - e[0]) * ux + (p[1] - e[1]) * uy, (p[1] - e[1]) * ux - (p[0] - e[0]) * uy)
        w = first_stop(speed[t1 - t0:t2 - t0 + 1])
        if not w:
            continue
        land, shot = rel(at(t1 + w[1])), rel(at(clicks[c + 1]))
        out.append(dict(size=round(size, 2), angle=round(math.degrees(math.atan2(uy, ux))) % 360, land=round(land[0], 2), side=round(land[1], 2), first=d == c + 1, x=round(shot[0], 2), y=round(shot[1], 2),
                        start=w[0], move=w[1] - w[0], fix=t2 - t1 - w[1], speed=round(speed[clicks[c + 1] - t0])))
    return out


def kind(x, near=NEAR):
    return "over" if x > near else "under" if x < -near else "ok"


def summary(fs):
    """Сводка по фликам одной или нескольких попыток."""
    if len(fs) < MIN_SHOTS:
        return None
    share = lambda xs, k: round(100 * sum(kind(x) == k for x in xs) / len(xs)) if xs else None
    med = lambda xs: round(statistics.median(xs), 2) if xs else None
    land, miss = [f["land"] for f in fs], [f for f in fs if not f["first"]]
    def part(xs):
        return dict(n=len(xs), over=share([f["land"] for f in xs], "over"), under=share([f["land"] for f in xs], "under"), bias=med([f["land"] for f in xs]), first=round(100 * sum(f["first"] for f in xs) / len(xs))) if len(xs) >= 8 else None
    side = lambda f: "вправо" if f["angle"] < 45 or f["angle"] >= 315 else "вверх" if f["angle"] < 135 else "влево" if f["angle"] < 225 else "вниз"
    return dict(n=len(fs), over=share(land, "over"), under=share(land, "under"), ok=share(land, "ok"), bias=med(land), spread=med([abs(x) for x in land]),
                first=round(100 * sum(f["first"] for f in fs) / len(fs)), fix=round(statistics.median(f["fix"] for f in fs)), move=round(statistics.median(f["move"] for f in fs)),
                rush=round(100 * sum(f["speed"] > 40 for f in fs) / len(fs)), missed=len(miss), miss_over=sum(f["x"] > 0 for f in miss), miss_under=sum(f["x"] <= 0 for f in miss),
                sizes={k: part([f for f in fs if a <= f["size"] < b]) for k, a, b in (("короткие", 0, 6), ("средние", 6, 15), ("длинные", 15, 999))},
                sides={k: part([f for f in fs if side(f) == k]) for k in ("влево", "вправо", "вверх", "вниз")})


def problem(s):
    """Главная ошибка: (код, заголовок, что происходит, что делать). Правила простые, чтобы было видно, откуда вывод."""
    d = lambda x: f"{abs(x):.1f}".replace(".", ",") + "°"
    if s["over"] >= 35 and s["over"] >= 1.4 * s["under"]:
        return "over", "Перелетаешь", f"Рука проскакивает цель в {s['over']}% фликов и возвращается назад.", "Начинай тормозить раньше: пусть рывок закончится чуть до головы, а последний кусочек доведи пальцами. Ослабь хват, счёт сейчас не важен."
    if s["under"] >= 45 and s["under"] >= 1.4 * s["over"] and s["fix"] > 160:
        return "under", "Не доводишь", f"В {s['under']}% фликов рывок кончается до цели, и ещё {s['fix']} мс уходит на доводку.", "Веди одним уверенным движением прямо в голову, а не двумя короткими. Пара попыток быстрее обычного, промахи не считай."
    if s["rush"] >= 30 and s["first"] < 90:
        return "rush", "Стреляешь на ходу", f"В {s['rush']}% фликов мышь ещё едет, когда ты жмёшь.", "Дай прицелу встать, увидь его на голове и только потом жми. Это около 50 мс, а промах стоит полсекунды."
    if s["over"] + s["under"] >= 60:
        return "spread", "Рывок каждый раз разный", f"Первый рывок промахивается то дальше, то ближе, обычно на {d(s['spread'])}.", "Сбавь темп на пятую часть и повторяй одинаковое движение. Скорость вернётся сама, когда рывок станет ровным."
    return "ok", "Рывок ровный", f"{s['ok']}% фликов сразу приходят в цель.", "Держи точность и понемногу добавляй темп."
