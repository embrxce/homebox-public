"""python3 -m unittest: поддельный API по схеме v4, без сети и без настоящих данных."""
import gzip, json, math, os, random, sqlite3, stat, struct, subprocess, tempfile, threading, time, unittest, uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock
import flicks
import replays
import valcoach as v
import web

ME = "me"


def ref(p, team):
    return dict(puuid=p, name=p, tag="T", team=team)


def player(p, team, kills=0, deaths=0, dmg=1000, hs=10, agent="Jett"):
    return dict(puuid=p, name=p, tag="T", team_id=team, party_id=p, agent=dict(id="a", name=agent), tier=dict(id=12, name="Gold 1"),
                stats=dict(score=0, kills=kills, deaths=deaths, assists=0, headshots=hs, bodyshots=60, legshots=30, damage=dict(dealt=dmg, received=0)))


def kill(r, t, a, b, assist=(), gun="Vandal"):
    return dict(weapon=dict(id="w", name=gun, type="Weapon"), round=r, time_in_round_in_ms=t, time_in_match_in_ms=t, killer=a, victim=b, assistants=list(assist), location=dict(x=0, y=0))


def match(started, players, kills, rounds=2, won=13, lost=7, mid=None, queue="competitive", map_="Ascent", done=True):
    iso = datetime.fromtimestamp(started, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return dict(metadata=dict(match_id=mid or str(uuid.uuid4()), map=dict(id="m", name=map_), started_at=iso, game_length_in_ms=2_000_000,
                              is_completed=done, queue=dict(id=queue, name=None, mode_type=None)),
                players=players, kills=kills, rounds=[dict(id=i, stats=[], result="Elimination", winning_team="Red" if i % (won + lost) < won else "Blue") for i in range(rounds)],
                teams=[dict(team_id="Red", won=won > lost, rounds=dict(won=won, lost=lost)), dict(team_id="Blue", won=lost > won, rounds=dict(won=lost, lost=won))])


def hit(m, r, a, b, head, body=0):
    m["rounds"][r]["stats"].append(dict(player=a, damage_events=[dict(player=b, headshots=head, bodyshots=body, legshots=0, damage=1)]))


def season(n=45, seed=3, end=None):
    """Случайные матчи, где «я» умираю первым чаще остальных."""
    R, end = random.Random(seed), end or time.time() - 3600
    red, blue = [ME] + [f"r{i}" for i in range(4)], [f"b{i}" for i in range(5)]
    team = {**dict.fromkeys(red, "Red"), **dict.fromkeys(blue, "Blue")}
    out, mmr, elo, t = [], [], 1230, end - n * 9 * 3600
    for i in range(n):
        t += R.choice([2700, 2700, 50000])
        kills = []
        K, D = dict.fromkeys(team, 0), dict.fromkeys(team, 0)
        won, lost = (13, R.randint(3, 11)) if R.random() < .5 else (R.randint(3, 11), 13)
        for r in range(won + lost):
            alive, clock = {"Red": list(red), "Blue": list(blue)}, 15000
            for j in range(R.randint(5, 8)):
                side = R.choice(["Red", "Blue"])
                foe = "Blue" if side == "Red" else "Red"
                if not alive[side] or not alive[foe]:
                    break
                a = R.choice(alive[side])
                b = ME if j == 0 and foe == "Red" and R.random() < .35 else R.choice(alive[foe])
                alive[foe].remove(b); clock += R.randint(800, 12000); K[a] += 1; D[b] += 1
                kills.append(kill(r, clock, ref(a, side), ref(b, foe)))
        ps = [player(p, team[p], K[p], D[p], K[p] * 140 + R.randint(0, 600), R.randint(12, 32), R.choice(["Jett", "Reyna", "Omen"])) for p in team]
        m = match(t, ps, kills, won + lost, won, lost, map_=R.choice(["Ascent", "Haven", "Lotus", "Split", "Bind"]))
        R.shuffle(m["rounds"]); wins = [x["winning_team"] for x in m["rounds"]]; m["rounds"].sort(key=lambda x: x["id"])
        for x, w in zip(m["rounds"], wins): x["winning_team"] = w
        for k in kills:
            k["weapon"]["name"] = R.choice(["Vandal", "Vandal", "Phantom", "Sheriff"])
            tap = R.random() < .3
            hit(m, k["round"], k["killer"], k["victim"], 1 if tap else R.randint(0, 1), 0 if tap else R.randint(1, 4))
        ch = R.randint(14, 24) if won > lost else -R.randint(12, 22)
        elo = max(1000, elo + ch)
        mmr.append(dict(match_id=m["metadata"]["match_id"], date=m["metadata"]["started_at"], tier=dict(id=1, name=["Silver 2", "Silver 3", "Gold 1", "Gold 2", "Gold 3", "Platinum 1"][min(5, elo // 100 - 10)]), rr=elo % 100, last_change=ch, elo=elo))
        out.append(m)
    shift = end - (t + 2000)
    for m, h in zip(out, mmr):
        s = datetime.fromtimestamp(v.epoch(m["metadata"]["started_at"]) + shift, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        m["metadata"]["started_at"] = h["date"] = s
    return out[::-1], mmr[::-1]


class Api(BaseHTTPRequestHandler):
    matches, mmr, fail, seen = [], [], 0, []

    def do_GET(self):
        Api.seen.append((self.path, self.headers.get("Authorization")))
        if Api.fail:
            Api.fail -= 1
            self.send_response(429); self.send_header("Retry-After", "0"); self.end_headers(); return
        if self.headers.get("Authorization") != "K":
            self.send_response(401); self.end_headers(); return
        if "/account/" in self.path:
            d = dict(puuid=ME, region="eu", name="Ник", tag="T")
        elif "/mmr-history/" in self.path:
            d = dict(history=Api.mmr)
        else:
            s = int(self.path.split("start=")[1])
            d = Api.matches[s:s + 10]
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(dict(status=200, data=d)).encode())

    def log_message(self, *a): pass


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(); d = Path(self.d.name)
        self.srv = HTTPServer(("127.0.0.1", 0), Api); threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        Api.matches, Api.mmr, Api.fail, Api.seen = [], [], 0, []
        v.HOME, v.CONF, v.API, v.PINGLOG = d / "data", d / "c/config.json", f"http://127.0.0.1:{self.srv.server_port}", str(d / "ping.log")
        v.CONF.parent.mkdir(); v.CONF.write_text(json.dumps(dict(key="K", puuid=ME, region="eu")))
        os.environ["VALCOACH_PAUSE"] = "0"
        p = mock.patch.object(v.subprocess, "run"); self.run_ = p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); self.d.cleanup()


class Metrics(unittest.TestCase):
    def m(self, kills, rounds=1):
        return v.player_metrics(match(0, [player(ME, "Red", 0, 1), player("r1", "Red"), player("b1", "Blue"), player("b2", "Blue")], kills, rounds))
    R, R1, B1, B2 = ref(ME, "Red"), ref("r1", "Red"), ref("b1", "Blue"), ref("b2", "Blue")

    def test_traded_death_counts(self):
        x = self.m([kill(0, 1000, self.B1, self.R), kill(0, 5900, self.R1, self.B1)])[ME]
        self.assertEqual((x["kast"], x["fd"], x["traded"]), (100, 100, 100))

    def test_late_trade_does_not_count(self):
        x = self.m([kill(0, 1000, self.B1, self.R), kill(0, 6100, self.R1, self.B1)])[ME]
        self.assertEqual((x["kast"], x["traded"]), (0, 0))

    def test_survival_and_assist(self):
        x = self.m([kill(0, 1, self.R1, self.B1, [self.R]), kill(0, 9000, self.B2, self.R)], 2)[ME]
        self.assertEqual((x["kast"], x["fd"]), (100, 0))

    def test_teamkill_and_spike_are_not_first_blood(self):
        x = self.m([kill(0, 1, self.R, self.R), kill(0, 9, self.R1, self.B1)])
        self.assertEqual((x[ME]["fd"], x["b1"]["fd"], x[ME]["kast"]), (0, 100, 0))

    def test_draw_and_no_shots(self):
        p = player(ME, "Red"); p["stats"].update(headshots=0, bodyshots=0, legshots=0)
        r = v.parse(match(0, [p, player("b1", "Blue")], [], 2, 12, 12), ME)
        self.assertEqual((r["result"], json.loads(r["me"])["hs"]), ("draw", None))


class Aim(unittest.TestCase):
    def test_one_bullet_kills(self):
        R, B1, B2, B3, B4 = ref(ME, "Red"), *(ref(f"b{i}", "Blue") for i in range(1, 5))
        m = match(0, [player(ME, "Red"), player("b1", "Blue")],
                  [kill(0, 1, R, B1), kill(0, 2, R, B2), kill(0, 3, R, B3, gun="Judge"), kill(0, 4, R, B4, gun=None), kill(1, 1, R, B1)])
        for b, h, o in ((B1, 1, 0), (B2, 1, 2), (B3, 1, 0)): hit(m, 0, R, b, h, o)
        hit(m, 1, R, B1, 0, 4)
        self.assertEqual(v.gun_kills(m), {ME: {"Vandal": [3, 1, 2, 8]}})
        self.assertAlmostEqual(v.player_metrics(m)[ME]["tap"], 100 / 3)
        self.assertIsNone(v.player_metrics(m)["b1"]["tap"])


class Score(unittest.TestCase):
    R, R1, B1, B2, B3 = ref(ME, "Red"), ref("r1", "Red"), ref("b1", "Blue"), ref("b2", "Blue"), ref("b3", "Blue")
    REF = dict(stats={k: [0, 1] for k in v.WEIGHTS})

    def perf(self, kills, rounds=1, won=13, lost=0):
        m = match(0, [player(ME, "Red", 1, 1), player("r1", "Red"), player("b1", "Blue"), player("b2", "Blue"), player("b3", "Blue")], kills, rounds, won, lost)
        return v.performance(m, v.player_metrics(m), ME)

    def test_clutch_counts_enemies_left(self):
        ks = [kill(0, 1, self.R, self.B1), kill(0, 2, self.B2, self.R1), kill(0, 3, self.R, self.B2), kill(0, 4, self.R, self.B3)]
        p = self.perf(ks); self.assertEqual(p["me"]["clutch"], [[2, True]])
        self.assertEqual(p["rounds"], [dict(win=True, k=3, d=0, fc=1, x=2)])
        self.assertEqual(self.perf(ks, won=0, lost=13)["me"]["clutch"], [[2, False]])

    def test_revived_teammate_is_alive(self):
        ks = [kill(0, 1, self.B2, self.R1), kill(0, 5000, self.R, self.B1), kill(0, 9000, self.R1, self.B2)]
        self.assertEqual(self.perf(ks)["me"]["clutch"], [])

    def test_clutch_points(self):
        self.assertEqual([v.clutch_points(c) for c in ([], [[1, True]], [[2, True]], [[1, False]], [[3, False]], [[5, True]] * 3)], [0, 20, 35, -20, 0, 120])

    USUAL = dict(hs=27, tap=38, pm=0, vol=3.3, kast=72, clutch=[], fk=2, fd=2, n=21, hits=50, gk=14)
    def sc(self, **k): return v.score(dict(self.USUAL, **k), self.REF)
    def kd(self, k, d, n, **x): return self.sc(pm=(k - d) / n ** .5, vol=k / n ** .5, n=n, gk=k - 1, hits=k * 4, **x)

    def test_scale_is_absolute(self):
        self.assertTrue(180 < self.sc()["total"] < 300, self.sc())
        self.assertGreater(self.kd(32, 5, 16, hs=60, tap=85, kast=100, fk=5, fd=0)["total"], 950)   # рекорд VCT
        good = self.kd(33, 12, 20, hs=41, tap=54, kast=85, fk=5, fd=2)["total"]; self.assertTrue(600 < good < 850, good)
        self.assertGreater(good, self.kd(25, 14, 20, hs=64, tap=70, kast=75, fk=3, fd=2)["total"])

    def test_real_order(self):
        phoenix = self.kd(33, 12, 21, hs=41, tap=66, kast=76, fk=5, fd=1, clutch=[[1, False]])["total"]; reyna = self.kd(25, 14, 19, hs=64, tap=80, kast=74, fk=5, fd=0)["total"]
        self.assertGreater(phoenix, reyna); self.assertLess(self.kd(8, 1, 4, hs=50, tap=80, kast=100, fk=2, fd=0)["total"], 300)

    def test_clutch_and_first_contact(self):
        a = self.sc()["raw"]; self.assertGreater(self.sc(clutch=[[1, True]])["raw"], a); self.assertGreater(self.sc(fk=6)["raw"], a); self.assertLess(self.sc(fd=6)["raw"], a)

    def test_dying_more_than_killing_is_capped(self):
        x = self.sc(pm=-.1, hs=60, tap=85, vol=6, kast=100, fk=8, fd=0); self.assertEqual((x["cap"], x["total"]), ("kills", 400))

    def test_surrendered_rounds_are_dropped(self):
        m = match(0, [player(ME, "Red", dmg=600), player("b1", "Blue")], [kill(0, 1, self.B1, self.R)], 6, 0, 6)
        m["rounds"] += [dict(id=i, stats=[], result="Surrendered", winning_team="Blue") for i in range(6, 13)]
        me = json.loads(v.parse(m, ME)["me"]); self.assertEqual(me["adr"], 100); self.assertAlmostEqual(me["kast"], 500 / 6)

    def test_abilities_are_not_bullets(self):
        for w, n in ((dict(id="x", name="Blade Storm", type="Ability"), 0), (dict(id="856d9a7e-4b06-dc37-15dc-9d809c37cb90", name=None, type="Weapon"), 1)):
            k = kill(0, 1, self.R, self.B1); k["weapon"] = w
            m = match(0, [player(ME, "Red"), player("b1", "Blue")], [k]); hit(m, 0, self.R, self.B1, 1)
            self.assertEqual(len(v.gun_kills(m)), n)


class Flow(Base):
    def test_best_game_is_first(self):
        Api.matches, Api.mmr = season(30); v.sync(); c = v.db(); ms = v.rows(c)
        top, n, _ = v.best_games(c); self.assertEqual((n, top[0]["score"]["total"]), (30, max(m["score"]["total"] for m in ms)))
        self.assertEqual(web.data(c, "competitive")["best"]["games"][0]["score"]["total"], top[0]["score"]["total"])

    def test_backfill_loads_beyond_first_hundred(self):
        Api.matches, Api.mmr = season(125); v.sync(); n = lambda: v.db().execute("SELECT count(*) n FROM matches").fetchone()["n"]
        self.assertEqual(n(), 100); v.backfill(); self.assertEqual(n(), 125)

    def test_places_and_board(self):
        Api.matches, Api.mmr = season(30); v.sync(); c = v.db(); r = v.reference(c); p = dict(v.rows(c)[0]["perf"]["me"])
        lo, hi = v.places(dict(p, hs=0, fd=p["n"]), r), v.places(dict(p, hs=100, fd=0), r); self.assertEqual((lo["hs"], hi["hs"], lo["fd"]), (1, 99, 1)); self.assertGreater(hi["fd"], 50)
        m = web.data(c, "competitive")["matches"][0]; b = m["board"]; me = [x for x in b if x["me"]]
        self.assertEqual([x["score"] for x in me], [m["score"]["total"]]); self.assertEqual([x["score"] for x in b], sorted((x["score"] for x in b), reverse=True))

    def test_old_matches_open_on_demand(self):
        Api.matches, Api.mmr = season(70); v.sync(); c = v.db(); d = web.data(c, "competitive"); self.assertEqual((len(d["matches"]), len(d["older"])), (60, 10))
        m = web.match(c, d["older"][-1]["id"]); self.assertEqual(m["score"]["total"], d["older"][-1]["score"]["total"]); self.assertTrue(m["board"]); self.assertIsNone(web.match(c, "нет"))

    def test_kovaak_first_shot(self):
        d = Path(tempfile.mkdtemp()); head = "Kill #,Timestamp,Bot,Weapon,TTK,Shots,Hits,Accuracy,Damage Done,Damage Possible,Efficiency,Cheated,OverShots\r\n"
        body = "".join(f"{i},20:00:00.0,t,BB Gun,0.1s,{2 if i % 5 == 0 else 1},1,1,1,1,1,0,0\r\n" for i in range(1, 21)); end = "\r\nHit Count:,20\r\nMiss Count:,5\r\nScore:,650.5\r\nSens Scale:,Valorant\r\nHoriz Sens:,0.12\r\n"
        for name in ("1wall 6targets small", "Pokeball Frenzy Auto Small"):
            f = d / f"{name} - Challenge - 2026.12.20-20.24.09 Stats.csv"; f.write_bytes((head + body + end).encode()); os.utime(f, (1, 1))
        (d / "мусор Stats.csv").write_text("x"); Api.matches, Api.mmr = season(12)
        with mock.patch.object(v, "KOVAAK", d): v.sync(); v.sync()
        c = v.db(); p = v.aim_progress(c); self.assertEqual({k: (len(x), x[0]["first"], x[0]["acc"], x[0]["score"]) for k, x in p.items()}, {"1wall 6targets small": (1, 80, 80, 650.5), "Pokeball Frenzy Auto Small": (1, None, 80, 650.5)})
        rep = v.report(c, int(datetime(2026, 12, 22, tzinfo=v.TZ).timestamp())); self.assertEqual(rep["kovaak"]["week"]["1wall 6targets small"]["first"], 80); self.assertEqual(web.aim(c)["days"], [])

    def test_flicks_from_mouse_log(self):
        """Рука, которая всегда проскакивает цель на 12%: запись мыши и Stats.csv проходят весь путь до страницы."""
        d, R, deg = Path(tempfile.mkdtemp()), random.Random(1), .07 * .3; (d / "mouse").mkdir()
        t0 = (int(time.time()) - 3600) * 1000; T, X, Y, last, ev, kills = t0, 0, 0, t0, b"", []
        def put(at, dx=0, dy=0, e=0):
            nonlocal ev, last
            ev += flicks.REC.pack(at - last, dx, dy, e); last = at
        def go(x, y, ms):
            nonlocal T, X, Y
            a, b = X, Y
            for k in range(1, ms + 1):
                u = k / ms; s = 10 * u ** 3 - 15 * u ** 4 + 6 * u ** 5; nx, ny = round(a + (x - a) * s), round(b + (y - b) * s); T += 1; put(T, nx - X, ny - Y); X, Y = nx, ny
        for _ in range(30):
            a, z = R.uniform(0, 6.28), R.uniform(6, 15) / deg; x, y, gx, gy = X, Y, math.cos(a) * z, math.sin(a) * z
            T += 100; go(x + gx * 1.12, y + gy * 1.12, 160); T += 25; go(x + gx, y + gy, 90); T += 40; put(T, e=1); put(T + 50, e=2); kills.append(T + 300); T += 60
        local = lambda ms: datetime.fromtimestamp(ms / 1000, v.TZ)
        blob = gzip.compress(b"AIM1" + struct.pack("<q", t0) + ev); (d / "mouse" / f"{local(t0):%Y%m%d-%H%M%S}-000.aim.gz").write_bytes(blob[:-4])   # хвост оборван
        f = d / f"1wall 6targets small - Challenge - {local(kills[-1] + 1000):%Y.%m.%d-%H.%M.%S} Stats.csv"
        f.write_text("Kill #,Timestamp,Bot,Weapon,TTK,Shots,Hits,Accuracy,Damage Done,Damage Possible,Efficiency,Cheated,OverShots\n" + "".join(f"{i},{local(k):%H:%M:%S.%f},t,g,0.1s,1,1,1,1,1,1,0,0\n" for i, k in enumerate(kills, 1)) + "\nHit Count:,30\nMiss Count:,0\nScore:,700\nSens Scale:,Valorant\nHoriz Sens:,0.3\n"); os.utime(f, (1, 1))
        Api.matches, Api.mmr = season(12)
        with mock.patch.object(v, "KOVAAK", d): v.sync(); v.sync()
        c = v.db(); x = web.data(c, "competitive")["flicks"]; s = x["sum"]
        self.assertEqual((x["total"], s["n"], s["first"], x["problem"][0]), (1, 29, 100, "over")); self.assertGreater(s["over"], 90); self.assertAlmostEqual(s["bias"], 1.26, delta=.35)
        self.assertEqual(v.report(c, int(time.time()) + 1)["flicks"]["week"]["over"], s["over"])

    def replay(self, d, stop, mid="r", hit=False, deals=True):
        """Повтор из 20 стычек: враг в 15 м, рывок 10° вправо останавливается на stop градусов от головы. Ещё выстрел в никуда и нож."""
        f = d / mid; f.mkdir(parents=True); me, foe, shots, dmg = [], [], [], []
        for n in range(20):
            t0 = 10_000 + n * 5000
            for t in range(t0, t0 + 2000, 8):
                k = min(1, max(0, (t - t0 - 700) / 200)); me.append((t, 1, 0, 0, 0, 350 + (10 + stop) * k, 0, 0, 0)); foe.append((t, 1, "p1", 1500, 0, 0, 180, 0))
            a = math.radians(stop)
            shots += [(t0 + 950 + i * 100, 1, "me", g, 1, 0, 0, 76, math.cos(a), math.sin(a), 0) for i, g in enumerate(["Vandal", "Vandal", "Knife"])]
            shots.append((t0 + 1700, 1, "me", "Vandal", 1, 0, 0, 76, -1, 0, 0))
            if deals: dmg.append((t0 + 950, 1, "me", "p1", "Vandal", "Head", 0) if hit else (t0 + 1300, 1, "p1", "me", "Vandal", "Spine1", 0))
        put = lambda n, h, rows: (f / n).write_text(h + "\n" + "".join(",".join(map(str, r)) + "\n" for r in rows))
        put("move_me.csv", "time_ms,round,x,y,z,yaw,pitch,vx,vy", me); put("move_others_1.csv", "time_ms,round,player,x,y,z,yaw,pitch", foe)
        put("shots.csv", "time_ms,round,player,weapon,pellet,start_x,start_y,start_z,dir_x,dir_y,dir_z", shots); put("damage.csv", "time_ms,round,attacker,victim,weapon,bone,killed", dmg); put("crouch.csv", "time_ms,round,player,crouch_held", [])
        (f / "info.json").write_text(json.dumps(dict(teams=dict(me="A", p1="B")))); return f

    def test_bullets_from_replay(self):
        d = Path(tempfile.mkdtemp())
        for stop, kind, cm in ((-2, "under", -52), (2, "over", 52), (.1, "ok", 3)):
            x = replays.duels(replays.Match(self.replay(d, stop, kind))); s = replays.summary(x)
            self.assertEqual((len(x), {i["kind"] for i in x}, len(x[0]["shots"]), x[0]["first"]), (20, {kind}, 2, None)); self.assertAlmostEqual(x[0]["shots"][0][0], cm, delta=2); self.assertAlmostEqual(x[0]["size"], 10, delta=.1)
            self.assertEqual((replays.problem(s)[0], s[kind]), (kind, 100))
        self.assertEqual(replays.duels(replays.Match(self.replay(d, -2, "quiet", deals=False))), [])      # без урона стычка не подтверждена
        x = replays.duels(replays.Match(self.replay(d, -2, "hit", hit=True))); self.assertEqual((x[0]["first"], x[0]["kind"]), ("head", "ok"))      # попадание важнее расчёта

    def test_new_replays_queue(self):
        d = Path(tempfile.mkdtemp()); r = d / "in"; r.mkdir(); ids = [str(uuid.uuid4()) for _ in range(4)]
        for i in ids: (r / f"{i}.vrf").touch(); os.utime(r / f"{i}.vrf", (1, 1))
        os.utime(r / f"{ids[3]}.vrf"); (r / "чужое.vrf").touch(); (d / "csv" / ids[0]).mkdir(parents=True)      # готовый, свежий недокопированный, лишний
        run = d / "run"; run.write_text(f'#!/bin/bash\necho $1 >> {d}/seen\n[ $1 != {ids[1]} ] && mkdir {d}/csv/$1\n'); run.chmod(0o755)
        for _ in range(2): self.assertEqual(subprocess.Popen([web.HERE / "replay/new.sh"], stdout=subprocess.DEVNULL, env=dict(os.environ, VRF_HOME=str(d), VRF_REPLAYS=str(r), VRF_RUN=str(run))).wait(), 0)
        self.assertEqual(sorted((d / "seen").read_text().split()), sorted(ids[1:3])); self.assertTrue((d / "skip" / ids[1]).exists())

    def test_replays_reach_page(self):
        Api.matches, Api.mmr = season(12); d = Path(tempfile.mkdtemp()); mid = Api.matches[0]["metadata"]["match_id"]
        self.replay(d, -2, mid); self.replay(d, -2, "unknown"); bad = self.replay(d, -2, Api.matches[1]["metadata"]["match_id"]); (bad / "damage.csv").unlink()
        with mock.patch.object(v, "REPLAYS", d): v.sync(); v.sync()
        x = web.data(v.db(), "competitive")["duels"]; self.assertEqual((x["total"], x["problem"][0], len(x["first"]), len(x["all"])), (1, "under", 20, 40)); self.assertIn("day", x["line"][0])
        self.assertEqual(v.report(v.db(), int(time.time()) + 1)["duels"]["week"]["under"], 100)

    def test_unknown_sens_scale_is_skipped(self):
        self.assertIsNone(flicks.per_count({"Sens Scale": "Чужая", "Horiz Sens": "1"})); self.assertAlmostEqual(flicks.per_count({"Sens Scale": "cm/360", "Horiz Sens": "40", "DPI": "800"}), 360 / (40 / 2.54 * 800))

    def test_scale_freezes(self):
        Api.matches, Api.mmr = season(40); v.sync(); c = v.db(); a = [m["score"]["total"] for m in v.rows(c)]
        c.execute("DELETE FROM matches WHERE match_id IN (SELECT match_id FROM matches ORDER BY started LIMIT 5)"); c.commit()
        self.assertEqual([m["score"]["total"] for m in v.rows(c)], a[:35]); self.assertEqual(json.loads(v.kv(c, "ref"))["n"], 40)

    def test_head_kills_and_scale_stays(self):
        a, b, c_ = ref("me", "Red"), ref("x", "Blue"), ref("y", "Blue")
        m = match(1, [player("me", "Red"), player("x", "Blue"), player("y", "Blue")], [kill(0, 1, a, b), kill(0, 2, a, c_), kill(1, 1, a, b), kill(1, 2, a, ref("z", "Red"))]); hit(m, 0, a, b, 1, 3); hit(m, 0, a, c_, 0, 4); hit(m, 1, a, b, 1)
        m["kills"][2]["weapon"]["type"] = "Ability"; self.assertEqual(v.head_kills(m), {"me": [3, 1]})      # своих не считаем, способность не хедшот
        Api.matches, Api.mmr = season(40); v.sync(); c = v.db(); old = json.loads(v.kv(c, "ref")); was = [x["score"]["total"] for x in v.rows(c)]
        for k in ("pct", "avg"): del old[k]["hk"]
        old["q"][0] = -1; v.kv(c, "ref", json.dumps(old)); new = v.reference(c)
        self.assertIn("hk", new["pct"]); self.assertEqual((new["q"], new["pct"]["hs"]), (old["q"], old["pct"]["hs"])); self.assertEqual([x["score"]["total"] for x in v.rows(c)], was)
        x = web.data(c, "competitive")["matches"][0]; self.assertTrue(0 <= x["hk"] <= 100); self.assertIn("hk", x["place"])

    def test_art_is_cached_and_paths_are_strict(self):
        u = "0" * 8 + "-0000-0000-0000-" + "0" * 12; rel = f"agents/{u}/fullportrait"
        with mock.patch.object(web.urllib.request, "urlopen") as o:
            o.return_value.__enter__.return_value.read.return_value = b"png"; v.HOME.mkdir(parents=True)
            self.assertEqual((web.art(rel), web.art(rel)), (b"png", b"png")); o.assert_called_once()
        self.assertTrue(web.ART_PATH.fullmatch(f"/art/{rel}.png"))
        for bad in ("/art/../valcoach.db", f"/art/agents/{u}/../x.png", f"/art/{rel}.png/.."): self.assertIsNone(web.ART_PATH.fullmatch(bad))

    def test_fx_paths_and_sounds(self):
        for good in ("/fx/clove.mp4", "/fx/sova.json", "/fx/flash.mp3"): self.assertTrue(web.FX_PATH.fullmatch(good))
        for bad in ("/fx/../valcoach.db", "/fx/a/b.mp4", "/fx/x.py", "/fx/clove.mp4/.."): self.assertIsNone(web.FX_PATH.fullmatch(bad))
        self.assertIn("/fx.js", (web.HERE / "page.html").read_text()); self.assertTrue((web.HERE / "fx" / "flash.mp3").stat().st_size)

    def test_aim_focus_changes_goal(self):
        Api.matches, Api.mmr = season(30); v.sync(); c = v.db(); now = int(time.time())
        v.goal(c, now); v.set_focus(c, "aim"); g = v.goal(c, now)
        self.assertIn(g["name"], [v.METRICS[k][0] for k in v.AIM]); self.assertGreaterEqual(g["target"], g["base"] * 1.0999)
        self.assertIn("Прицел: в голову", v.review(c, now)[1])

    def test_old_base_is_recalculated(self):
        Api.matches, Api.mmr = season(4); v.sync(); c = v.db()
        c.execute("ALTER TABLE matches DROP COLUMN aim"); c.execute("UPDATE matches SET me='{}'"); v.kv(c, "parser", 1); c.commit()
        v.sync(); m = v.rows(v.db())[0]; self.assertTrue(m["aim"]); self.assertIsNotNone(m["me"]["tap"])

    def test_first_sync_pages_then_stops(self):
        Api.matches, Api.mmr = season(25)
        v.sync(); c = v.db()
        self.assertEqual(c.execute("SELECT count(*) n FROM matches").fetchone()["n"], 25)
        Api.seen = []; v.sync(); self.assertEqual(len(Api.seen), 1)

    def test_review_sent_once_after_pause(self):
        Api.matches, Api.mmr = season(30)
        v.sync(); v.sync(); self.assertEqual(self.run_.call_count, 1)
        self.assertIn("Valorant:", self.run_.call_args[0][0][1])

    def test_no_review_while_playing_or_for_old_games(self):
        for end in (time.time() - 60, time.time() - 13 * 3600):
            Api.matches, Api.mmr = season(12, end=end); v.sync()
        self.run_.assert_not_called()

    def test_failed_push_is_retried(self):
        Api.matches, Api.mmr = season(12); self.run_.side_effect = OSError
        with self.assertRaises(OSError): v.sync()
        self.run_.side_effect = None; v.sync(); self.assertEqual(self.run_.call_count, 2)

    def test_429_retried_and_bad_key_explained(self):
        Api.matches, Api.mmr = season(3); Api.fail = 2; v.sync()
        v.CONF.write_text(json.dumps(dict(key="X", puuid=ME, region="eu")))
        with self.assertRaisesRegex(v.ApiError, "ключ"): v.sync()

    def test_unfinished_and_broken_matches_skipped(self):
        ok, _ = season(3); ok[0]["metadata"]["is_completed"] = False; del ok[1]["kills"]
        Api.matches = ok; v.sync()
        self.assertEqual(v.db().execute("SELECT count(*) n FROM matches").fetchone()["n"], 1)

    def test_goal_finds_first_deaths_and_stays_for_week(self):
        Api.matches, Api.mmr = season(45); v.sync(); c = v.db(); now = int(time.time())
        g = v.goal(c, now); self.assertEqual(g["name"], v.METRICS["fd"][0]); self.assertLess(g["target"], g["base"])
        self.assertEqual(v.goal(c, now)["target"], g["target"])

    def test_no_goal_on_few_matches(self):
        Api.matches, Api.mmr = season(5); v.sync(); self.assertIsNone(v.goal(v.db(), int(time.time())))

    def test_ping_window(self):
        t = 1_790_000_000 // 60 * 60
        Path(v.PINGLOG).write_text("".join(f"{v.local(t + i * 60):%Y-%m-%d %H:%M:%S} 8.8.8.8 loss={20 if i < 3 else 0}% avg={'NA' if i == 0 else 80}ms\n" for i in range(10)) + "мусор\n")
        n = v.net(dict(started=t, ended=t + 540), v.ping_index())
        self.assertEqual((n["ping"], n["bad"], n["lag"]), (80, 3, True))

    def test_setup_saves_private_config(self):
        with mock.patch("builtins.input", return_value="Ник#T"), mock.patch.object(v.getpass, "getpass", return_value="K"): v.setup()
        self.assertEqual(stat.S_IMODE(v.CONF.stat().st_mode), 0o600)

    def test_page_escapes_and_works_empty(self):
        c = v.db(); self.assertIn("пока нет", web.page(c, "competitive")); self.assertIsNone(web.display(c)["rank"])
        Api.matches, Api.mmr = season(12)
        for m in Api.matches: m["metadata"]["map"]["name"] = "<script>x"
        v.sync(); h = web.page(v.db(), "all"); self.assertNotIn("<script>x", h)


if __name__ == "__main__":
    unittest.main()
