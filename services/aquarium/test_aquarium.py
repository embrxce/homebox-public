import ctypes as C, http.client, io, json, os, shutil, subprocess, tempfile, threading, time, unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
TMP = tempfile.mkdtemp()
SO = str(Path(TMP) / "aq.so")
subprocess.run(["cc", "-O2", "-Wall", "-Wextra", "-Werror", "-fPIC", "-shared", "-o", SO, str(HERE / "aquarium.c"), "-lm"], check=True)
os.environ["AQ_LIB"] = SO
import aquarium as aq  # noqa: E402
import fate  # noqa: E402
import game  # noqa: E402

lib = aq.load_lib(SO)


def tearDownModule():
    shutil.rmtree(TMP)


class World(unittest.TestCase):
    def tank(self, seed=5):
        return aq.Tank(lib, tempfile.mkdtemp(dir=TMP), seed=seed)

    def test_life_spreads_and_mutates(self):
        t = self.tank()
        lib.aq_step(t.w, 4e7)
        w = t.world()
        self.assertGreater(w["alive"], 500)
        self.assertEqual(w["seeded"], 1)                                   # никто не подселял заново
        self.assertGreater(sum(s.alive > 0 for s in t.species()), 5)
        self.assertEqual(lib.aq_check(t.w), 0)

    def test_same_seed_same_world(self):
        a, b = self.tank(9), self.tank(9)
        lib.aq_step(a.w, 5e6)
        lib.aq_step(b.w, 5e6)
        self.assertEqual(a.w.raw, b.w.raw)

    def test_random_programs_never_break_the_world(self):
        """Мусор вместо программ: мир должен остаться целым, что бы в них ни было написано."""
        t = self.tank(3)
        for k in range(6):
            for _ in range(300):
                r = os.urandom(60)
                lib.aq_place(t.w, r, len(r), C.c_int(int.from_bytes(os.urandom(3), "big")))
            lib.aq_step(t.w, 1e6)
            self.assertEqual(lib.aq_check(t.w), 0)

    def test_meteor_drought_winter(self):
        t = self.tank()
        lib.aq_step(t.w, 4e7)
        before = t.world()["alive"]
        dead = t.meteor(256, 256)
        self.assertGreater(dead, 10)
        self.assertEqual(t.world()["alive"], before - dead)
        t.drought(100, 100)
        t.set_weather(None, True)
        self.assertEqual(t.world()["winter"], 1)
        self.assertGreater(t.world()["dry_left"], 0)
        lib.aq_step(t.w, 1e6)
        self.assertEqual(lib.aq_check(t.w), 0)
        t.set_weather(None, False)
        self.assertEqual([x["kind"] for x in t.note["log"]], ["start", "meteor", "drought", "winter", "spring"])

    def test_dead_world_is_reseeded(self):
        t = self.tank()
        lib.aq_meteor(t.w, 256.0, 256.0, 1000.0)
        self.assertEqual(t.world()["alive"], 0)
        lib.aq_step(t.w, 1e7)
        self.assertGreater(t.world()["alive"], 0)
        t.sample()
        self.assertIn("reseed", [x["kind"] for x in t.note["log"]])

    def test_lagoon_restarts_behind_a_wall(self):
        t = self.tank()
        lib.aq_step(t.w, 1.5e8)
        lib.aq_lagoon(t.w)
        lib.aq_step(t.w, 2e7)
        q, born = t.world()["lagoon"], {s.slot: s for s in t.species(0)}
        n, raw = t.creatures()
        inside = [c for c in (aq.Out * n).from_buffer_copy(raw) if c.start // (aq.N // 4) == q]
        self.assertGreater(len(inside), 100)
        ages = [born[c.species].gen for c in inside]
        sea = [s.gen for s in born.values() if s.alive]
        self.assertLess(sum(ages) / len(ages), max(sea) / 2)                 # в лагуне молодые виды, в море старые роды
        self.assertEqual(lib.aq_check(t.w), 0)
        t.sample(1)
        self.assertIn("lagoon", [x["kind"] for x in t.note["log"]])

    def test_heat_needs_five_minutes_and_ends(self):
        t = self.tank()
        for temp in (90, 90, 90, 90, 60, 90, 90, 90, 90):
            t.set_weather(temp, False)
        self.assertEqual(len(t.note["log"]), 1)
        for temp in (90, 95, 95):
            t.set_weather(temp, False)
        self.assertEqual([x["kind"] for x in t.note["log"]], ["start", "drought"])   # одна засуха на одну жару

    def test_parasite_is_seen_by_its_behaviour(self):
        t = self.tank()
        lib.aq_step(t.w, 3e7)
        # Половина предка без копировщика: вызывает чужой по метке 1100.
        p = bytes([1, 1, 1, 1, 4, 2, 3, 3, 24, 28, 0, 0, 0, 0, 7, 25, 29, 0, 0, 0, 1, 8, 6, 1, 1, 0, 1, 30, 22, 0, 0, 1, 1, 31, 20, 0, 0, 1, 0, 5, 1, 1, 1, 0, 5])
        for i in range(40):
            lib.aq_place(t.w, p, len(p), C.c_int(i * 6500))
        lib.aq_step(t.w, 1.5e7)
        mine = [s for s in t.species() if s.len == 45 and s.births > 60]
        self.assertTrue(mine)
        self.assertEqual(aq.role(mine[0]), "parasite")


    ANCESTOR = [1, 1, 1, 1, 4, 2, 3, 3, 24, 28, 0, 0, 0, 0, 7, 25, 29, 0, 0, 0, 1, 8, 6, 1, 1, 0, 1, 30, 22, 0, 0, 1, 1, 31, 20, 0, 0, 1, 0, 5, 1, 1, 0, 0, 12, 13, 14, 1, 0, 1, 0,
                26, 10, 5, 20, 0, 1, 0, 0, 8, 9, 20, 0, 1, 0, 1, 5, 1, 0, 1, 1, 18, 17, 16, 23, 1, 1, 1, 0, 9]

    def test_released_clan_lives_and_is_counted(self):
        t = self.tank()
        lib.aq_step(t.w, 1e6)
        sid = t.release(self.ANCESTOR, "Мои", 100, 100)
        self.assertGreater(sid, 0)
        self.assertEqual(lib.aq_check(t.w), 0)
        self.assertEqual(t.release(self.ANCESTOR, "Ещё", 300, 300), -1)            # точно такая уже живёт
        lib.aq_step(t.w, 3e7)
        head, _ = t.state()
        me, kin = head["mine"][0], [s for s in head["species"] if s.get("mine") == sid]
        self.assertGreater(me["alive"], 50)
        self.assertEqual(me["alive"], sum(s["alive"] for s in kin))
        self.assertGreater(me["kinds"], 1)                                         # потомки других видов тоже мои
        self.assertLess(me["alive"], head["world"]["alive"])                       # а дикие нет
        lib.aq_meteor(t.w, 256.0, 256.0, 1000.0)
        t.sample()
        self.assertIn("lost", [x["kind"] for x in t.note["log"]])
        self.assertEqual(lib.aq_check(t.w), 0)

    def test_junk_can_be_released_anywhere(self):
        t = self.tank()
        lib.aq_step(t.w, 3e7)
        for i in range(60):
            code = [b & 31 for b in os.urandom(12 + i * 3)]
            self.assertGreater(t.release(code, "x", (i * 37) % 512, 511 - (i * 91) % 512), 0)
            self.assertEqual(lib.aq_check(t.w), 0)
        lib.aq_step(t.w, 1e6)
        self.assertEqual(lib.aq_check(t.w), 0)
        self.assertEqual(len(t.note["mine"]), aq.CLANS)

    def test_watching_shows_real_steps_and_changes_nothing(self):
        a, b = self.tank(9), self.tank(9)
        lib.aq_step(a.w, 5e6)
        lib.aq_step(b.w, 5e6)
        n, raw = a.creatures()
        c = max((aq.Out * n).from_buffer_copy(raw), key=lambda c: c.uid)
        self.assertEqual(a.watch(c.uid)["trace"], [])
        lib.aq_step(a.w, 2e5)
        seen = a.watch(c.uid)
        a.watch(0)
        lib.aq_step(b.w, 2e5)
        self.assertEqual(a.w.raw, b.w.raw)
        self.assertTrue(seen is None or all(o != c.uid or 0 <= k < c.size for o, k in seen["trace"]))
        self.assertTrue(seen is None or seen["trace"])
        self.assertIsNone(a.watch(4_000_000_000))


class Life(unittest.TestCase):
    """Части тела, охота, сага и вмешательства."""
    def tank(self, seed=5, age=1.5e8):
        t = aq.Tank(lib, tempfile.mkdtemp(dir=TMP), seed=seed)
        lib.aq_step(t.w, age)
        return t

    def start(self, t):
        self.assertEqual(t.game.turn(), "found")
        return t.state()[0]["game"]

    def test_parts_are_read_the_same_everywhere(self):
        t = self.tank()
        for want in ([1, 0, 2, 0, 3, 0, 0, 1], [3] * 8, [0] * 8):
            code = game.dress(self.BASE, 20, want)
            self.assertEqual(game.parts_of(code), want)
            self.assertEqual(game.bare(code), self.BASE)
            at = 40000
            lib.aq_place(t.w, bytes(code), len(code), at)
            c = next(c for c in t.crowd() if c.start == at)
            self.assertEqual([c.parts >> 2 * k & 3 for k in range(8)], want)

    BASE = [4] * 60

    def pair(self, t, a, b):
        """Двое рядом: у первого части a, у второго b."""
        lib.aq_meteor(t.w, 256.0, 256.0, 1000.0)
        for at, parts in ((40000, a), (40200, b)):
            code = game.dress(self.BASE, 20, parts)
            lib.aq_place(t.w, bytes(code), len(code), at)
        return [c.uid for c in sorted(t.crowd(), key=lambda c: c.start)]

    def test_jaws_help_and_shell_protects(self):
        t = self.tank(age=1e6)
        odds = lambda a, b: lib.aq_odds(t.w, *self.pair(t, a, b))
        none, jaw, shell = [0] * 8, [3] + [0] * 7, [0, 3] + [0] * 6
        self.assertGreater(odds(jaw, none), odds(none, none) + 20)
        self.assertLess(odds(jaw, shell), odds(jaw, none) - 20)
        self.assertLess(odds(none, shell), odds(none, none) - 15)

    def test_bite_feeds_kills_and_spikes_strike_back(self):
        t, seen = self.tank(age=1e6), set()
        for _ in range(200):
            a, b = self.pair(t, [0] * 8, [0, 3, 3] + [0] * 5)
            won = lib.aq_bite(t.w, a, b)
            seen.add(won)
            alive = {c.uid for c in t.crowd()}
            self.assertEqual((a in alive, b in alive), {1: (True, False), 0: (True, True), -1: (False, True)}[won])
            self.assertEqual(lib.aq_food(t.w, a, 0) > 0, won == 1)
            self.assertEqual(lib.aq_check(t.w), 0)
        self.assertEqual(seen, {1, 0, -1})
        self.assertEqual(lib.aq_bite(t.w, 4_000_000_000, 1), -2)

    def test_hunters_appear_by_themselves(self):
        t = self.tank(age=6e8)
        jaws = sum(c.parts & 3 > 0 for c in t.crowd())
        self.assertGreater(jaws, 0)
        self.assertLess(jaws, t.world()["alive"] * .7)
        self.assertEqual(lib.aq_check(t.w), 0)

    def test_saga_plays_itself(self):
        t = self.tank()
        g = self.start(t)
        self.assertEqual(g["goal"], ["eaten", 0, 40])
        done = set()
        for _ in range(250):
            done.add(t.game.turn())
            lib.aq_step(t.w, 9e4)
        g = t.state()[0]["game"]
        self.assertGreater(g["eaten"], 10)
        self.assertGreater(g["born"], 0)
        self.assertTrue({"eat", "grow"} <= done, done)
        self.assertEqual(lib.aq_check(t.w), 0)
        self.assertIn("saga", [x["kind"] for x in t.note["log"]])

    def test_heir_then_new_saga(self):
        t = self.tank()
        g = self.start(t)
        t.game.child({"parts": t.game.g["parts"]})
        lib.aq_slay(t.w, g["hero"])
        heir = t.state()[0]["game"]
        self.assertNotEqual(heir["hero"], g["hero"])
        self.assertFalse(heir["over"])
        by = {s.id: s for s in t.species()}
        clan = {s.slot for s in by.values() if t.clan(s, by) == g["root"]}
        for c in t.crowd():
            if c.species in clan:
                lib.aq_slay(t.w, c.uid)
        self.assertTrue(t.state()[0]["game"]["over"])
        self.assertIsNone(t.game.turn())                                                        # сначала пауза
        t.game.g["over"] -= 60
        t.game.turn()
        self.assertNotEqual(t.state()[0]["game"]["root"], g["root"])

    def test_released_clan_becomes_the_saga_and_stages_go_up(self):
        t = self.tank()
        sid = t.release([*game.bare(World.ANCESTOR)[:-1], 11], "Мои", 100, 100)
        self.assertEqual(t.state()[0]["game"]["root"], sid)
        t.game.g["eaten"] = 40
        t.state()
        self.assertEqual(t.state()[0]["game"]["goal"][0], "alive")
        t.game.g["stage"] = 2
        t.state()
        self.assertIn(t.state()[0]["game"]["terror"], [c.uid for c in t.crowd()])               # гроза округи есть всегда, при нужде её подселяют
        t.save()
        again = aq.Tank(lib, t.dir)
        self.assertEqual(again.state()[0]["game"]["food"], t.state()[0]["game"]["food"])

    def able(self, t):
        return [c for c in t.crowd()[::40] if (got := t.fate.find(c.uid)) and got[3] is not None]

    def test_gift_and_cross_breed_true(self):
        t = self.tank()
        a, *rest = self.able(t)
        kid = t.fate.gift(a.uid, 2)
        self.assertGreater(next(c.parts for c in t.crowd() if c.uid == kid["kid"]) >> 4 & 3, 0)
        self.assertIn("kid", t.fate.gift(4_000_000_000, 2, a.start))                            # пока нажимал, тот погиб: берём соседа
        b = next(c for c in rest if c.species != a.species)
        kid = t.fate.cross(a.uid, b.uid, a.start, b.start)
        self.assertIn("kid", kid)
        s = next(s for s in t.species() if s.id == kid["id"])
        self.assertGreater(game.Lab(lib).trial(list(s.code[:s.len])), 0)
        self.assertEqual(lib.aq_check(t.w), 0)
        for w in t.fate.f["watch"]:
            w["due"] = 0
        t.fate.turn()
        self.assertEqual([x["kind"] for x in t.note["log"]].count("fruit"), 3)

    def test_beast_eats_and_ends(self):
        t = self.tank()
        uid = t.fate.beast(200.0, 200.0)["uid"]
        self.assertIn("error", t.fate.beast(100.0, 100.0))
        lib.aq_step(t.w, 1e7)
        self.assertIn(uid, [c.uid for c in t.crowd()])                                          # соседи его не вытесняют
        for _ in range(400):
            if not t.fate.f["beast"]:
                break
            t.fate.turn()
            lib.aq_step(t.w, 2e4)
            self.assertEqual(lib.aq_check(t.w), 0)
        end = t.note["log"][-1]
        self.assertEqual(end["kind"], "beastend")
        self.assertGreater(end["ate"], 20)
        self.assertNotIn(uid, [c.uid for c in t.crowd()])

    def test_law_changes_life_and_survives_restart(self):
        t = self.tank()
        leaves = lambda: sum(c.parts >> 8 & 3 > 0 for c in t.crowd()) / t.world()["alive"]
        lib.aq_step(t.w, 1.5e8)
        before = leaves()
        t.fate.pass_law("night")
        t.save()
        again = aq.Tank(lib, t.dir)
        self.assertEqual(again.fate.sheet()["law"][0], "night")
        for x in (t, again):
            lib.aq_step(x.w, 1.5e8)
        t = again                                                                               # закон действует и после перезапуска
        self.assertLess(leaves(), before / 2)
        t.fate.f["law"]["until"] = 0
        t.fate.turn()
        self.assertNotIn("law", t.fate.sheet())

    def test_every_event_starts_and_ends(self):
        t = self.tank(age=3e8)
        for kind, plan in fate.EONS.items():
            n = len(t.note["log"])
            got = t.fate.begin(kind)
            self.assertNotIn("error", got, kind)
            self.assertTrue(len(t.note["log"]) > n)
            self.assertIn("error", t.fate.begin(kind) if plan or kind in ("mind", "beast") else {"error": 1})
            for back in (.3, .5, 1.01):
                if plan:
                    t.fate.f["eon"]["t"] = time.time() - back * plan[0] * 3600
                    self.assertGreater(t.fate.force() if back < 1 else 1, .5, kind)
                t.fate.turn()
                lib.aq_step(t.w, 4e6)
                self.assertEqual(lib.aq_check(t.w), 0, kind)
                t.state()
            self.assertNotIn("eon", t.fate.sheet())
        self.assertEqual([x["kind"] for x in t.note["log"]].count("eonend"), 4)
        if t.fate.f["mind"]:                                                # род мог и вымереть сам
            t.fate.f["mind"] |= {"until": 0, "n": 3}
            t.fate.turn()
        self.assertIn("mindend", [x["kind"] for x in t.note["log"]])

    def test_ice_kills_by_latitude_and_split_makes_walls(self):
        t = self.tank()
        lib.aq_eon(t.w, .7, 0, 0)
        lib.aq_step(t.w, 1.2e8)
        self.assertLess(t.world()["alive"], 1300)
        lib.aq_eon(t.w, 0, 0, 1)
        lib.aq_step(t.w, 1e8)
        self.assertGreater(t.world()["alive"], 300)
        self.assertEqual(lib.aq_check(t.w), 0)

    def test_burst_makes_freaks(self):
        a, b = self.tank(), self.tank()
        base = lib.aq_freaks(a.w)
        lib.aq_burst(a.w, 100000)
        for x in (a, b):
            lib.aq_step(x.w, 2e7)
            self.assertEqual(lib.aq_check(x.w), 0)
        self.assertGreater(lib.aq_freaks(a.w) - base, 5 * (lib.aq_freaks(b.w) - base))
        self.assertGreater(a.world()["alive"], 300)

    def test_mind_hunts_together_and_aliens_are_marked(self):
        t = self.tank()
        self.assertNotIn("error", t.fate.begin("mind"))
        for _ in range(200):
            t.fate.think()
            lib.aq_step(t.w, 2e4)
        self.assertGreater(t.fate.f["mind"]["ate"], 20)
        self.assertEqual(lib.aq_check(t.w), 0)
        root = t.fate.begin("alien")["id"]
        self.assertGreater(sum(s["alive"] for s in t.state()[0]["species"] if s.get("alien")), 8)
        self.assertIn(root, [m["id"] for m in t.note["mine"]])

    def test_crossroads(self):
        t = self.tank()
        for i in range(6):
            t.fate.f.update(eon=None, mind=None, beast=None)
            t.fate.ask()
            q = t.fate.f["fork"]
            self.assertEqual(len(set(q["pick"])), 3)
            self.assertIn("error", t.fate.choose(q["n"] + 1, 0))
            got = t.fate.choose(q["n"], i % 3)
            self.assertEqual((got["ok"], got["kind"]), (True, q["pick"][i % 3]))
            self.assertEqual(lib.aq_check(t.w), 0)
        t.fate.ask()
        t.fate.f["fork"]["until"] = 0
        t.fate.f.update(eon=None, mind=None, beast=None)
        t.fate.turn()
        self.assertEqual([x for x in t.note["log"] if x["kind"] in ("eon", "beast")][-1]["by"], "world")     # не ответили: мир решил сам
        t.fate.f["fork"] = {"kind": "sun", "n": 9, "until": 0}                                    # вопрос прошлой версии не мешает запуститься
        t.save()
        self.assertNotIn("fork", aq.Tank(lib, t.dir).fate.sheet())


class Disk(unittest.TestCase):
    def test_save_load_and_damage(self):
        d = Path(tempfile.mkdtemp(dir=TMP))
        t = aq.Tank(lib, d, seed=4)
        lib.aq_step(t.w, 2e6)
        t.save()
        old = C.string_at(t.w, t.size)
        lib.aq_step(t.w, 2e6)
        t.save()
        saved = lambda t: C.string_at(t.w, t.size)                             # рядом с миром лежат части тел и сытость, на диск они не идут
        self.assertEqual(saved(aq.Tank(lib, d)), saved(t))
        (d / "world.gz").write_bytes((d / "world.gz").read_bytes()[:500])     # оборванная запись: берём прошлую
        self.assertEqual(saved(aq.Tank(lib, d)), old)
        (d / "world.gz.old").write_bytes(b"junk")
        self.assertNotEqual(saved(aq.Tank(lib, d)), old)                       # новый мир, старое отложено в сторону
        self.assertTrue(list(d.glob("*.bad-*")))

    def test_history_is_thinned(self):
        t = aq.Tank(lib, tempfile.mkdtemp(dir=TMP), seed=4)
        for i in range(2500):
            t.note["history"].append([i, 1, 0, {}])
            if len(t.note["history"]) > 900:
                t.sample(i)
        self.assertLessEqual(len(t.note["history"]), 901)
        self.assertEqual(t.note["history"][0][0], 0)


class Site(unittest.TestCase):
    def test_snapshot_is_small_clean_and_replays(self):
        t = aq.Tank(lib, tempfile.mkdtemp(dir=TMP), seed=5)
        lib.aq_step(t.w, 6e8)                                                                   # к этому возрасту уже есть хищники
        t.sample(1000)
        t.drought(1, 1, real=True)
        t.set_weather(None, True)
        s = aq.snapshot(t, frames=5, sleep=lambda _: lib.aq_step(t.w, 45000))
        text = json.dumps(s)
        self.assertLess(len(text), 200_000)
        self.assertIsNone(aq.SECRET.search(text))
        self.assertNotIn("temp", text)
        roles = {"free", "parasite", "thief", "social"}                                         # других слов прежний блок на сайте не знает
        self.assertLessEqual({x["role"] for x in s["film"]["species"]} | {b["role"] for b in s["book"].values()}, roles)
        self.assertFalse({"drought", "winter", "spring"} & {x["kind"] for x in s["log"]})       # жара и обрывы дома не публикуются
        self.assertIn("start", [x["kind"] for x in s["log"]])
        m, alive = s["film"], {}
        self.assertNotIn("winter", s["world"])
        n = 0
        for dead, born in [([], m["start"]), *m["steps"]]:
            for u in dead:
                del alive[u]
            for i in range(0, len(born), 4):
                alive[n] = born[i:i + 4]
                n += 1
        head, raw = t.state()
        now = (aq.Out * (len(raw) // C.sizeof(aq.Out))).from_buffer_copy(raw)
        self.assertEqual(sorted((c.start, c.size) for c in now), sorted((a, b) for a, b, _, bud in alive.values() if not bud))


    def test_publish_to_own_branch_and_quiet_failures(self):
        repo, d = Path(tempfile.mkdtemp(dir=TMP)), Path(tempfile.mkdtemp(dir=TMP))
        subprocess.run(["git", "init", "-q", "--bare", str(repo)], check=True)
        aq.DATA, aq.REMOTE = d, str(repo)
        real = aq.urllib.request.urlopen
        aq.urllib.request.urlopen = lambda *a, **k: io.BytesIO(b'{"schema": 1}')
        try:
            self.assertEqual(aq.publish(), 0)
            got = subprocess.run(["git", "--git-dir", str(repo), "show", "aquarium:aquarium.json"], capture_output=True, text=True).stdout
            self.assertEqual(got, '{"schema": 1}')
            aq.urllib.request.urlopen = lambda *a, **k: io.BytesIO(b'{"x": "192.168.1.1"}')
            self.assertEqual([aq.publish() for _ in range(19)], [0] * 17 + [1, 0])       # один алерт, а не каждые 20 минут
        finally:
            aq.urllib.request.urlopen = real


class Pages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        aq.Web.tank = aq.Tank(lib, tempfile.mkdtemp(dir=TMP), seed=5)
        cls.s = ThreadingHTTPServer(("127.0.0.1", 0), aq.Web)
        threading.Thread(target=cls.s.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.s.shutdown()
        cls.s.server_close()

    def ask(self, method, path, body=None, **head):
        c = http.client.HTTPConnection("127.0.0.1", self.s.server_port)
        c.request(method, path, body, {k.replace("_", "-"): v for k, v in head.items()})
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, body

    def test_pages(self):
        for p in ("/", "/page.js", "/fate.js", "/models.js", "/shaders.js", "/planet.js", "/field.js", "/api/frame", "/api/history", "/api/species/1", "/fonts/piazzolla-latin-wght-normal.woff2"):
            self.assertEqual(self.ask("GET", p)[0], 200, p)
        for p in ("/aquarium.py", "/fonts/../aquarium.py", "/../aquarium.py", "/api/species/99999", "/api/species/x"):
            self.assertEqual(self.ask("GET", p)[0], 404, p)

    def test_disasters_only_from_own_page(self):
        good, me = json.dumps({"x": 10, "y": 10}), f"http://127.0.0.1:{self.s.server_port}"
        self.assertEqual(self.ask("POST", "/api/meteor", good, Content_Type="application/json")[0], 403)
        self.assertEqual(self.ask("POST", "/api/meteor", good, Content_Type="application/json", Origin="http://evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/meteor", good, Content_Type="text/plain", Origin=me)[0], 403)
        for bad in ("{}", "[]", "x", '{"x": 1e99, "y": 1}', '{"x": NaN, "y": 1}', '{"x": -1, "y": 1}', '{"x": "a", "y": 1}'):
            self.assertEqual(self.ask("POST", "/api/meteor", bad, Content_Type="application/json", Origin=me)[0], 400, bad)
        self.assertEqual(self.ask("POST", "/api/meteor", "x" * 5000, Content_Type="application/json", Origin=me)[0], 413)
        self.assertEqual(self.ask("POST", "/api/meteor", good, Content_Type="application/json", Origin=me)[0], 200)
        self.assertEqual(self.ask("POST", "/api/drought", good, Content_Type="application/json", Origin=me)[0], 429)


    def test_powers_are_checked(self):
        me = f"http://127.0.0.1:{self.s.server_port}"
        def ask(what, body):
            aq.Web.last["act"] = 0
            return self.ask("POST", "/api/" + what, body, Content_Type="application/json", Origin=me)[0]
        self.assertEqual(self.ask("POST", "/api/law", '{"kind": "night"}', Content_Type="application/json", Origin="http://evil.example")[0], 403)
        for what, bad in (("gift", "{}"), ("gift", '{"uid": 1.5, "part": 1}'), ("gift", '{"uid": 1, "part": 8}'), ("gift", '{"uid": 99999999999999, "part": 1}'), ("gift", '{"uid": 1, "part": 1, "cell": -5}'),
                          ("cross", '{"a": 1}'), ("cross", "[]"), ("beast", '{"x": NaN, "y": 1}'), ("law", '{"kind": "x"}'), ("law", '{"kind": []}'), ("eon", '{"kind": "x"}'), ("eon", '{"kind": []}'), ("eon", '{"kind": "mind", "uid": -1}'), ("fork", '{"n": 1, "pick": 3}'), ("fork", '{"n": true, "pick": 0}')):
            self.assertEqual(ask(what, bad), 400, (what, bad))
        self.assertEqual(ask("sheet", "{}"), 404)
        self.assertEqual(ask("play/start", "{}"), 404)
        self.assertEqual(ask("fork", '{"n": 9, "pick": 0}'), 409)
        self.assertEqual(ask("law", '{"kind": "peace"}'), 200)

    def test_release_is_checked(self):
        me, ok = f"http://127.0.0.1:{self.s.server_port}", {"x": 5, "y": 5, "code": "1111abcdef012345", "name": "Мой <b>"}
        ask = lambda **k: self.ask("POST", "/api/release", json.dumps({**ok, **k}).encode(), Content_Type="application/json", Origin=me)[0]
        for bad in ({"code": "123"}, {"code": "z" * 20}, {"code": "1" * 241}, {"code": 5}, {"name": "  "}, {"name": "a\u0000b"}, {"name": "\u202eabc"}, {"x": 900}):
            self.assertEqual(ask(**bad), 400, bad)
        aq.Web.last["act"] = 0
        self.assertEqual(ask(), 200)
        aq.Web.last["act"] = 0
        self.assertEqual(ask(), 409)
        self.assertEqual(self.ask("GET", "/api/creature/99999999")[0], 404)


class Weather(unittest.TestCase):
    def test_offline_from_ping_log(self):
        f = Path(TMP) / "ping.log"
        aq.PING_LOG = f
        ok = "2026-12-24 10:00:01 192.168.1.1 loss=0% avg=3ms\n2026-12-24 10:00:01 8.8.8.8 loss=0% avg=70ms\n2026-12-24 10:00:01 1.1.1.1 loss=100% avg=NAms\n"
        f.write_text(ok)
        self.assertFalse(aq.offline())
        f.write_text(ok + ok.replace("8.8.8.8 loss=0%", "8.8.8.8 loss=100%"))
        self.assertTrue(aq.offline())


if __name__ == "__main__":
    unittest.main()
