"""python3 -m unittest: придуманный матч и ролики, которые ffmpeg рисует на месте."""
import contextlib, gzip, io, json, os, sqlite3, subprocess, tempfile, unittest
from pathlib import Path
from unittest import mock
import clips

T0 = 1_798_000_000      # начало игры
CREATED = T0 - clips.LAG  # создание матча, его и отдаёт API


def who(p, team):
    return dict(puuid=p, team=team)


def kill(r, sec, a="me", b="e1", gun="Vandal"):
    return dict(round=r, time_in_match_in_ms=sec * 1000, killer=who(a, "Red" if a == "me" else "Blue"), victim=who(b, "Blue" if b[0] == "e" else "Red"), weapon=dict(name=gun, type="Weapon"))


class Clips(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        d = Path(self.t.name)
        (d / "arc").mkdir()
        (d / "conf.json").write_text('{"puuid":"me"}')
        raw = dict(rounds=[dict(id=0, stats=[]), dict(id=1, stats=[dict(player=who("me", "Red"), damage_events=[dict(player=who("e1", "Blue"), headshots=1)])])],
                   kills=[kill(0, 40), kill(1, 200), kill(1, 210, b="e2"), kill(1, 220, b="e3", gun="Sheriff"), kill(1, 215, a="e9", b="mate")])
        c = sqlite3.connect(d / "v.db")
        c.execute("CREATE TABLE raw(match_id TEXT, body BLOB)")
        c.execute("CREATE TABLE matches(match_id, started, ended, queue, map, agent, result, won, lost, kills, deaths, assists, perf)")
        c.execute("INSERT INTO raw VALUES('m', ?)", (gzip.compress(json.dumps(raw).encode()),))
        c.execute("INSERT INTO matches VALUES('m',?,?,'competitive','Haven','Phoenix','win',13,9,20,10,3,?)",
                  (CREATED, CREATED + 2000, json.dumps(dict(rounds=[dict(x=0, win=False), dict(x=2, win=True)]))))
        c.commit()
        self.arc, self.out = d / "arc", d / "data/clips.json"
        p = mock.patch.multiple(clips, ARCHIVE=self.arc, OUT=self.out, DB=str(d / "v.db"), CONF=d / "conf.json", FREE_GB=0)
        p.start()
        self.addCleanup(self.t.cleanup)
        self.addCleanup(p.stop)

    def video(self, name, length, end):
        p = self.arc / name
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=black:s=64x64:r=5:d={length}", "-g", "5", str(p)], check=True)
        os.utime(p, (end, end))
        return p

    def run_it(self, *a):
        with mock.patch("sys.argv", ["clips", *a]), contextlib.redirect_stdout(io.StringIO()) as o:
            clips.main()
        return {Path(x["path"]).name: x for x in json.loads(self.out.read_text())} if not a else o.getvalue()

    def test_short_clip_knows_only_its_round(self):
        self.video("a.mp4", 30, T0 + 225)
        x = self.run_it()["a.mp4"]
        self.assertEqual(x["title"], "Haven, Phoenix, 3 убийства")
        for s in ("Раунд 2: трипл", "Vandal, Sheriff", "в голову 1", "клатч 1 на 2 выигран", "победа 13:9"):
            self.assertIn(s, x["text"])
        self.assertNotIn("Раунд 1:", x["text"])
        self.assertEqual(x["marks"][0]["t"], 5)

    def test_long_recording_is_cut_once_and_stays_the_same(self):
        p = self.video("long.mp4", 330, T0 + 330)
        before = p.read_bytes(), p.stat().st_mtime
        r = self.run_it()
        cut = next(k for k in r if k != "long.mp4")
        self.assertRegex(cut, r"Haven Phoenix 3 убийства р2\.mp4")
        self.assertAlmostEqual(r[cut]["length"], 85, delta=2)
        self.assertIn("Раунд 2: трипл", r[cut]["text"])
        self.assertEqual((p.read_bytes(), p.stat().st_mtime), before)
        (self.arc / clips.BEST / cut).unlink()
        self.assertEqual(list(self.run_it()), ["long.mp4"])      # удалённый руками момент не возвращается

    def test_screenshot_and_unknown_time(self):
        for n, at in (("s.png", T0 + 100), ("menu.png", T0 - 9999)):
            (self.arc / n).write_bytes(b"x")
            os.utime(self.arc / n, (at, at))
        r = self.run_it()
        self.assertEqual((r["s.png"]["title"], r["menu.png"]["title"]), ("Haven, Phoenix", "Valorant, матч не найден"))

    def test_broken_video_is_skipped_and_dry_writes_nothing(self):
        (self.arc / "bad.mp4").write_bytes(b"x")
        self.video("a.mp4", 30, T0 + 225)
        self.assertIn("a.mp4", self.run_it("--dry"))
        self.assertFalse(self.out.exists())
        self.assertEqual(list(self.run_it()), ["a.mp4"])


if __name__ == "__main__":
    unittest.main()
