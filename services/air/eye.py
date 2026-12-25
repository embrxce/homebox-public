"""Глаз: читает цифры с экрана очистителя Kärcher AF 30 камерой ноутбука.

Кадры живут только в памяти: на диск, в журнал и в сеть они не попадают. Наружу выходят три числа.
Экран ищется по светящейся рамке, цифры на нём семисегментные, поэтому хватает яркости в нужных точках.
"""
import fcntl, math, os, struct, subprocess, threading
from operator import mul

W, H = 640, 480
CAMERA = os.environ.get("CAMERA", "")   # пусто: глаз выключен
EXPOSURES = (20, 100, 5)                # экран светится сам, короткая выдержка гасит комнату. На 20 мелкие цифры чётче всего
AUTO, EXPOSURE, SET = 0x9A0901, 0x9A0902, 0xC008561C    # номера настроек из linux/v4l2-controls.h и VIDIOC_S_CTRL
SEGMENTS = {0: "abcdef", 1: "bc", 2: "abged", 3: "abgcd", 4: "fgbc", 5: "afgcd", 6: "afgedc", 7: "abc", 8: "abcdefg", 9: "abcdfg"}
SHIFTS = (-1.5, -0.75, 0, 0.75, 1.5)      # пиксели
ALIKE, APART = 0.5, 0.04                 # наименьшее сходство с образцом и отрыв от второго кандидата
# Места цифр в долях экрана: (x середины, y середины, полширины, полвысоты). Полразмера до середины крайних сегментов.
BIG = [(u, 0.255, 0.057, 0.082) for u in (0.345, 0.522, 0.697)]
TEMP = [(u, 0.525, 0.026, 0.041) for u in (0.242, 0.329)]
HUMID = [(u, 0.525, 0.026, 0.041) for u in (0.621, 0.708)]


def find_screen(px):
    """Углы светящейся рамки (лево-верх, право-верх, лево-низ, право-низ) или None."""
    for bright in (200, 140, 90, 50):
        best, seen = None, bytearray(W * H)
        on = bytes(v >= bright for v in px)
        if sum(on) > 0.4 * W * H:
            break               # светло всё вокруг, рамку от комнаты не отличить
        start = on.find(1)
        while start >= 0:
            if not seen[start]:
                stack, spot = [start], []
                seen[start] = 1
                while stack:
                    i = stack.pop()
                    spot.append(i)
                    x = i % W
                    for j in (i - 1 if x else -1, i + 1 if x < W - 1 else -1, i - W, i + W):
                        if 0 <= j < W * H and on[j] and not seen[j]:
                            seen[j] = 1
                            stack.append(j)
                xs, ys = [i % W for i in spot], [i // W for i in spot]
                w, h = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
                if w >= 70 and 0.65 < w / h < 1 and len(spot) < 0.3 * w * h and (not best or w * h > best[0]):
                    best = (w * h, spot, min(xs), min(ys), w, h)
            start = on.find(1, start + 1)
        if best and (c := corners(*best[1:])):
            return c
    return None


def corners(spot, x0, y0, w, h):
    """Края рамки меряются на четверти и трёх четвертях стороны, углы получаются продолжением: сами они скруглены."""
    rows, cols = {}, {}
    for i in spot:
        rows.setdefault(i // W, []).append(i % W)
        cols.setdefault(i % W, []).append(i // W)

    def side(lines, at, pick):
        got = sorted(pick(lines[k]) for k in range(round(at) - 3, round(at) + 4) if k in lines)
        return got[len(got) // 2] if got else None
    a, b, c, d = y0 + h * 0.3, y0 + h * 0.7, x0 + w * 0.3, x0 + w * 0.7
    edge = [side(rows, a, min), side(rows, b, min), side(rows, a, max), side(rows, b, max), side(cols, c, min), side(cols, d, min), side(cols, c, max), side(cols, d, max)]
    if None in edge or edge[2] - edge[0] < 0.8 * w or edge[6] - edge[4] < 0.8 * h:
        return None         # не замкнутая рамка, а что-то похожее
    left, right, top, low = ((edge[k], (edge[k + 1] - edge[k]) / span) for k, span in ((0, b - a), (2, b - a), (4, d - c), (6, d - c)))

    def cross(v, u):        # v: x как функция y, u: y как функция x
        y = (u[0] + u[1] * (v[0] - v[1] * a - c)) / (1 - u[1] * v[1])
        return v[0] + v[1] * (y - a), y
    return cross(left, top), cross(right, top), cross(left, low), cross(right, low)


def stroke(x, y, seg):
    """Насколько точка цифры освещена отрезком: 1 на нём, плавно гаснет в стороны. Единица длины: полширины и полвысоты цифры."""
    ax, ay, bx, by = LINES[seg]
    dx, dy = max(ax - x, 0, x - bx), max(ay - y, 0, y - by) * 1.6      # цифра в 1,6 раза выше своей ширины
    return math.exp(-(dx * dx + dy * dy) / 0.09)


def unit(v):
    """Вектор без среднего и длиной 1: сравнение не зависит от яркости экрана."""
    m = sum(v) / len(v)
    size = math.sqrt(sum((x - m) ** 2 for x in v))
    return [(x - m) / size for x in v] if size > 1e-6 else [0] * len(v)


GRID = [(x / 4, y / 6) for y in range(-8, 9) for x in range(-5, 6)]     # точки, в которых цифра сравнивается с образцом
LINES = {"a": (-0.6, -1, 0.6, -1), "g": (-0.6, 0, 0.6, 0), "d": (-0.6, 1, 0.6, 1), "f": (-1, -0.8, -1, -0.2), "b": (1, -0.8, 1, -0.2), "e": (-1, 0.2, -1, 0.8), "c": (1, 0.2, 1, 0.8)}
SAMPLES = {n: unit([max(stroke(x, y, s) for s in segs) for x, y in GRID]) for n, segs in SEGMENTS.items()}


def light(px, x, y):
    """Яркость в точке с дробными координатами. Корень приближает тусклые отрезки к ярким."""
    i, j = int(x), int(y)
    if not (0 <= i < W - 1 and 0 <= j < H - 1):
        return 0
    fx, fy, k = x - i, y - j, j * W + i
    return math.sqrt((1 - fy) * ((1 - fx) * px[k] + fx * px[k + 1]) + fy * ((1 - fx) * px[k + W] + fx * px[k + W + 1]))


def digit(px, box, place, dx, dy):
    """[(сходство, цифра)] от лучшей к худшей. Сходство 1: рисунок совпал с образцом полностью."""
    (ax, ay), (bx, by), (cx, cy), (ex, ey) = box
    pu, pv, w, h = place
    got = []
    for x, y in GRID:
        u, v = pu + x * w, pv + y * h
        got.append(light(px, (1 - v) * ((1 - u) * ax + u * bx) + v * ((1 - u) * cx + u * ex) + dx, (1 - v) * ((1 - u) * ay + u * by) + v * ((1 - u) * cy + u * ey) + dy))
    if max(got) - min(got) < 4:
        return [(0, 0), (0, 0)]
    got = unit(got)
    return sorted(((sum(map(mul, got, s)), n) for n, s in SAMPLES.items()), reverse=True)


def number(px, box, places):
    """Число или None. Рамка находится с точностью до пикселя, поэтому пробуются небольшие сдвиги."""
    best = (0, None)
    for dx in SHIFTS:
        for dy in SHIFTS:
            got = [digit(px, box, p, dx, dy) for p in places]
            best = max(best, (sum(g[0][0] for g in got), got), key=lambda b: b[0])
    if not best[1] or any(g[0][0] < ALIKE or g[0][0] - g[1][0] < APART for g in best[1]):
        return None         # не похоже на цифру или похоже сразу на две
    return int("".join(str(g[0][1]) for g in best[1]))


def read_screen(px):
    """{'pm', 'temp', 'hum'} по серому кадру 640x480 или None, если экрана или пыли не видно."""
    box = find_screen(px)
    pm = box and number(px, box, BIG)
    if pm is None:
        return None
    return {"pm": pm, "temp": number(px, box, TEMP), "hum": number(px, box, HUMID)}


def frames(exposure):
    """Два кадра с заданной выдержкой. Камера принимает её, только когда съёмка уже идёт и переключена с автомата заново."""
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-f", "v4l2", "-video_size", f"{W}x{H}", "-i", CAMERA, "-pix_fmt", "gray", "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    kill = threading.Timer(30, p.kill)
    kill.start()
    fd = None

    def frame(skip):
        for _ in range(skip + 1):
            px = p.stdout.read(W * H)
            if len(px) < W * H:
                raise OSError("камера не отдаёт кадры")
        return px

    def tune(name, value):
        fcntl.ioctl(fd, SET, struct.pack("Ii", name, value))
    try:
        frame(20)
        fd = os.open(CAMERA, os.O_RDWR)
        for name, value in ((AUTO, 3), (AUTO, 1), (EXPOSURE, exposure)):
            tune(name, value)
        return [frame(40), frame(10)]
    finally:
        if fd is not None:
            try:
                tune(AUTO, 3)
            except OSError:
                pass
            os.close(fd)
        kill.cancel()
        p.kill()
        p.wait()
        p.stdout.close()


def look():
    """Прочитать экран сейчас. Два кадра подряд должны сойтись. None: экрана не видно. OSError: нет камеры."""
    out = None
    for exposure in EXPOSURES:
        a, b = (read_screen(px) for px in frames(exposure))
        if not (a and b and abs(a["pm"] - b["pm"]) <= max(3, b["pm"] // 10)):
            continue
        got = {k: b[k] if k == "pm" or a[k] is not None and b[k] is not None and abs(a[k] - b[k]) <= 1 else None for k in b}
        out = got if out is None else {k: got[k] if v is None else v for k, v in out.items()}
        if None not in out.values():
            break                   # чего не хватает, ищем на следующей выдержке
    return out
