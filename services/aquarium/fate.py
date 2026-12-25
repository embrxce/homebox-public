"""Вмешательства: что человек может сделать с миром и чем мир сам ставит его перед выбором.

Большие события меняют всю планету: ледниковый период, раскол, потоп, гамма-вспышка, пришельцы, разум, гости из прошлого, чудовище.
Перекрёсток: раза четыре в день мир предлагает три события на выбор; не ответили за три часа, выбирает сам. Поэтому ночью что-то происходит и без людей.
Мелочи: подарить часть тела, скрестить двоих, закон на час. Через двадцать минут после них летопись говорит, что из этого вышло.
"""
import random, time

from game import DECC, HERD, JAW, KID, Lab, PARTS, SHELL, SPIKE, TOP, UNIT, bare, dress

LAWS = {"storm": 1, "night": 2, "small": 3, "peace": 4}
HOUR, WAIT, ALONE, REST, NIGHT, FRUIT = 3600, 3 * 3600, 600, (1.5 * 3600, 3 * 3600), (.4 * 3600, .9 * 3600), 1200   # без людей мир думает десять минут, а не три часа, и события идут чаще
# Большие события: сколько часов длится и какая доля срока уходит на приход и на уход. Планета одна, поэтому такие идут по одному.
EONS = {"ice": (2.0, .22, .30), "split": (3.0, .03, .03), "flood": (1.5, .12, .30), "burst": (.1, .1, .1), "alien": None, "mind": None, "past": None, "beast": None}
MIND = 2 * HOUR                                   # сколько держится разум
LIVES, MEALS, STRIDE, FIRST = 6, 300, 16.0, 60  # чудовище: ран до гибели, сколько съест до сна, шаг за ход; FIRST: первая развилка через минуту


class Fate:
    def __init__(self, tank):
        self.tank, self.lib = tank, tank.lib

    @property
    def f(self):
        return self.tank.note.setdefault("fate", {"law": None, "beast": None, "fork": None, "next": 0, "watch": [], "n": 0})

    @property
    def law(self):
        return (self.f["law"] or {}).get("kind")

    def wake(self):
        """После перезапуска: мир про закон и чудовище не помнит, помнит летопись."""
        self.lib.aq_law(self.tank.w, LAWS.get(self.law, 0))
        f = self.f
        if f["fork"] and "pick" not in f["fork"]:                    # вопрос из прошлой версии
            f["fork"], f["was"] = None, []
        if self.f["beast"]:
            self.lib.aq_beast(self.tank.w, self.f["beast"]["uid"])
        self.press()

    def sheet(self):
        f, now, out = self.f, time.time(), {}
        if f["law"]:
            out["law"] = [f["law"]["kind"], max(0, int(f["law"]["until"] - now))]
        if e := f.get("eon"):
            out["eon"] = [e["kind"], round(self.force(), 3), max(0, int(e["t"] + EONS[e["kind"]][0] * HOUR - now)), e["lost"]]
        if m := f.get("mind"):
            out["mind"] = [m["root"], m["name"], max(0, int(m["until"] - now)), m["ate"]]
        if b := f["beast"]:
            out["beast"] = [b["uid"], b["ate"], LIVES - b["hurt"]]
        if f["fork"]:
            out["fork"] = {k: v for k, v in f["fork"].items() if k != "until"}
        return out

    # --- разбор тел ---
    def find(self, uid):
        """Существо, его вид, тело без частей и место для них. None, если такого нет или оно само не плодится."""
        t = self.tank
        c = next((c for c in t.crowd() if c.uid == uid), None)
        s = c and next((s for s in t.species() if s.slot == c.species), None)
        if not s:
            return None
        base, lab = bare(list(s.code[:s.len])), Lab(self.lib)
        pos = lab.socket(base) if lab.trial(base) else None
        return (c, s, base, pos, lab)

    def able(self, uid, cell, unlike=0):
        """То же, но если тот, на кого нажали, успел погибнуть, берём ближайшего к его месту, а вместо паразита соседа, который плодится сам."""
        t, got = self.tank, self.find(uid)
        if not got:
            got = self.find(min((c for c in t.crowd() if not self.is_beast(c.uid)), key=lambda c: abs(c.start - cell), default=None).uid) if t.world()["alive"] else None
        if not got or got[3] is not None and got[1].id != unlike:
            return got
        near, seen = sorted((c for c in t.crowd() if t.apart(c.start, got[0].start) < 60 and not self.is_beast(c.uid)), key=lambda c: t.apart(c.start, got[0].start)), {got[1].slot}
        for c in near:
            if c.species not in seen and len(seen) < 12:
                seen.add(c.species)
                other = self.find(c.uid)
                if other and other[3] is not None and other[1].id != unlike:
                    return other
        return got

    def sow(self, uid, code, copies, what, title=None):
        """Потомки с новым телом рядом с родителем. Возвращает их uid и вид; за видом потом следит летопись."""
        t = self.tank
        kids = [k for k in (self.lib.aq_child(t.w, uid, bytes(code), len(code)) for _ in range(copies)) if k]
        t.kin = {}
        for k in kids:
            self.lib.aq_food(t.w, k, KID * UNIT)
        c = next((c for c in t.crowd() if c.uid in kids), None)
        if not c:
            return None
        s = next(s for s in t.species() if s.slot == c.species)
        names = dict(zip(("ru", "en"), (t.brief(s)[k] for k in ("ru", "en"))))
        self.f["watch"] = (self.f["watch"] + [{"id": s.id, "what": what, "due": int(time.time()) + FRUIT, **names}])[-12:]
        return {"kid": c.uid, "id": s.id, **names}

    # --- что может человек ---
    def gift(self, uid, part, cell=0, copies=3, more=2):
        with self.tank.lock:
            if self.is_beast(uid):
                return {"error": "чудовищу подарки не нужны"}
            got = self.able(uid, cell)
            if not got:
                return {"error": "его уже нет"}
            c, s, base, pos, lab = got
            if pos is None:
                return {"error": "этот сам не размножается, дар пропадёт. Выбери другого"}
            parts = [c.parts >> 2 * k & 3 for k in range(PARTS)]
            if parts[part] >= TOP:
                return {"error": "у него это уже выросло до предела"}
            parts[part] = min(TOP, parts[part] + more)
            code = dress(base, pos, parts)
            if not lab.trial(code):
                return {"error": "с таким телом он не сможет размножаться"}
            kid = self.sow(c.uid, code, copies, "gift")
            if not kid:
                return {"error": "рядом нет места, попробуй ещё раз"}
            self.tank.say("gift", part=part, **{k: kid[k] for k in ("id", "ru", "en")})
            return kid

    def cross(self, a, b, cell_a=0, cell_b=0):
        with self.tank.lock:
            one = self.able(a, cell_a)
            two = one and self.able(b, cell_b, one[1].id)
            if not one or not two:
                return {"error": "одного из них уже нет"}
            if self.is_beast(a) or self.is_beast(b):
                return {"error": "с чудовищем не скрестить"}
            if one[3] is None or two[3] is None:
                return {"error": "один из них сам не размножается, выбери другую пару"}
            if one[1].id == two[1].id:
                return {"error": "это один и тот же вид, выбери разных"}
            base, pos = self.blend(one, two)
            parts = [max(one[0].parts >> 2 * k & 3, two[0].parts >> 2 * k & 3) for k in range(PARTS)]
            code = dress(base, pos, parts)
            kid = one[4].trial(code) and self.sow(one[0].uid, code, 4, "cross")
            if not kid:
                return {"error": "потомство не выжило, попробуй другую пару"}
            who = lambda s: self.tank.brief(s)["ru"].split()[0]
            self.tank.say("cross", a=who(one[1]), b=who(two[1]), **{k: kid[k] for k in ("id", "ru", "en")})
            return kid

    @staticmethod
    def blend(one, two):
        """Начало от одного, конец от другого. Чаще всего такая программа не работает, поэтому пробуем много мест разреза."""
        a, b, lab = one[2], two[2], one[4]
        for _ in range(60):
            cut = random.uniform(.12, .88)
            code = a[:round(cut * len(a))] + b[round(cut * len(b)):]
            if code != a and code != b and 12 <= len(code) <= 200 and lab.trial(code) and (pos := lab.socket(code)) is not None:
                return code, pos
        return a, one[3]                                                                     # не срослось: тело первого, части тела от обоих

    def is_beast(self, uid):
        return bool(self.f["beast"]) and self.f["beast"]["uid"] == uid

    def beast(self, x, y, by="you"):
        with self.tank.lock:
            t = self.tank
            if self.f["beast"]:
                return {"error": "одно чудовище уже бродит"}
            body = [DECC] * 200
            body[random.randrange(200)] = random.randrange(4, 14)
            sid = self.lib.aq_release(t.w, bytes(dress(body, 100, [3, 1, 3, 0, 0, 0, 0, 0])), 214, x, y, 1)
            c = next((c for c in t.crowd() if t.slot_id(c.species) == sid), None) if sid > 0 else None
            if not c:
                return {"error": "здесь не проснулось, попробуй другое место"}
            self.lib.aq_beast(t.w, c.uid)
            self.f["beast"] = {"uid": c.uid, "ate": 0, "hurt": 0, "t": int(time.time()), "way": None}
            t.say("beast", by=by)
            return {"uid": c.uid}

    def pass_law(self, kind, hours=1.0):
        with self.tank.lock:
            self.f["law"] = {"kind": kind, "until": time.time() + hours * HOUR}
            self.lib.aq_law(self.tank.w, LAWS[kind])
            self.tank.say("law", what=kind)
            return {"ok": True}

    # --- большие события ---
    def begin(self, kind, by="you", uid=0, cell=0):
        with self.tank.lock:
            t, f, spot = self.tank, self.f, lambda: random.uniform(40, 470)
            if EONS[kind]:
                if f.get("eon"):
                    return {"error": "планета ещё переживает прошлое событие"}
                w = t.world()
                f["eon"] = {"kind": kind, "t": time.time(), "dead": w["deaths"], "was": w["alive"], "low": w["alive"], "kinds": self.kinds(), "freaks": self.lib.aq_freaks(t.w), "lost": 0}
                if kind == "burst":
                    self.lib.aq_burst(t.w, 1200)
                out = {"ok": True}
            elif kind == "beast":
                return self.beast(spot(), spot(), by)
            else:
                out = {"alien": self.invade, "past": self.recall}[kind]() if kind != "mind" else self.awaken(uid, cell)
            if "error" not in out:
                t.say("eon", what=kind, by=by, **({k: out[k] for k in ("id", "ru", "en")} if "id" in out else {}))
                self.press()
            return out

    def kinds(self):
        return sum(s.alive >= 5 for s in self.tank.species())

    def force(self):
        """Насколько событие сейчас в силе, от 0 до 1: плавно приходит, держится и плавно уходит."""
        e = self.f.get("eon")
        if not e:
            return 0.0
        hours, come, go = EONS[e["kind"]]
        x = (time.time() - e["t"]) / (hours * HOUR)
        k = 1 - (1 - x / come) ** 3 if x < come else 1.0 if x < 1 - go else max(0.0, (1 - x) / go)
        return k * (.74 if e["kind"] == "ice" else 1.0)

    def press(self):
        kind, k = (self.f.get("eon") or {}).get("kind"), self.force()
        self.lib.aq_eon(self.tank.w, k if kind == "ice" else 0.0, k if kind == "flood" else 0.0, int(kind == "split" and k > .05))

    def pace(self):
        """Ход больших событий, раз в секунду."""
        t, f = self.tank, self.f
        self.press()
        if e := f.get("eon"):
            alive = t.world()["alive"]
            e["low"] = min(e["low"], alive)
            e["lost"] = max(0, round(100 * (1 - alive / max(1, e["was"]))))
            if time.time() - e["t"] >= EONS[e["kind"]][0] * HOUR:
                f["eon"] = None
                self.press()
                t.say("eonend", what=e["kind"], low=round(100 * (1 - e["low"] / max(1, e["was"]))), before=e["kinds"], after=self.kinds(), freaks=self.lib.aq_freaks(t.w) - e["freaks"])
        for key in ("mind", "alien"):
            if f.get(key):
                self.think(key)

    def awaken(self, uid, cell):
        """Разум: один род начинает действовать сообща. Правила мира для него те же, новое только то, что решают вместе."""
        t, f = self.tank, self.f
        if f.get("mind"):
            return {"error": f"разум уже есть у рода {f['mind']['name']}"}
        if not uid:
            pool = [s for s in t.species() if s.alive >= 15] or [s for s in t.species() if s.alive]
            seat = {c.species: c for c in t.crowd()}
            random.shuffle(pool)
            uid, cell = next(((seat[s.slot].uid, seat[s.slot].start) for s in pool if (got := self.find(seat[s.slot].uid)) and got[3] is not None), (0, 0))
        got = self.able(uid, cell) if uid else None
        if not got or got[3] is None:
            return {"error": "этот сам не размножается, разум ему не поможет. Выбери другого"}
        c, s, base, pos, _ = got
        by = {x.id: x for x in t.species(0)}
        root, title = t.clan(s, by), t.brief(s)["ru"].split()[0]
        mine = next((m for m in t.note.get("mine", []) if m["id"] == root), None)
        if mine:
            title = mine["name"]
        else:
            root = s.id
            t.enlist(root, title, s.len, s.alive, wild=1)
        f["mind"] = {"root": root, "name": title, "until": time.time() + MIND, "ate": 0, "peak": s.alive, "from": s.alive, "base": base, "pos": pos, "parts": [c.parts >> 2 * k & 3 for k in range(PARTS)], "n": 0, "code": list(s.code[:s.len])}
        return {"kid": c.uid, "id": s.id, "ru": title, "en": title}

    def think(self, key="mind"):
        """Сообща: охота втроём на одного, еда поровну. Разумные ещё и придумывают раз в минуту часть тела против того, что мешает сильнее всего."""
        t, m = self.tank, self.f[key]
        m["n"] += 1
        alone = t.watched < time.time() - 60                                                # без зрителей мир идёт в двадцать раз быстрее, и думать надо чаще
        if m["n"] % 4 and not alone:
            return
        every = t.species()
        by, mask = {s.id: s for s in every}, bytearray(8192)
        for s in every:
            if s.alive and t.clan(s, by) == m["root"]:
                mask[s.slot] = 1
        crowd = t.crowd()
        us = [c for c in crowd if mask[c.species]]
        m["peak"] = max(m["peak"], len(us))
        if not us or time.time() >= m["until"]:
            self.f[key] = None
            return key == "mind" and t.say("mindend", id=m["root"], ru=m["name"], en=m["name"], ate=m["ate"], alive=len(us), peak=m["peak"], was=m["from"])
        for c in random.sample(us, min(12 if alone else 4, len(us))) if len(us) < 700 else []:   # больше трети планеты не занимают: дальше им самим есть нечего
            near = [o for o in crowd if not mask[o.species] and not self.is_beast(o.uid) and abs(o.start - c.start) < 900 and t.apart(o.start, c.start) < 30]
            if not near:
                continue
            prey = max(near, key=lambda o: o.size)
            for friend in [c.uid] + [o.uid for o in us if o.uid != c.uid and t.apart(o.start, prey.start) < 40][:2]:    # нападают втроём
                won = self.lib.aq_bite(t.w, friend, prey.uid)
                if won == 1:
                    m["ate"] += 1
                    if m.get("code"):
                        self.lib.aq_child(t.w, friend, bytes(m["code"]), len(m["code"]))      # на место съеденного встаёт свой
                if won in (1, -2):
                    break
        self.lib.aq_feed(t.w, bytes(mask), 60)
        if key == "mind" and m["n"] % 60 == 0 and sum(m["parts"]) < 14:
            hunted = sum(o.parts & 3 > 0 for o in crowd if not mask[o.species]) / max(1, len(crowd))
            want = [HERD, SHELL, JAW] if hunted > .2 else [JAW, HERD, SPIKE]
            k = next((k for k in want + [SHELL, SPIKE, 4, 5, 7] if m["parts"][k] < 2), None)
            if k is not None:
                parts = [p + (i == k) for i, p in enumerate(m["parts"])]
                code = dress(m["base"], m["pos"], parts)
                if Lab(self.lib).trial(code):
                    m["parts"], m["code"], t.kin = parts, code, {}

    def invade(self):
        """Пришельцы: код земного вида, у которого все метки вывернуты наизнанку, с пастью, панцирем и замком. Три высадки в разных местах."""
        t = self.tank
        seat = {c.species: c.uid for c in t.crowd()}
        live = [s for s in t.species() if s.alive and 50 <= s.len <= 140 and s.slot in seat]
        random.shuffle(live)
        ready = next((got for s in live if (got := self.find(seat[s.slot])) and got[3] is not None), None)
        if not ready:
            return {"error": "капсулы пролетели мимо"}
        base, pos, lab = [1 - c if c < 2 else c for c in ready[2]], ready[3], ready[4]
        code = dress(base, pos, [2, 1, 1, 1, 0, 0, 2, 0])
        if not lab.trial(code):
            return {"error": "капсулы пролетели мимо"}
        root, at = 0, []
        for k in range(3):
            x, y = random.uniform(30, 480), random.uniform(30, 480)
            if not root:
                root = max(0, self.lib.aq_release(t.w, bytes(code), len(code), x, y, 8))
                if not root:
                    return {"error": "капсулы пролетели мимо"}
                mother = next(c for c in t.crowd() if t.slot_id(c.species) == root)
            else:
                near = min(t.crowd(), key=lambda c: abs(t.spot(c.start)[0] - x) + abs(t.spot(c.start)[1] - y))
                for _ in range(6):
                    kid = self.lib.aq_child(t.w, near.uid, bytes(code), len(code))              # тело точно то же, поэтому и вид тот же
                    if kid:
                        self.lib.aq_food(t.w, kid, 6000)
            at.append([round(x), round(y)])
        title = random.choice(["Ксены", "Зорги", "Тауриды", "Веганцы", "Ориониды", "Нуллы"])
        t.enlist(root, title, len(code), 8, alien=1)
        self.f["alien"] = {"root": root, "name": title, "until": time.time() + HOUR, "ate": 0, "peak": 8, "n": 0, "code": code}     # первый час держатся вместе, дальше как все
        self.f["watch"].append({"id": root, "what": "alien", "due": int(time.time()) + FRUIT, "ru": title, "en": title})
        return {"kid": mother.uid, "id": root, "ru": title, "en": title, "at": at}

    def recall(self):
        """Гости из прошлого: пять самых заметных вымерших видов возвращаются разом."""
        t = self.tank
        gone = sorted((s for s in t.species(40) if not s.alive and s.len <= 200), key=lambda s: -s.peak)[:30]
        lab, back, first = Lab(self.lib), 0, None
        for s in random.sample(gone, len(gone)):
            code = list(s.code[:s.len])
            if back < 5 and lab.trial(code):
                sid = self.lib.aq_release(t.w, bytes(code), len(code), random.uniform(30, 480), random.uniform(30, 480), 10)
                if sid > 0:
                    back += 1
                    first = first or sid
                    names = {k: t.brief(s)[k] for k in ("ru", "en")}
                    self.f["watch"] = (self.f["watch"] + [{"id": sid, "what": "past", "due": int(time.time()) + FRUIT, **names}])[-12:]
        t.kin = {}
        if not back:
            return {"error": "мир ещё молод, возвращать некого"}
        kid = next((c.uid for c in t.crowd() if t.slot_id(c.species) == first), 0)
        return {"kid": kid, "back": back}

    # --- ход судьбы ---
    def turn(self, watched=True):
        with self.tank.lock:
            f, now = self.f, time.time()
            if f["law"] and now >= f["law"]["until"]:
                f["law"] = None
                self.lib.aq_law(self.tank.w, 0)
                self.tank.say("lawend")
            self.pace()
            if f["beast"]:
                self.prowl()
            for w in [w for w in f["watch"] if w["due"] <= now]:
                f["watch"].remove(w)
                self.tank.say("fruit", what=w["what"], id=w["id"], ru=w["ru"], en=w["en"], alive=self.heirs(w["id"]))
            if f["fork"]:
                if now >= f["fork"]["until"]:
                    self.choose(f["fork"]["n"], random.randrange(len(f["fork"]["pick"])), "world")
            elif not f["next"]:
                f["next"] = now + FIRST
            elif now >= f["next"]:
                self.ask()

    def heirs(self, sid):
        every = self.tank.species()
        by, n = {s.id: s for s in every}, 0
        for s in every:
            p, hops = s, 0
            while s.alive and p and p.id != sid and hops < 4000:
                p, hops = by.get(p.parent), hops + 1
            n += s.alive if p and p.id == sid else 0
        return n

    def prowl(self):
        """Чудовище идёт туда, где теснее, давит тех, на кого наступило, и кусает троих рядом. Удачный удар шипами это рана."""
        t, b = self.tank, self.f["beast"]
        crowd = t.crowd()
        me = next((c for c in crowd if c.uid == b["uid"]), None)
        if not me:
            return self.lay("gone")
        x, y = t.spot(me.start)
        if not b["way"] or abs(b["way"][0] - x) + abs(b["way"][1] - y) < 2 * STRIDE or b.get("stuck", 0) > 2:
            b["way"], b["stuck"] = list(t.spot(random.choice(crowd).start)), 0
        near = [c for c in crowd if c.uid != me.uid and t.apart(c.start, me.start) < 30]
        for c in random.sample(near, min(3, len(near))):
            won = self.lib.aq_bite(t.w, me.uid, c.uid)
            b["ate"] += won == 1
            if won == -1:
                b["hurt"] += 1
                if b["hurt"] >= LIVES:
                    s = next(s for s in t.species() if s.slot == c.species)
                    return self.lay("slain", id=s.id, ru=t.brief(s)["ru"], en=t.brief(s)["en"])
        dead = self.lib.aq_crash(t.w, me.uid, float(b["way"][0]), float(b["way"][1]), STRIDE)
        b["stuck"] = b.get("stuck", 0) + 1 if dead < 0 else 0
        b["ate"] += max(0, dead)
        if b["ate"] >= MEALS:
            self.lay("slept")

    def lay(self, how, **who):
        b, self.f["beast"] = self.f["beast"], None
        self.lib.aq_slay(self.tank.w, b["uid"])
        self.lib.aq_beast(self.tank.w, 0)
        self.tank.say("beastend", how=how, ate=b["ate"], **who)

    # --- перекрёсток ---
    def ask(self):
        """Три события, которые сейчас возможны. Человек выбирает одно, а если его нет, мир решает сам."""
        f, was = self.f, self.f.get("was") or []
        able = [k for k, v in EONS.items() if not (f.get("eon") if v else f.get("mind") if k == "mind" else f["beast"] if k == "beast" else None)]
        pool = [k for k in able if k not in was]
        pick = random.sample(pool if len(pool) >= 3 else able, min(3, len(able)))
        f["n"] += 1
        f["fork"], f["was"] = {"pick": pick, "n": f["n"], "until": time.time() + (WAIT if self.tank.watched > time.time() - 60 else ALONE)}, pick

    def choose(self, n, pick, by="you"):
        with self.tank.lock:
            f, q = self.f, self.f["fork"]
            if not q or q["n"] != n:
                return {"error": "этот вопрос уже решён"}
            if pick >= len(q["pick"]):
                return {"error": "такого варианта нет"}
            f["fork"], f["next"] = None, time.time() + random.uniform(*(REST if by == "you" else NIGHT))
            out = self.begin(q["pick"][pick], by)
            if "error" in out and by == "world":                            # не вышло: мир пробует остальные два
                pick = next((i for i, k in enumerate(q["pick"]) if i != pick and "error" not in self.begin(k, by)), pick)
            return {"ok": True, "kind": q["pick"][pick]} | (out if "error" not in out else {"missed": out["error"]})
