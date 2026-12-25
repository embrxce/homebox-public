"""Тесты пульта без сети: вместо Telegram, поиска и yt-dlp подставлены свои."""
import datetime as dt, json, os, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import pult

ME = 7


class Fake(BaseHTTPRequestHandler):
    calls, files, items, quake = [], {}, [], {}

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/api/room":
            return self.answer(json.dumps({"text": f"в комнате {json.loads(body)['pm']}"}).encode())
        method = self.path.rsplit("/", 1)[1]
        self.calls.append((method, body if method == "sendDocument" else json.loads(body)))
        self.answer(b'{"ok":true,"result":{}}')

    def do_GET(self):
        if self.path == "/api/air":
            return self.answer('{"text": "🔴 Не открывай"}'.encode())
        if self.path == "/api/shook":
            return self.answer(json.dumps(self.quake).encode())
        if self.path.startswith("/api/search"):
            return self.answer(json.dumps({"items": self.items}).encode())
        name, data = self.files[self.path.rsplit("=", 1)[1]]
        self.answer(data, name)

    def answer(self, data, name=None):
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        if name:
            self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + pult.urllib.parse.quote(name))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{self.srv.server_port}"
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        Fake.calls, Fake.files, Fake.items = [], {}, []
        self.patch = [mock.patch.object(pult, "TG_API", url), mock.patch.object(pult, "AIR", url), mock.patch.dict(os.environ, {"FIND_URL": url}),
                      mock.patch.object(pult, "PC_STATUS", self.dir / "status.json"), mock.patch.object(pult, "PING_LOG", self.dir / "ping"),
                      mock.patch.object(pult, "SPEED_LOG", self.dir / "speed"), mock.patch.object(pult, "YOUTUBE", self.dir / "yt"),
                      mock.patch.object(pult, "EVENTS", self.dir / "events"), mock.patch.object(pult, "MIN_FREE", 0)]
        for p in self.patch:
            p.start()
        self.bot = pult.Pult(pult.Telegram("1:SECRET"), ME)

    def tearDown(self):
        self.bot.quick.shutdown()
        self.bot.heavy.shutdown()
        for p in self.patch:
            p.stop()
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def send(self, text, who=ME, chat="private", ago=0):
        f = self.bot.update({"message": {"from": {"id": who}, "chat": {"type": chat}, "date": time.time() - ago, "text": text}})
        return f and f.result(20)

    def press(self, data, who=ME):
        f = self.bot.update({"callback_query": {"id": "1", "from": {"id": who}, "data": data}})
        return f and f.result(20)

    def said(self):
        return [b["text"] for m, b in Fake.calls if m == "sendMessage"]

    def pc(self, **kw):
        pult.PC_STATUS.write_text("\ufeff" + json.dumps(dict(uptimeMin=1500, cpu=5, ramFreeMB=2048, cFreeGB=10, dFreeGB=100, gpu="50.00, 3, 20", disks=[]) | kw))


class Owner(Base):
    def test_strangers_groups_and_old_messages_are_ignored(self):
        self.send("/start", who=8)
        self.press("f:1", who=8)
        self.send("/start", chat="group")
        self.send("⏰ Разбудить ПК", ago=3600)
        self.assertEqual(Fake.calls, [])

    def test_help_shows_keyboard(self):
        self.send("/start")
        self.assertEqual(Fake.calls[0][1]["reply_markup"]["keyboard"], pult.KEYS)
        self.assertEqual(Fake.calls[0][1]["chat_id"], ME)

    def test_token_never_leaves_in_errors(self):
        with mock.patch.object(pult, "TG_API", "http://127.0.0.1:1"), self.assertRaises(RuntimeError) as e:
            pult.Telegram("1:SECRET").say(ME, "x")
        self.assertNotIn("SECRET", str(e.exception))


class Files(Base):
    def test_search_then_file(self):
        Fake.items = [dict(id=5, title="резюме.pdf", shown=r"D:\Documents\резюме.pdf")]
        self.send("резюме")
        self.assertIn("1. резюме.pdf", self.said()[0])
        Fake.files["5"] = ("резюме.pdf", b"%PDF" * 1000)
        self.press("f:5")
        method, body = Fake.calls[-1]
        self.assertEqual(method, "sendDocument")
        self.assertIn(b"%PDF" * 1000, body)
        self.assertIn("резюме.pdf".encode(), body)

    def test_big_file_gives_link(self):
        Fake.files["6"] = ("кино.mp4", b"x" * 100)
        with mock.patch.object(pult, "MAX_SEND", 10), mock.patch.object(pult, "SMALL", 5):
            self.press("f:6")
        self.assertIn("/file?id=6", self.said()[0])

    def test_search_down(self):
        with mock.patch.dict(os.environ, {"FIND_URL": "http://127.0.0.1:1"}):
            self.send("что-нибудь")
        self.assertIn("не отвечает", self.said()[0])


class Links(Base):
    def ytdlp(self, script):
        p = self.dir / "yt-dlp"
        p.write_text("#!/bin/bash\nprintf '%s\\n' \"$@\" > " + str(self.dir / "args") + "\n" + script)
        p.chmod(0o755)
        os.environ["YTDLP"] = str(p)
        self.addCleanup(os.environ.pop, "YTDLP", None)

    def ask(self, kind):
        self.send("смотри https://youtu.be/abc?t=1 круто")
        rows = Fake.calls[-1][1]["reply_markup"]["inline_keyboard"]
        return next(b["callback_data"] for b in rows[0] if b["callback_data"].startswith(kind))

    def test_sound_is_downloaded_once_and_sent(self):
        self.ytdlp(f"echo song > '{self.dir}/song.m4a'; echo '{self.dir}/song.m4a'")
        data = self.ask("a")
        self.press(data)
        self.assertEqual(Fake.calls[-1][0], "sendDocument")
        args = (self.dir / "args").read_text().splitlines()
        self.assertEqual(args[-2:], ["--", "https://youtu.be/abc?t=1"])
        self.assertEqual(args[args.index("--limit-rate") + 1], "1000000")
        self.press(data)
        self.assertIn("уже в работе", self.said()[-1])

    def test_video_stays_on_the_share(self):
        self.ytdlp(f"echo film > '{self.dir}/film.mp4'; echo '{self.dir}/film.mp4'")
        self.press(self.ask("v"))
        self.assertIn("film.mp4", self.said()[-1])
        self.assertNotIn("sendDocument", [m for m, _ in Fake.calls])

    def test_error_is_explained(self):
        self.ytdlp("echo 'ERROR: [youtube] abc: Video unavailable'; exit 1")
        self.press(self.ask("v"))
        self.assertEqual(self.said()[-1], "Не получилось: abc: Video unavailable")

    def test_download_pauses_during_the_game(self):
        self.ytdlp(f"for i in 1 2 3 4 5 6; do sleep .1; echo $i >> '{self.dir}/ticks'; done; echo x > '{self.dir}/f.mp4'; echo '{self.dir}/f.mp4'")
        self.pc(valorant=True)
        got = []
        t = threading.Thread(target=lambda: got.append(pult.fetch("https://e.x/1", False, wait=.15)))
        t.start()
        time.sleep(1.5)
        self.assertEqual(got, [])
        self.pc(valorant=False)
        t.join(10)
        self.assertEqual(got, [self.dir / "f.mp4"])


class Wake(Base):
    def wakepc(self, script):
        p = self.dir / "wakepc"
        p.write_text(f"#!/bin/bash\necho x >> '{self.dir}/woken'\n{script}")
        p.chmod(0o755)
        return mock.patch.multiple(pult, WAKEPC=str(p), PC="127.0.0.1", PC_PORT=self.port)

    port = 1        # на нём никто не слушает

    def test_running_pc_gets_no_signal(self):
        self.port = self.srv.server_port
        with self.wakepc(""):
            self.assertIn("уже включён", pult.wake())
        self.assertFalse((self.dir / "woken").exists())

    def test_wakes_and_does_not_wait_for_wakepc(self):
        with self.wakepc("sleep 60"), mock.patch.object(pult, "alive", side_effect=[False, False, True]):
            start = time.monotonic()
            self.assertIn("включился", pult.wake(pause=.3))
        self.assertLess(time.monotonic() - start, 5)
        self.assertTrue((self.dir / "woken").exists())

    def test_silence_and_failure(self):
        with self.wakepc("sleep 60"):
            self.assertIn("не ответил", pult.wake(2, .1))
        with self.wakepc("exit 1"):
            self.assertIn("с ошибкой", pult.wake(5, .3))


class Reports(Base):
    def test_pc(self):
        self.assertIn("отчётов нет", pult.pc_lines()[0])
        self.pc(disks=[dict(name="WDC", health="Warning")])
        t = "\n".join(pult.pc_lines())
        self.assertIn("1 д 1 ч", t)
        self.assertIn("50°C", t)
        self.assertIn("WDC: Warning", t)
        os.utime(pult.PC_STATUS, (1, 1))
        self.assertIsNone(pult.pc())
        self.assertFalse(pult.playing())

    def test_status_works_on_any_linux(self):
        pult.EVENTS.write_text("2026-12-24 03:40:00 Бэкап ПК: готово\n2026-12-24 05:31:00 homebox: бэкап сервера готов (1M)\n")
        t = pult.status()
        self.assertIn("homebox: работает", t)
        self.assertIn("24.12 03:40 Бэкап ПК: готово", t)

    def test_blame(self):
        def b(r, g, c):
            return pult.blame({pult.ROUTER: (r, 1), "8.8.8.8": (g, 1), "1.1.1.1": (c, 1)})
        self.assertEqual([b(0, 0, 0), b(0, 20, 0), b(0, 20, 40), b(0, 100, 100), b(20, 100, 100)], ["ok", "ok", "isp", "down", "home"])
        self.assertIsNone(pult.blame({pult.ROUTER: (0, 1)}))

    def test_internet(self):
        now, out = dt.datetime(2026, 12, 24, 12, 0), []
        for i in range(200):
            t = now - dt.timedelta(minutes=200 - i)
            lost = 100 if t.hour == 10 and t.minute < 6 else 0
            for h in (pult.ROUTER, *pult.WORLD):
                bad = lost if h != pult.ROUTER else 0
                out.append(f"{t:%Y-%m-%d %H:%M}:0{'12'[h == pult.ROUTER]} {h} loss={bad}% avg={'NA' if bad else '12.5'}ms")
        out.insert(0, "2026-12-01 10:00:00 8.8.8.8 loss=100% avg=NAms")
        pult.PING_LOG.write_text("\n".join(out) + "\nобрывок\n")
        pult.SPEED_LOG.write_text("2026-12-24 04:00:00 Ping: 5 ms Download: 40.00 Mbit/s Upload: 20.00 Mbit/s \n2026-12-24 05:00:00 \n")
        t = pult.internet(now)
        self.assertIn("не было совсем: 6 мин", t)
        self.assertIn("чисто: 97.0%", t)
        self.assertIn("10:00 (10.0%)", t)
        self.assertIn("40 вниз, 20 вверх", t)


class AirAndQuakes(Base):
    def said(self, text):
        Fake.calls = []
        self.bot.text(text).result(5)
        return [b["text"] for m, b in Fake.calls if m == "sendMessage"]

    def test_window(self):
        for q in ("🪟 Окно?", "окно", "Смог?"):
            self.assertEqual(self.said(q), ["🔴 Не открывай"], q)
        self.assertEqual(self.said("окно 35"), ["в комнате 35"])

    def test_longer_phrase_is_still_a_file_search(self):
        self.assertIn("Ничего не нашёл", self.said("окно в другой мир")[0])

    def test_quake_is_checked_twice_at_most(self):
        with mock.patch.object(pult.threading, "Timer") as timer:
            Fake.quake = {"found": False, "text": "Пусто."}
            self.assertIn("через 7 минут", self.said("Тряхнуло?")[0])
            timer.assert_called_once()
            Fake.calls = []
            timer.call_args[0][1]().result(5)
            self.assertEqual(Fake.calls[0][1]["text"], "Пусто.")
            Fake.quake = {"found": True, "text": "Да."}
            self.assertEqual(self.said("🫨 Тряхнуло?"), ["Да."])
            timer.assert_called_once()


if __name__ == "__main__":
    unittest.main()
