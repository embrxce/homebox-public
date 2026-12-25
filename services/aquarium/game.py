"""Сага: один род под присмотром. Его глава сам охотится, ползёт, отращивает части тела и рожает, человек только смотрит.

Правила для главы рода те же, что для диких: шансы, цена частей тела и ошибки копирования считает aquarium.c. Поблажки две:
его не вытесняют соседи и втрое реже замечают хищники. Вымер род или прошёл все этапы: сага переходит к другому.
"""
import ctypes as C, random, time

JAW, SHELL, SPIKE, LOCK, LEAF, SAIL, HERD, HEART = range(8)
PARTS, DECC, PUSHD, TOP = 8, 10, 15, 3
GENE = [8, 9, 10, 11, 12, 13, 14, 7]             # какой командой после pushd записана часть; метки nop0 и nop1 не берём, они сбивают поиск
STAGES = [("eaten", 40), ("alive", 80), ("terror", 3), ("alive", 300), ("share", 25)]
SLOTS = [2, 4, 6, 9, 12, 12]                     # сколько частей тела помещается на этапе
UNIT = 40                                        # одна единица еды на экране это столько ходов
REACH, START_FOOD, KID, EACH, MISS, MEAL = 45, 10, 10, 3, 2, 30
PAUSE, GLORY = 20, 900                          # секунд до новой саги: после гибели рода и после победы


class Bite(C.Structure):
    _fields_ = [("n", C.c_uint32), ("hunter", C.c_uint32), ("prey", C.c_uint32), ("won", C.c_int32)]


def parts_of(code):
    """Какие части тела записаны в программе. То же самое делает parts_of в aquarium.c."""
    out, i = [0] * PARTS, 0
    while i + 1 < len(code):
        if code[i] == PUSHD:
            i += 1
            out[code[i] & 7] = min(TOP, out[code[i] & 7] + 1)
        i += 1
    return out


def bare(code):
    out, i = [], 0
    while i < len(code):
        if code[i] == PUSHD:
            i += 2
            continue
        out.append(code[i])
        i += 1
    return out


def dress(base, pos, parts):
    genes = [c for k, n in enumerate(parts) for _ in range(n) for c in (PUSHD, GENE[k])]
    return base[:pos] + genes + base[pos:]


class Lab:
    """Пустой мир для пробы: умеет ли программа с такими генами копировать себя без ошибок."""
    def __init__(self, lib):
        self.lib, self.w = lib, C.create_string_buffer(lib.aq_room())

    def trial(self, code):
        return self.lib.aq_trial(self.w, bytes(code), len(code)) if len(code) <= 240 else 0

    def socket(self, base):
        """Место в программе, куда можно вставлять гены, не ломая её. Ищем с конца: там обычно лежит то, что не исполняется."""
        probe = [1, 1, 1, 1, 2, 2, 2, 2]
        for pos in range(len(base) - 1, max(0, len(base) - 40), -1):
            if self.trial(dress(base, pos, probe)) and self.trial(dress(base, pos, [0] * PARTS)):
                return pos
        return None


class Game:
    def __init__(self, tank):
        self.tank, self.lib, self.way = tank, tank.lib, None

    @property
    def g(self):
        return self.tank.note.get("game")

    # --- чья это сага ---
    def adopt(self, root, title):
        """Сделать главным род от вида root. Глава это кто-то из самого многочисленного вида рода, способный плодиться с любым телом."""
        t = self.tank
        every = t.species()
        by = {s.id: s for s in every}
        kin = sorted((s for s in every if s.alive and (s.id == root or t.clan(s, by) == root)), key=lambda s: -s.alive)
        lab, crowd = Lab(self.lib), t.crowd()
        for s in kin[:5]:
            base = bare(list(s.code[:s.len]))
            if not lab.trial(base) or (pos := lab.socket(base)) is None:
                continue
            c = next((c for c in crowd if c.species == s.slot), None)
            if not c:
                continue
            parts = [c.parts >> 2 * k & 3 for k in range(PARTS)]
            first = random.choice((JAW, SHELL, LEAF, HERD))
            t.note["game"] = {"root": root, "name": title, "hero": c.uid, "base": base, "pos": pos, "parts": parts, "known": sorted({first, *(k for k in range(PARTS) if parts[k])}), "stage": 0,
                              "eaten": 0, "born": 0, "terror": 0, "terrors": 0, "t": int(time.time()), "over": 0, "food": START_FOOD * UNIT}
            self.lib.aq_hero(t.w, c.uid)
            self.lib.aq_food(t.w, c.uid, START_FOOD * UNIT)
            return True
        return False

    def found(self):
        """Новая сага. Сначала роды, выпущенные с руки, потом небольшой дикий род: следить за тем, кто растёт с нуля, интереснее."""
        t, last = self.tank, (self.g or {}).get("root")
        every = t.species()
        t.clans(every)
        for m in t.note.get("mine", []):
            if m["alive"] and m["id"] != last and self.adopt(m["id"], m["name"]):
                return True
        wild = [s for s in every if 3 <= s.alive <= 40 and 40 <= s.len <= 150 and not t.clan(s, {})]
        random.shuffle(wild)
        for s in wild[:12]:
            genus, own = t.brief(s)["ru"].split()
            title = genus if genus != (self.g or {}).get("name") else own.capitalize()        # подряд два одинаковых имени путают
            if self.adopt(s.id, title):
                t.enlist(s.id, title, s.len, s.alive, wild=1)
                t.say("saga", id=s.id, ru=title, en=title)
                return True
        return False

    # --- кто мои ---
    def mask(self):
        t, g = self.tank, self.g
        every = t.species()
        by, m = {s.id: s for s in every}, bytearray(8192)
        for s in every:
            if s.alive and t.clan(s, by) == g["root"]:
                m[s.slot] = 1
        return bytes(m)

    def look(self):
        """Раз в кадр: жив ли герой, кто рядом, не пора ли на следующий этап. Зовут под замком мира."""
        t, g = self.tank, self.g
        if not g:
            return None
        if g["over"]:
            return self.sheet(None, [], 0)
        crowd, mine = t.crowd(), self.mask()
        kin = [c for c in crowd if mine[c.species]]
        me = next((c for c in crowd if c.uid == g["hero"]), None)
        if not me and kin:
            old = g.get("at", 0)
            me = min(kin, key=lambda c: abs(c.start - old))                                  # продолжаем за ближайшего родича
            g["hero"], g["heir"] = me.uid, g.get("heir", 0) + 1
            g["parts"] = [me.parts >> 2 * k & 3 for k in range(PARTS)]
            self.lib.aq_food(t.w, me.uid, max(0, g["food"] // 2 - self.lib.aq_food(t.w, me.uid, 0)))
        if not me:
            g["over"] = int(time.time())
            g["hero"] = 0
            self.lib.aq_hero(t.w, 0)
            return self.sheet(None, [], 0)
        self.lib.aq_hero(t.w, me.uid)
        g["at"] = me.start
        food = self.lib.aq_food(t.w, me.uid, 0)
        if not food and g["food"] and g.pop("asleep", 0):                                    # homebox перезапускали: возвращаем запас
            food = self.lib.aq_food(t.w, me.uid, g["food"])
        g["food"] = food
        near = []
        for c in crowd:
            if c.uid != me.uid and t.apart(c.start, me.start) <= REACH:
                hunter = c.parts & 3 and not mine[c.species]
                near.append([c.uid, -1 if mine[c.species] else self.lib.aq_odds(t.w, me.uid, c.uid), self.lib.aq_odds(t.w, c.uid, me.uid) if hunter else 0])
        self.climb(len(kin), len(crowd), mine, crowd, me)
        return self.sheet(me, near, len(kin), len(crowd))

    def score(self, what, alive, total):
        g = self.g
        return {"eaten": g["eaten"], "alive": alive, "terror": g["terrors"], "share": int(100 * alive / max(1, total))}[what]

    def climb(self, alive, total, mine, crowd, me):
        g, t = self.g, self.tank
        if g["stage"] >= len(STAGES):
            return
        what, need = STAGES[g["stage"]]
        if self.score(what, alive, total) >= need:
            g["stage"] += 1
            g["since"] = int(time.time())
            t.say("stage", id=g["root"], ru=g["name"], en=g["name"], stage=g["stage"])
            return
        if what == "terror" and not any(c.uid == g["terror"] for c in crowd):
            kills = C.c_uint32()
            uid = self.lib.aq_terror(t.w, mine, C.byref(kills))
            if not uid:                                                                      # дикой грозы сейчас нет: подселяем зверя
                x, y = t.spot(me.start)
                far = lambda v: min(511.0, max(0.0, v + random.choice((-1, 1)) * random.uniform(50, 80)))
                sid = self.lib.aq_release(t.w, bytes(dress(g["base"], g["pos"], [3, 1, 0, 0, 0, 0, 0, 1])), len(g["base"]) + 10, far(x), far(y), 1)
                uid = next((c.uid for c in t.crowd() if t.slot_id(c.species) == sid), 0) if sid > 0 else 0
            g["terror"] = uid

    def sheet(self, me, near, alive, total=1):
        g = self.g
        stage = g["stage"]
        out = {k: g[k] for k in ("root", "name", "hero", "parts", "known", "stage", "eaten", "born", "terror", "over", "t")}
        out |= {"food": g["food"] // UNIT, "slots": SLOTS[stage], "near": near, "alive": alive, "heir": g.get("heir", 0), "price": [KID, EACH, MEAL]}
        if stage < len(STAGES):
            what, need = STAGES[stage]
            out["goal"] = [what, min(need, self.score(what, alive, total)), need]
        return out

    # --- ходы ---
    def turn(self):
        """Один ход главы рода. Зовут раз в несколько секунд, смотрит кто-нибудь или нет."""
        with self.tank.lock:
            g, now = self.g, time.time()
            if not g or g["over"] and now - g["over"] > PAUSE or g["stage"] >= len(STAGES) and now - g["since"] > GLORY:
                return "found" if self.found() else None
            if g["over"]:
                return None
            sheet = self.look()
            return None if g["over"] else self.decide(sheet)

    def decide(self, sheet):
        t, g = self.tank, self.g
        food, near, parts, want = sheet["food"], sheet["near"], g["parts"], (sheet.get("goal") or ["share"])[0]
        hunters = [x for x in near if x[2]]
        prey = sorted((x for x in near if x[1] >= 30), key=lambda x: -x[1])
        if food >= KID + EACH and sum(parts) < sheet["slots"]:
            worth = {JAW: 3 if want == "terror" else 2, SHELL: 4 if hunters else 1, SPIKE: 3 if hunters else 1}
            grow = [k for k in g["known"] if parts[k] < TOP]
            if grow:
                k = random.choices(grow, [worth.get(k, 1) for k in grow])[0]
                got = self.child({"parts": [p + (i == k) for i, p in enumerate(parts)]})
                if "kid" in got:
                    return "grow"
        if want in ("alive", "share") and food >= KID and sheet["alive"] >= 3:
            if food >= 2 * MEAL:
                self.feed({})
                return "feed"
            if random.random() < .2 and "kid" in self.child({"parts": parts}):
                return "twins"
        at = self.at()
        if want == "terror" and parts[JAW]:
            c = next((c for c in t.crowd() if c.uid == g["terror"]), None)
            if c:
                if t.apart(at, c.start) > REACH:
                    x, y = t.spot(c.start)
                    if self.go({"x": x, "y": y})["ok"]:
                        return "stalk"
                elif self.lib.aq_odds(t.w, g["hero"], c.uid) >= 25 and not self.calm():
                    self.eat({"uid": c.uid})
                    return "eat"
        if prey and not self.calm() and random.random() < .8:
            self.eat({"uid": random.choice(prey[:3])[0]})
            return "eat"
        if not self.way or self.way[2] <= 0:
            self.way = [random.random() * 511, random.random() * 511, 6]
        self.way[2] -= 1
        if not self.go({"x": self.way[0], "y": self.way[1]})["ok"]:
            self.way = None
        return "go"

    def at(self):
        return self.g.get("at", 0)

    def calm(self):
        return self.tank.fate.law == "peace"

    def pay(self, units):
        have = self.lib.aq_food(self.tank.w, self.g["hero"], 0)
        if have < units * UNIT:
            return False
        self.g["food"] = self.lib.aq_food(self.tank.w, self.g["hero"], -units * UNIT)
        return True

    def eat(self, d):
        t, g, uid = self.tank, self.g, int(d["uid"])
        crowd = {c.uid: c for c in t.crowd()}
        me, it = crowd[g["hero"]], crowd.get(uid)
        if not it:
            return {"error": "его уже нет"}
        if self.mask()[it.species]:
            return {"error": "это родня"}
        if t.apart(me.start, it.start) > REACH:
            return {"far": True}
        parts, size = it.parts, it.size
        won = self.lib.aq_bite(t.w, g["hero"], uid)
        if won != 1:
            if won == 0:
                self.pay(min(MISS, self.lib.aq_food(t.w, g["hero"], 0) // UNIT))
            return {"won": won}
        g["eaten"] += 1
        fresh = [k for k in range(PARTS) if parts >> 2 * k & 3 and k not in g["known"]]
        if fresh:
            g["known"].append(fresh[0])
            t.say("part", id=g["root"], ru=g["name"], en=g["name"], part=fresh[0])
        if uid == g["terror"]:
            g["terrors"] += 1
            self.lib.aq_food(t.w, g["hero"], 30 * UNIT)
        return {"won": 1, "food": size * 5 // UNIT + (30 if uid == g["terror"] else 0), "part": fresh[0] if fresh else None, "terror": uid == g["terror"]}

    def go(self, d):
        t = self.tank
        return {"ok": bool(self.lib.aq_move(t.w, self.g["hero"], float(d["x"]), float(d["y"]), float(REACH)))}

    def cost(self, parts):
        return KID + EACH * sum(max(0, b - a) for a, b in zip(self.g["parts"], parts))

    def child(self, d):
        t, g, parts = self.tank, self.g, d["parts"]
        if len(parts) != PARTS or any(type(p) is not int or not 0 <= p <= TOP for p in parts):
            raise ValueError
        if sum(parts) > max(SLOTS[g["stage"]], sum(g["parts"])) or any(p and k not in g["known"] and p > g["parts"][k] for k, p in enumerate(parts)):
            return {"error": "столько частей пока не вырастить"}
        code, price = dress(g["base"], g["pos"], parts), self.cost(parts)
        if g["food"] < price * UNIT:
            return {"error": "мало еды"}
        if not Lab(self.lib).trial(code):
            return {"error": "с таким телом он не сможет размножаться"}
        kid = self.lib.aq_child(t.w, g["hero"], bytes(code), len(code))
        if not kid:
            return {"error": "рядом нет места, переползи"}
        if parts == g["parts"]:                                                              # без перемен рождается двойня
            g["born"] += bool(self.lib.aq_child(t.w, g["hero"], bytes(code), len(code)))
        t.kin = {}
        self.pay(price)
        g["born"] += 1
        left = self.lib.aq_food(t.w, g["hero"], 0)
        if parts != g["parts"]:                                                              # новое тело: дальше ты потомок, запас с собой
            self.lib.aq_food(t.w, g["hero"], -left)
            self.lib.aq_food(t.w, kid, left)
            g["hero"], g["parts"] = kid, parts
            self.lib.aq_hero(t.w, kid)
        return {"kid": kid, "hero": g["hero"]}

    def feed(self, d):
        if not self.pay(MEAL):
            return {"error": "мало еды"}
        keep = self.lib.aq_food(self.tank.w, self.g["hero"], 0)
        n = self.lib.aq_feed(self.tank.w, self.mask(), 4000)
        self.lib.aq_food(self.tank.w, self.g["hero"], keep - self.lib.aq_food(self.tank.w, self.g["hero"], 0))
        return {"fed": n - 1}
