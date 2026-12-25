#!/usr/bin/env python3
"""Аквариум программ на homebox: крутит мир из aquarium.c и показывает его на порту 8120.

  aquarium.py            мир, страница и погода
  aquarium.py publish    отправить снимок для сайта в homelab-status (зовёт таймер)

Погода настоящая: нагрелся homebox, у программ засуха; пропал интернет, у них зима.
Пока страницу никто не смотрит, мир идёт в двадцать раз быстрее. Когда смотрят, замедляется, чтобы было видно отдельные рождения.
"""
import collections, ctypes as C, gzip, json, math, os, re, signal, subprocess, sys, tempfile, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from fate import EONS, LAWS, Fate
from game import PARTS, Bite, Game, parts_of

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("AQ_DATA", Path.home() / ".local/share/aquarium"))
LIB = os.environ.get("AQ_LIB", HERE / "libaquarium.so")
PORT = int(os.environ.get("AQ_PORT", 8120))
PING_LOG = Path(os.environ.get("PING_LOG", "/var/log/pinglog.log"))
THERMAL = Path(os.environ.get("AQ_THERMAL", "/sys/class/thermal"))
KEY = Path(os.environ.get("LIVE_KEY", Path.home() / ".config/livestatus/key"))
KNOWN = Path(os.environ.get("LIVE_KNOWN", Path.home() / "apps/livestatus/known_hosts"))
REMOTE = os.environ.get("LIVE_REMOTE", "git@github.com:YOUR_GITHUB/homelab-status.git")
BRANCH = "aquarium"                          # своя ветка: status.json в main не задеваем
SLOW, CALM, IDLE, FAST = 45_000, 180_000, 900_000, 1_500_000   # команд в секунду: пока смотрят; никто не смотрит, но жарко; никто не смотрит; по кнопке «Ускорить»
WARM = 72                                    # градусов: с этого порога мир без зрителей не разгоняем
SAVE_EVERY = 1800                            # диск один и старый, пишем редко
HOT, COOL = 82, 74                           # градусы: началась засуха, можно снова
SHOWN = 8                                    # с такого числа живых род виден в истории
SIDE, N, MAXC, MAXS, MAXLEN = 512, 512 * 512, 16384, 8192, 240


# ---------- мир ----------
class Out(C.Structure):
    _fields_ = [("uid", C.c_uint32), ("start", C.c_int32), ("size", C.c_uint16), ("species", C.c_uint16), ("host", C.c_uint16),
                ("dsize", C.c_uint16), ("dstart", C.c_int32), ("parts", C.c_uint32)]


class OutS(C.Structure):
    _fields_ = ([(k, C.c_uint32) for k in ("id", "parent", "genus", "alive", "peak", "births", "gen")] + [("hue", C.c_float)]
                + [(k, C.c_double) for k in ("born", "died", "own", "alien", "kin", "taken")]
                + [("slot", C.c_uint16), ("len", C.c_uint16), ("code", C.c_uint8 * MAXLEN)])


class OutC(C.Structure):
    _fields_ = [(k, C.c_uint32) for k in ("uid", "age", "births", "errors", "wrote", "dsize", "size", "start", "species", "steps")]


class Step(C.Structure):
    _fields_ = [("owner", C.c_uint32), ("off", C.c_int32)]


class OutW(C.Structure):
    _fields_ = ([("age", C.c_double)] + [(k, C.c_uint32) for k in ("round", "alive", "births", "deaths", "stolen", "seeded", "dry_left", "winter")]
                + [(k, C.c_float) for k in ("dry_x", "dry_y", "dry_r")] + [("used", C.c_uint32), ("genomes", C.c_uint32), ("lagoon", C.c_int32)])


def load_lib(path=LIB):
    lib = C.CDLL(str(path))
    lib.aq_size.restype = lib.aq_room.restype = C.c_size_t
    lib.aq_hero.argtypes = [C.c_void_p, C.c_uint32]
    lib.aq_odds.argtypes = lib.aq_bite.argtypes = [C.c_void_p, C.c_uint32, C.c_uint32]
    lib.aq_food.argtypes, lib.aq_food.restype = [C.c_void_p, C.c_uint32, C.c_int], C.c_uint32
    lib.aq_move.argtypes = [C.c_void_p, C.c_uint32, C.c_float, C.c_float, C.c_float]
    lib.aq_child.argtypes, lib.aq_child.restype = [C.c_void_p, C.c_uint32, C.c_char_p, C.c_int], C.c_uint32
    lib.aq_crash.argtypes, lib.aq_beast.argtypes, lib.aq_slay.argtypes = lib.aq_move.argtypes, lib.aq_hero.argtypes, lib.aq_hero.argtypes
    lib.aq_law.argtypes = lib.aq_burst.argtypes = [C.c_void_p, C.c_int]
    lib.aq_eon.argtypes = [C.c_void_p, C.c_float, C.c_float, C.c_int]
    lib.aq_freaks.argtypes, lib.aq_freaks.restype = [C.c_void_p], C.c_uint32
    lib.aq_feed.argtypes = [C.c_void_p, C.c_char_p, C.c_int]
    lib.aq_terror.argtypes, lib.aq_terror.restype = [C.c_void_p, C.c_char_p, C.c_void_p], C.c_uint32
    lib.aq_trial.argtypes = [C.c_void_p, C.c_char_p, C.c_int]
    lib.aq_init.argtypes = [C.c_void_p, C.c_uint64]
    lib.aq_step.argtypes, lib.aq_step.restype = [C.c_void_p, C.c_double], C.c_double
    lib.aq_drought.argtypes = [C.c_void_p, C.c_float, C.c_float, C.c_float, C.c_int]
    lib.aq_meteor.argtypes = [C.c_void_p, C.c_float, C.c_float, C.c_float]
    lib.aq_release.argtypes = [C.c_void_p, C.c_char_p, C.c_int, C.c_float, C.c_float, C.c_int]
    lib.aq_watch.argtypes = [C.c_void_p, C.c_uint32, C.c_void_p, C.c_void_p]
    for f in (lib.aq_check, lib.aq_creatures, lib.aq_world, lib.aq_species, lib.aq_winter, lib.aq_place, lib.aq_bites, lib.aq_wake):
        f.argtypes = None
    return lib


GENUS = "Мар Тел Лор Вен Кор Сал Нер Дор Фил Гал Арт Бел Рин Тар Лам Орн Вал Мер Сор Тор Пел Лир Эр Ант Кам Стел Ном Фер Глор Аст Див Ил".split()
GENUS_EN = "Mar Tel Lor Ven Cor Sal Ner Dor Phil Gal Art Bel Rin Tar Lam Orn Val Mer Sor Tor Pel Lyr Er Ant Cam Stel Nom Fer Glor Ast Div Il".split()
MID, MID_EN = "ав ен ин ор ел ид ар ом".split(), "av en in or el id ar om".split()
END, END_EN = "ия ис а ея".split(), "ia is a ea".split()
KIND = "тал кор мент вел лав нор терр дим пал гран монт серв рив сол торр верн лит мар сид крис".split()
KIND_EN = "tal cor ment vel lav nor terr dim pal gran mont serv riv sol torr vern lit mar sid cris".split()
TAIL, TAIL_EN = "ис ум енс ата ина ея".split(), "is um ens ata ina ea".split()


def name(genus, sid):
    """Имя из номера: у родственников общее первое слово. Смысла в нём нет, это только чтобы отличать."""
    a, b = (genus * 2654435761 & 0xFFFFFFFF) >> 8, (sid * 2246822519 & 0xFFFFFFFF) >> 8
    pick = lambda n, *parts: "".join(p[n // d % len(p)] for p, d in parts)
    return (pick(a, (GENUS, 1), (MID, 32), (END, 256)) + " " + pick(b, (KIND, 1), (TAIL, 20)),
            pick(a, (GENUS_EN, 1), (MID_EN, 32), (END_EN, 256)) + " " + pick(b, (KIND_EN, 1), (TAIL_EN, 20)))


def hilbert(d):
    """Ячейка памяти -> место в квадрате, как hilbert() в aquarium.c."""
    x = y = 0
    s = 1
    while s < SIDE:
        rx, ry = d >> 1 & 1, (d ^ d >> 1) & 1
        if not ry:
            if rx:
                x, y = s - 1 - x, s - 1 - y
            x, y = y, x
        x, y, d, s = x + s * rx, y + s * ry, d >> 2, s * 2
    return x, y


DIGITS = "0123456789abcdefghijklmnopqrstuv"      # программа строкой: одна команда, один знак
MINLEN, COPIES, CLANS = 12, 8, 12


def role(s):
    """Чем вид живёт. Считается по делу: чьим кодом скопированы его потомки."""
    copied = s.own + s.alien + s.kin
    if copied and s.taken * s.len > 0.15 * copied:
        return "thief"
    if copied and s.alien > 0.5 * copied:
        return "parasite"
    if s.alive and parts_of(s.code[:s.len])[0]:
        return "hunter"
    return "social" if copied and s.kin > 0.5 * copied else "free"


def oddity(code):
    """Насколько тело необычное: части тела и команды, из которых planet.js делает головы, глаза и ноги."""
    n = collections.Counter(code)
    return 2 * sum(parts_of(code)) + 4 * max(0, n[31] + n[23] - 3) + 3 * max(0, n[30] - 1) + abs(n[5] - 5) + abs(n[20] + n[21] + n[22] - 6) + abs(len(code) - 80) / 12


class Tank:
    def __init__(self, lib, data=DATA, seed=None):
        self.lib, self.dir, self.lock = lib, Path(data), threading.RLock()
        self.w, self.size = C.create_string_buffer(lib.aq_room()), lib.aq_size()
        self._out, self._outs = (Out * MAXC)(), (OutS * MAXS)()
        self.note = {"v": 2, "history": [], "log": [], "book": {}, "started": time.time(), "flags": {}}
        self.watched = self.fast = 0
        self.kin = {}                            # вид -> номер моего рода, 0 если чужой
        self.weather = {"temp": None, "offline": False}
        self.game, self.fate = Game(self), Fate(self)
        if not self.load():
            lib.aq_init(self.w, C.c_uint64(seed or int.from_bytes(os.urandom(4), "big")))
            self.say("start")

    # --- диск ---
    def load(self):
        for tag in ("", ".old"):
            try:
                raw = gzip.decompress((self.dir / f"world.gz{tag}").read_bytes())
                note = json.loads(gzip.decompress((self.dir / f"note.gz{tag}").read_bytes()))
            except (OSError, EOFError, ValueError):
                continue
            if len(raw) != self.size:
                print("сохранение от другой версии мира, начинаю новый", file=sys.stderr)
                continue
            C.memmove(self.w, raw, len(raw))
            if bad := self.lib.aq_check(self.w):
                print(f"сохранение{tag} повреждено, код {bad}", file=sys.stderr)
                continue
            if note.get("v") != 2:                                       # раньше история считалась по видам, а не по родам
                note |= {"v": 2, "history": [], "book": {}}
            self.lib.aq_wake(self.w)
            self.note = note
            if note.get("game"):
                note["game"]["asleep"] = 1
            self.fate.wake()
            return True
        # Непонятное сохранение не затираем, а откладываем в сторону.
        for f in self.dir.glob("*.gz"):
            f.rename(f.with_name(f"{f.name}.bad-{int(time.time())}"))
        return False

    def save(self):
        with self.lock:
            raw, note = C.string_at(self.w, self.size), json.dumps(self.note, ensure_ascii=False).encode()
        self.dir.mkdir(parents=True, exist_ok=True)
        new = []
        for n, blob in (("world.gz", raw), ("note.gz", note)):
            t = self.dir / (n + ".tmp")
            with open(t, "wb") as f:
                f.write(gzip.compress(blob, 3))
                f.flush()
                os.fsync(f.fileno())
            new.append((t, self.dir / n))
        for t, f in new:
            if f.exists():
                f.replace(f.with_name(f.name + ".old"))
            t.replace(f)

    # --- чтение мира ---
    def world(self):
        o = OutW()
        self.lib.aq_world(self.w, C.byref(o))
        return {k: getattr(o, k) for k, _ in OutW._fields_}

    def species(self, floor=1):
        n = self.lib.aq_species(self.w, self._outs, floor)
        return [self._outs[i] for i in range(n)]

    def clan(self, s, by):
        """Чей это потомок: id вида, выпущенного с руки, или 0. Вымершие предки остаются в летописи мира, поэтому цепочка цела."""
        mine, path, sid = {m["id"] for m in self.note.get("mine", [])}, [], s.id
        while sid not in self.kin:
            path.append(sid)
            if sid in mine:
                self.kin[sid] = sid
                break
            p = by.get(sid)
            if not p or not p.parent:
                self.kin[sid] = 0
                break
            sid = p.parent
        for p in path:
            self.kin[p] = self.kin[sid]
        return self.kin[s.id]

    def brief(self, s):
        ru, en = name(s.genus, s.id)
        return {"genus": s.genus, "code": "".join(DIGITS[c] for c in s.code[:s.len]), "id": s.id, "slot": s.slot, "ru": ru, "en": en, "len": s.len, "role": role(s), "hue": round(s.hue, 3), "alive": s.alive,
                "peak": s.peak, "births": s.births, "gen": s.gen, "parent": s.parent}

    def crowd(self):
        n = self.lib.aq_creatures(self.w, self._out)
        return list((Out * n).from_buffer_copy(C.string_at(self._out, n * C.sizeof(Out))))

    def slot_id(self, slot):
        return next((s.id for s in self.species(0) if s.slot == slot), 0)

    @staticmethod
    def spot(cell):
        return hilbert(cell)

    def apart(self, a, b):
        return math.dist(hilbert(a), hilbert(b))

    def creatures(self):
        n = self.lib.aq_creatures(self.w, self._out)
        return n, C.string_at(self._out, n * C.sizeof(Out))

    def state(self):
        with self.lock:
            every = self.species()
            live = [self.brief(s) for s in every if s.alive]
            mine = self.clans(every)
            strange = {m["id"] for m in mine if m.get("alien")}
            for b in live:
                if root := self.kin.get(b["id"]):
                    b["mine"] = root
                    if root in strange:
                        b["alien"] = 1
            game, bites = self.game.look(), (Bite * 64)()
            last = self.lib.aq_bites(self.w, bites)
            n, raw = self.creatures()
            return ({"game": game, "fate": self.fate.sheet(), "bites": sorted([b.n, b.hunter, b.prey, b.won] for b in bites if b.n and b.n > last - 40),
                     "world": self.world(), "species": live, "mine": mine, "weather": self.weather, "started": self.note["started"], "log": self.note["log"][-30:],
                     "ticks": len(self.note["history"]), "last": self.note["history"][-1][0] if self.note["history"] else 0}, raw)

    def clans(self, every):
        """Мои роды: сколько потомков живо сейчас, сколько видов от них пошло."""
        mine = self.note.get("mine", [])
        if not mine:
            return []
        if len(self.kin) > 4 * MAXS:
            self.kin = {}
        by, tally = {s.id: s for s in every}, {m["id"]: [0, 0] for m in mine}
        for s in every:
            root = self.clan(s, by) if s.alive else 0
            if root in tally:
                tally[root][0] += s.alive
                tally[root][1] += 1
        for m in mine:
            m["alive"], m["kinds"] = tally[m["id"]]
            m["peak"] = max(m.get("peak", 0), m["alive"])
            if not m["alive"] and not m.get("end"):
                m["end"] = int(time.time())
                self.say("lost", id=m["id"], ru=m["name"], en=m["name"], peak=m["peak"], days=round((m["end"] - m["t"]) / 86400, 1))
        return mine

    def release(self, code, title, x, y, copies=COPIES):
        with self.lock:
            sid = self.lib.aq_release(self.w, bytes(code), len(code), x, y, copies)
            if sid <= 0:
                return sid
            self.enlist(sid, title, len(code), copies)
            self.say("release", id=sid, ru=title, en=title, len=len(code))
            self.game.adopt(sid, title)                                      # выпустил своих: сага теперь про них
            return sid

    def enlist(self, sid, title, size, alive, **kw):
        """Взять род на учёт: от него считаются потомки и для него пишется летопись."""
        old, playing = self.note.get("mine", []), (self.game.g or {}).get("root")
        self.note["mine"] = [{"id": sid, "name": title, "t": int(time.time()), "len": size, "alive": alive, "kinds": 1, "peak": alive, **kw}] + [m for i, m in enumerate(old) if i < CLANS - 1 or m["id"] == playing]
        self.kin = {}

    def watch(self, uid):
        """Одна программа вблизи: что она исполняла, команда за командой, и чьи это были команды."""
        with self.lock:
            o, steps = OutC(), (Step * 4096)()
            if not self.lib.aq_watch(self.w, uid, C.byref(o), steps):
                return None
            n = o.steps
            return {k: getattr(o, k) for k, _ in OutC._fields_[:8]} | {"trace": [[steps[i].owner, steps[i].off] for i in range(max(0, n - 400), n)]}

    def history(self):
        with self.lock:
            return {"points": self.note["history"], "book": self.note["book"], "log": self.note["log"]}

    def card(self, sid):
        """Вид целиком: его программа, предки до самого первого и заметные потомки."""
        with self.lock:
            by = {s.id: s for s in self.species(0)}
            if sid not in by:
                return None
            s, line = by[sid], []
            p = by.get(s.parent)
            while p and len(line) < 4000:
                line.append(p)
                p = by.get(p.parent)
            copied = s.own + s.alien + s.kin or 1
            kids = sorted((k for k in by.values() if k.parent == sid), key=lambda k: -k.peak)[:6]
            step = max(1, len(line) // 10)
            return {**self.brief(s), "alien": round(s.alien / copied, 3), "stolen": round(s.taken * s.len / copied, 3),
                    "line": [self.brief(p) for i, p in enumerate(line) if i < 3 or i % step == 0 or i == len(line) - 1], "depth": len(line),
                    "kids": [self.brief(k) for k in kids]}

    # --- летопись ---
    def say(self, kind, **kw):
        self.note["log"] = (self.note["log"] + [{"t": int(time.time()), "kind": kind, **kw}])[-400:]

    def sample(self, now=None):
        """Раз в минуту: какой род сколько занимает. Старое прореживаем, чтобы восемь месяцев помещались в 900 точек."""
        now = int(now or time.time())
        with self.lock:
            live = [s for s in self.species() if s.alive]
            total = sum(s.alive for s in live) or 1
            pest = sum(s.alive for s in live if role(s) == "parasite") / total
            book, flags = self.note["book"], self.note["flags"]
            herd = collections.defaultdict(list)
            for s in live:
                herd[-s.genus if role(s) == "parasite" else s.genus].append(s)      # паразиты рода идут отдельной полосой, с минусом
            count = {k: n for k, v in herd.items() if (n := sum(s.alive for s in v)) >= SHOWN}
            for k in count:
                top = max(herd[k], key=lambda s: s.alive)
                ru, en = (x.split()[0] for x in name(top.genus, top.id))
                old = book.get(str(k), {})
                book[str(k)] = {"ru": ru, "en": en, "hue": old.get("hue", round(top.hue, 3)), "role": role(top), "len": top.len, "top": top.id}
            self.note["history"].append([now, total, round(pest, 3), count])
            self.chronicle(live, total, pest, flags, now)
            h = self.note["history"]
            if len(h) > 900:
                self.note["history"] = h[:600:2] + h[600:]
                kept = {str(k) for p in self.note["history"] for k in p[3]}
                self.note["book"] = {k: v for k, v in book.items() if k in kept}

    def chronicle(self, live, total, pest, flags, now):
        self.clans(self.species())
        who = lambda s: dict(zip(("ru", "en"), name(s.genus, s.id)), id=s.id, len=s.len)
        if pest > 0.08 and not flags.get("plague"):
            top = max((s for s in live if role(s) == "parasite"), key=lambda s: s.alive)
            flags["plague"] = 1
            self.say("plague", share=round(pest, 2), **who(top))
        elif pest < 0.015 and flags.get("plague"):
            flags["plague"] = 0
            self.say("cured")
        king = max(live, key=lambda s: s.alive, default=None)
        if king and king.alive > 0.3 * total and flags.get("king") != king.id:
            flags["king"] = king.id
            self.say("king", share=round(king.alive / total, 2), **who(king))
        solid = [s for s in live if s.alive >= 40]
        for s in solid:
            if s.len > flags.get("longest", 80) * 1.2:
                flags["longest"] = s.len
                self.say("longest", **who(s))
            if s.len < flags.get("shortest", 80) * 0.85:
                flags["shortest"] = s.len
                self.say("shortest", **who(s))
        fresh = [s for s in live if 12 <= s.alive and s.id > flags.get("odd_id", 0) and s.gen > 3]
        if fresh and now - flags.get("odd_t", 0) > 2400:                       # самый непохожий на первого предка из новых, не чаще раза в сорок минут
            top = max(fresh, key=lambda s: oddity(s.code[:s.len]))
            if (score := oddity(top.code[:top.len])) > flags.get("odd", 0) * .8:
                flags |= {"odd": score, "odd_t": now, "odd_id": max(s.id for s in live)}
                self.say("monster", **who(top))
        w = self.world()
        if w["lagoon"] != flags.get("lagoon", -1):
            self.say("lagoon", quarter=w["lagoon"])
        flags["lagoon"], seeded = w["lagoon"], w["seeded"]
        if seeded > flags.get("seeded", 1):
            self.say("reseed")
        flags["seeded"] = seeded

    # --- бедствия ---
    def drought(self, x, y, real=False):
        with self.lock:
            self.lib.aq_drought(self.w, x, y, 120.0, 400)
            self.say("drought", x=round(x), y=round(y), real=real)

    def meteor(self, x, y):
        with self.lock:
            dead = self.lib.aq_meteor(self.w, x, y, 70.0)
            self.say("meteor", x=round(x), y=round(y), dead=dead)
            return dead

    def set_weather(self, temp, offline):
        with self.lock:
            f = self.note["flags"]
            if temp is not None:
                f["hot"] = f.get("hot", 0) + 1 if temp >= HOT else 0
                if f["hot"] >= 5 and not f.get("dry"):                       # пять минут подряд, а не случайный скачок
                    f["dry"] = 1
                    a = int.from_bytes(os.urandom(2), "big")
                    self.drought(a % SIDE, a // 128, real=True)
                elif temp <= COOL:
                    f["dry"] = 0
            if offline != bool(self.world()["winter"]):
                self.lib.aq_winter(self.w, int(offline))
                self.say("winter" if offline else "spring")
            self.weather = {"temp": temp, "offline": offline}


# ---------- погода ----------
def temperature():
    best = None
    for z in THERMAL.glob("thermal_zone*"):
        try:
            if (z / "type").read_text().strip() in ("x86_pkg_temp", "coretemp"):
                best = int((z / "temp").read_text()) // 1000
        except (OSError, ValueError):
            pass
    return best


def offline():
    """Нет интернета, если в последней минуте журнала пинга потеряны оба адреса снаружи. Своих запросов не делаем."""
    try:
        with open(PING_LOG, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 4000))
            tail = f.read().decode("utf-8", "replace")
    except OSError:
        return False
    last = {m[1]: float(m[2]) for m in re.finditer(r" (8\.8\.8\.8|1\.1\.1\.1) loss=([\d.]+)%", tail)}
    return len(last) == 2 and min(last.values()) >= 100


# ---------- ход времени ----------
def run(tank, stop):
    minute, saved, turn, beat = 0.0, time.time(), 0.0, 0.0
    while not stop.is_set():
        now, t0 = time.time(), time.perf_counter()
        fast, watched = now - tank.fast < 4, now - tank.watched < 4
        tick = 0.1 if fast or watched else 0.5
        with tank.lock:
            tank.lib.aq_step(tank.w, (FAST if fast else SLOW if watched else CALM if (tank.weather["temp"] or 0) >= WARM else IDLE) * tick)
        if now - beat >= 1:
            beat = now
            tank.fate.turn(watched)
        if now - turn >= (6 if watched else 3):                      # без зрителей мир идёт быстрее, и глава рода ходит чаще
            turn = now
            tank.game.turn()
        pause = max(0.02, tick - (time.perf_counter() - t0))
        if now - minute >= 60:
            minute = now
            tank.set_weather(temperature(), offline())
            tank.sample(now)
        if now - saved >= SAVE_EVERY:
            saved = now
            try:
                tank.save()
            except OSError as e:
                print("не сохранилось:", e, file=sys.stderr)
        stop.wait(pause)
    tank.save()


# ---------- запись для сайта ----------
def film(tank, frames=40, step=1.0, sleep=time.sleep):
    """Снимок поля и сорок секунд жизни после него: кто родился, кто умер. На сайте это проигрывается по кругу."""
    def look():
        head, raw = tank.state()
        id_of = {s["slot"]: s["id"] for s in head["species"]}
        out = {}
        for c in (Out * (len(raw) // C.sizeof(Out))).from_buffer_copy(raw):
            out[c.uid] = (c.start, c.size, id_of[c.species], 0)
            if c.dsize:
                out[f"{c.uid}:{c.dstart}"] = (c.dstart, c.dsize, id_of[c.species], 1)      # зародыш
        return head, out
    tank.watched = time.time()
    head, first = look()
    known, order, cast = {}, [], {s["id"]: s for s in head["species"]}
    def pack(items):
        flat = []
        for start, size, sid, bud in items:
            if sid not in known:
                known[sid] = len(order)
                order.append(sid)
            flat += [start, size, known[sid], bud]
        return flat
    number = {uid: i for i, uid in enumerate(first)}
    total = len(number)
    start, prev, steps = pack(first.values()), first, []
    for _ in range(frames):
        tank.watched = time.time()
        sleep(step)
        h, cur = look()
        cast.update((s["id"], s) for s in h["species"])
        fresh = [u for u in cur if u not in prev]
        for u in fresh:                                              # зародыш на том же месте может появиться второй раз, номер у него новый
            number[u] = total
            total += 1
        steps.append([[number[u] for u in prev if u not in cur], pack(cur[u] for u in fresh)])
        prev = cur
    keep = ("id", "genus", "code", "ru", "en", "len", "role", "hue", "alive", "gen")
    # Блок на сайте обновляется отдельно и слова hunter может ещё не знать, поэтому хищник отмечен вторым полем.
    old = lambda s: {**s, "role": "free", "hunter": 1} if s["role"] == "hunter" else s
    return head, {"step_ms": int(step * 1000), "start": start, "steps": steps, "species": [old({k: cast[i][k] for k in keep}) for i in order]}


def snapshot(tank, **kw):
    head, movie = film(tank, **kw)
    h, w = tank.history(), head["world"]
    pts = h["points"][::max(1, len(h["points"]) // 160)]
    used = {str(k) for p in pts for k in p[3]}
    return {"schema": 1, "at": int(time.time()), "started": int(head["started"]), "every_s": 1200,
            "world": {k: w[k] for k in ("age", "alive", "births", "deaths", "stolen", "lagoon")}, "film": movie,
            "history": pts, "book": {k: {f: v[f] for f in ("ru", "en", "len", "hue")} | {"role": "free" if v["role"] == "hunter" else v["role"]} for k, v in h["book"].items() if k in used},
            "log": [x for x in h["log"] if x["kind"] in PUBLIC and not x.get("real")][-12:]}


# Про обрывы и жару в доме посторонним знать не нужно, поэтому погода на сайт не уходит. Имена родов и вмешательства тоже.
PUBLIC = {"start", "king", "plague", "cured", "longest", "shortest", "meteor", "drought", "lagoon", "reseed"}
SECRET = re.compile(r"\d{1,3}(\.\d{1,3}){3}|\.ts\.net|([0-9a-f]{2}:){5}[0-9a-f]{2}|@|/home/|/srv/", re.I)


def publish():
    """Обрыв Wi-Fi не повод для алерта: сбоем считаем шесть часов неудач подряд и сообщаем один раз."""
    count = DATA / "publish-failed"
    try:
        push()
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as e:
        n = int(count.read_text()) + 1 if count.exists() else 1
        DATA.mkdir(parents=True, exist_ok=True)
        count.write_text(str(n))
        print(f"не отправлено ({n} подряд): {e}", file=sys.stderr)
        return 1 if n == 18 else 0
    count.unlink(missing_ok=True)
    return 0


def push():
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/snapshot", timeout=120) as r:
        text = r.read().decode()
    json.loads(text)
    if SECRET.search(text):
        raise RuntimeError("не отправляю: в данных есть лишнее")
    env = {**os.environ, "GIT_SSH_COMMAND": f"ssh -i '{KEY}' -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=15 "
                                            f"-o StrictHostKeyChecking=yes -o UserKnownHostsFile='{KNOWN}'",
           "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_GLOBAL": "/dev/null",
           **{f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "homebox"), ("EMAIL", "homebox@users.noreply.github.com"))}}
    with tempfile.TemporaryDirectory() as d:
        Path(d, "aquarium.json").write_text(text)
        for cmd in (["init", "-q", "-b", BRANCH], ["add", "aquarium.json"], ["commit", "-q", "-m", "aquarium"], ["push", "-q", "--force", REMOTE, BRANCH]):
            r = subprocess.run(["git", *cmd], cwd=d, env=env, capture_output=True, text=True, timeout=120)
            if r.returncode:
                raise RuntimeError(f"git {cmd[0]}: {r.stderr.strip()[-300:]}")
    print(f"отправлено {len(text) // 1024} КБ")


# ---------- страница ----------
FILES = {"/": ("page.html", "text/html; charset=utf-8")} | {f"/{f}": (f, "text/javascript; charset=utf-8") for f in ("page.js", "fate.js", "models.js", "shaders.js", "planet.js", "field.js")}
FILES |= {f"/art/{f.name}": (f"art/{f.name}", "image/jpeg") for f in (HERE / "art").glob("*.jpg")}
FILES |= {f"/fonts/{f.name}": (f"fonts/{f.name}", "font/woff2") for f in (HERE / "fonts").glob("*.woff2")}
CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


class Web(BaseHTTPRequestHandler):
    tank, last, filming = None, collections.defaultdict(float), threading.Lock()
    protocol_version, timeout = "HTTP/1.1", 30

    def send(self, code, body, kind="application/json; charset=utf-8", cache="no-store"):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
        squeeze = len(body) > 2000 and "woff2" not in kind and "jpeg" not in kind and "gzip" in self.headers.get("Accept-Encoding", "")
        if squeeze:
            body = gzip.compress(body, 1)
        self.send_response(code)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", cache), ("Content-Security-Policy", CSP),
                     ("X-Content-Type-Options", "nosniff"), *([("Content-Encoding", "gzip")] if squeeze else [])):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path in FILES:
            f, kind = FILES[path]
            return self.send(200, (HERE / f).read_bytes(), kind, "max-age=604800" if "woff2" in kind else "max-age=3600" if "jpeg" in kind else "no-cache")
        if path == "/api/frame":
            self.tank.watched = time.time()
            if query == "fast":
                self.tank.fast = time.time()
            head, raw = self.tank.state()
            text = json.dumps(head, ensure_ascii=False, separators=(",", ":")).encode()
            text += b" " * (-len(text) % 4)                          # дальше идут 32-битные числа, им нужна ровная граница
            return self.send(200, len(text).to_bytes(4, "little") + text + raw, "application/octet-stream")
        if path == "/api/history":
            return self.send(200, self.tank.history())
        if m := re.fullmatch(r"/api/species/(\d{1,10})", path):
            card = self.tank.card(int(m[1]))
            return self.send(200, card) if card else self.send(404, {"error": "вид забыт"})
        if m := re.fullmatch(r"/api/creature/(\d{1,10})", path):
            one = self.tank.watch(int(m[1]) & 0xFFFFFFFF)
            return self.send(200, one) if one else self.send(404, {"error": "этой программы уже нет"})
        if path == "/api/snapshot":
            if self.client_address[0] != "127.0.0.1":
                return self.send(403, {"error": "только с самого homebox"})
            with self.filming:
                return self.send(200, snapshot(self.tank))
        self.send(404, {"error": "нет такой страницы"})

    def do_POST(self):
        # Чужой сайт в браузере хозяина не должен бросать метеориты: сверяем Origin и требуем JSON.
        size = int(self.headers.get("Content-Length") or 0) if (self.headers.get("Content-Length") or "0").isdigit() else 9999
        if size > 1000:
            self.close_connection = True
            return self.send(413, {"error": "слишком много"})
        body = self.rfile.read(size)
        if self.headers.get("Origin") != "http://" + self.headers.get("Host", "") or self.headers.get("Content-Type") != "application/json":
            return self.send(403, {"error": "только со своей страницы"})
        what = self.path.removeprefix("/api/")
        if what not in ("drought", "meteor", "release", "beast", "gift", "cross", "law", "fork", "eon"):
            return self.send(404, {"error": "такого действия нет"})
        try:
            do = self.order(what, json.loads(body))
        except (ValueError, KeyError, TypeError, OverflowError):
            return self.send(400, {"error": "не разобрать, чего ты хочешь"})
        with self.tank.lock:
            if what != "fork" and time.time() - self.last["act"] < 3:
                return self.send(429, {"error": "подожди пару секунд"})
            self.last["act"] = time.time()
        got = do()
        self.send(409 if "error" in got else 200, got)

    def order(self, what, d):
        """Проверить просьбу целиком, до того как трогать мир. Возвращает, что сделать."""
        t = self.tank
        def whole(v, top):
            if type(v) is not int or not 0 <= v < top:
                raise ValueError
            return v
        if what == "gift":
            uid, part, cell = whole(d["uid"], 1 << 32), whole(d["part"], PARTS), whole(d.get("cell", 0), N)
            return lambda: t.fate.gift(uid, part, cell)
        if what == "cross":
            a, b, at, to = whole(d["a"], 1 << 32), whole(d["b"], 1 << 32), whole(d.get("cell_a", 0), N), whole(d.get("cell_b", 0), N)
            return lambda: t.fate.cross(a, b, at, to)
        if what == "law":
            kind = d["kind"]
            if kind not in LAWS:
                raise ValueError
            return lambda: t.fate.pass_law(kind)
        if what == "eon":
            kind, uid, cell = d["kind"], whole(d.get("uid", 0), 1 << 32), whole(d.get("cell", 0), N)
            if kind not in EONS:
                raise ValueError
            return lambda: t.fate.begin(kind, uid=uid, cell=cell)
        if what == "fork":
            n, pick = whole(d["n"], 1 << 32), whole(d["pick"], 3)
            return lambda: t.fate.choose(n, pick)
        x, y = float(d["x"]), float(d["y"])
        if not (math.isfinite(x) and 0 <= x < SIDE and math.isfinite(y) and 0 <= y < SIDE):
            raise ValueError
        if what == "release":
            code, title = [DIGITS.index(c) for c in d["code"]], " ".join(str(d["name"]).split())[:24]
            if not MINLEN <= len(code) <= MAXLEN or not title or not title.isprintable():
                raise ValueError
            def let():
                sid = t.release(code, title, x, y)
                return {"id": sid} if sid > 0 else {"error": "точно такая программа уже живёт, поменяй хотя бы одну команду" if sid < 0 else "мир переполнен, попробуй ещё раз"}
            return let
        if what == "beast":
            return lambda: t.fate.beast(x, y)
        return lambda: {"dead": t.meteor(x, y)} if what == "meteor" else {"ok": t.drought(x, y) is None}

    def log_message(self, *a):
        pass

    def handle(self):
        try:
            super().handle()
        except (ConnectionError, TimeoutError):          # вкладку закрыли посреди ответа, в журнал это не нужно
            self.close_connection = True


def main():
    if "publish" in sys.argv:
        return publish()
    tank, stop = Tank(load_lib()), threading.Event()
    Web.tank = tank
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Web)
    server.daemon_threads = True
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"аквариум открыт на порту {PORT}")
    run(tank, stop)


if __name__ == "__main__":
    sys.exit(main())
