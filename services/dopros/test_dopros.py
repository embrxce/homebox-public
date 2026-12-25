"""Тесты без сети: вместо AdGuard подставлен свой. С AGH=/путь/AdGuardHome проверяется и настоящий, на 127.0.0.x."""
import datetime as dt, http.client, json, os, socket, struct, subprocess, tempfile, threading, time, unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import dopros
from who import KNOWN, KINDS, base, who

TV, OTHER, MAC_TV, MAC_OTHER = "192.168.1.50", "192.168.1.60", "aa:00:00:00:00:01", "aa:00:00:00:00:02"


class Fake:
    """AdGuard в памяти: журнал и пользовательские правила."""
    def __init__(self):
        self.items, self.user, self.works, self.down = [], ["||my-own.example^", "", "! моя заметка"], True, False

    def add(self, ip, host, ago=0, reason="NotFilteredNotFound", rule=""):
        self.items.append((time.time() - ago, {"client": ip, "question": {"name": host}, "reason": reason, "rules": [{"text": rule}] if rule else []}))

    def log(self, since, search=None):
        if self.down:
            raise dopros.Refused("AdGuard не отвечает")
        return [(t, r) for t, r in sorted(self.items, key=lambda x: -x[0]) if t >= since]

    def rules(self):
        return list(self.user)

    def call(self, path, body=None, **q):
        if self.down:
            raise dopros.Refused("AdGuard не отвечает")
        if path == "filtering/set_rules":
            self.user = list(body["rules"])
        if path == "filtering/check_host":
            hit = self.works and any(r.startswith("||" + q["name"] + "^$client='" + q["client"]) for r in self.user)
            return {"reason": "FilteredBlackList" if hit else "NotFilteredNotFound"}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.net = {TV: (MAC_TV, True), OTHER: (MAC_OTHER, True)}
        self.fake = Fake()
        for p in (mock.patch.object(dopros, "poke"), mock.patch.object(dopros, "NOTIFY", "/bin/true"), mock.patch.object(dopros.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)
        self.a = dopros.Dopros(Path(self.tmp.name), self.fake, lambda: dict(self.net))
        self.a.look(0)
        self.a.q("INSERT INTO device VALUES(1,'Телевизор LG','tv',?,?,?)", MAC_TV, TV, dopros.now() - 10 * 86400)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.a.sql.close)

    def past(self, host, ago, blocked=0):
        self.a.store(1, time.time() - ago, {"question": {"name": host}, "reason": "FilteredBlackList" if blocked else ""})


class Journal(Base):
    def test_only_marked_things_are_kept(self):
        self.fake.add(TV, "lgtvsdp.com", 5)
        self.fake.add(OTHER, "private.example.com", 5)
        self.a.poll()
        self.assertEqual([h for h, in self.a.q("SELECT host FROM call")], ["lgtvsdp.com"])
        self.assertNotIn("private", json.dumps([self.a.state(), self.a.ask(1, "today")]))

    def test_two_address_families_are_one_call_and_rereading_adds_nothing(self):
        t = time.time() // 5 * 5
        for _ in range(3):
            self.a.store(1, t, {"question": {"name": "ads.example.com"}})
            self.a.store(1, t + 1, {"question": {"name": "ADS.example.com."}})
        self.assertEqual(self.a.q("SELECT count(*) FROM call")[0][0], 1)

    def test_local_and_odd_names_are_skipped(self):
        for h in ("1.0.168.192.in-addr.arpa", "tv.local", "router", "a b.com", "x'.com", ""):
            self.a.store(1, time.time(), {"question": {"name": h}})
        self.assertEqual(self.a.q("SELECT count(*) FROM call")[0][0], 0)

    def test_someone_else_on_the_address_stops_recording_and_blocking(self):
        self.past("ads.example.com", 5)
        self.a.muzzle(1, "ads.example.com", 0)
        self.net = {TV: (MAC_OTHER, True)}
        self.a.look(0)
        self.fake.add(TV, "private.example.com")
        self.a.poll()
        self.assertEqual(self.a.q("SELECT count(*) FROM call WHERE host LIKE 'private%'")[0][0], 0)
        self.assertEqual(self.fake.user, ["||my-own.example^", "", "! моя заметка"])
        self.net = {TV: (MAC_OTHER, True), "192.168.1.77": (MAC_TV, True)}
        self.a.look(0)
        self.assertIn("||ads.example.com^$client='192.168.1.77',important", self.fake.user)

    def test_switched_off_thing_keeps_its_address(self):
        self.net = {}
        self.a.look(0)
        self.assertEqual(self.a.device(1)["ip"], TV)

    def test_marking(self):
        with self.assertRaises(dopros.Refused):
            self.a.add("192.168.1.99", "Нет такой", "tv")
        with self.assertRaises(dopros.Refused):
            self.a.add(TV, "Опять она", "tv")
        self.assertEqual(self.a.state()["others"], [OTHER])
        self.assertNotIn(MAC_OTHER, json.dumps(self.a.state()))

    def test_adguard_time(self):
        self.assertAlmostEqual(dopros.stamp("2026-12-24T20:00:00.123456789+05:00"), dt.datetime(2026, 12, 24, 15, tzinfo=dt.timezone.utc).timestamp() + .123456789, 3)
        dopros.stamp("2026-12-24T20:00:00Z")


class Talk(Base):
    def test_silent_thing(self):
        self.assertIn("Молчу", self.a.ask(1, "today")["say"])

    def test_every_question_has_an_answer(self):
        for i in range(30):
            self.past("smartshare.lgtvsdp.com", 3600 * i + 60)
            self.past("info.lgsmartad.com", 3600 * i + 90, blocked=i % 2)
        self.past("strange-host.example.org", 100)
        for k in self.a.QUESTIONS:
            self.assertGreater(len(self.a.ask(1, k)["say"]), 10, k)
        self.assertIn("LG", self.a.ask(1, "tattle")["say"])
        self.assertIn("раз в 60 минут", self.a.ask(1, "often")["say"])
        self.assertIn("strange-host", self.a.ask(1, "hide")["say"])
        self.assertIn("strange-host.example.org", [r["host"] for r in self.a.ask(1, "new")["rows"]])
        self.assertTrue(self.a.ask(1, "", "lgsmartad")["say"].startswith("Да"))
        self.assertIn("Впервые", self.a.ask(1, "", "netflix")["say"])

    def test_many_subdomains_become_one_line(self):
        for i in range(8):
            self.past(f"r{i}---sn-abc.googlevideo.com", 60)
        rows = self.a.rows(1, dopros.now() - 600, dopros.now() + 5)
        self.assertEqual([(r["host"], r["n"]) for r in rows], [("googlevideo.com", 8)])

    def test_blocklist_marks_unknown_as_tracking_but_not_known_work(self):
        self.past("pixel.example.net", 60, blocked=1)
        self.past("discord.com", 60, blocked=1)
        self.assertEqual({r["host"]: r["bad"] for r in self.a.rows(1, dopros.now() - 600, dopros.now() + 5)}, {"pixel.example.net": True, "discord.com": False})


class Lies(Base):
    def on(self, minutes):
        for m in range(minutes):
            self.a.q("INSERT OR IGNORE INTO seen VALUES(1,?)", dopros.now() // 60 - m)

    def code(self):
        return self.a.verdict(1, dopros.now() - 1800, dopros.now() + 5)["code"]

    def test_verdicts(self):
        self.assertEqual(self.code(), "off")
        self.on(25)
        self.assertEqual(self.code(), "mute")
        self.past("youtube.com", 60)
        self.assertEqual(self.code(), "clean")
        self.past("lgtvsdp.com", 60)
        self.assertEqual(self.code(), "odd")
        self.past("lgsmartad.com", 60)
        self.assertEqual(self.code(), "lie")

    def test_trial_ends_and_keeps_its_result(self):
        self.a.begin_trial(1, "", 15)
        with self.assertRaises(dopros.Refused):
            self.a.begin_trial(1, "", 15)
        self.a.q("UPDATE trial SET start=start-900, end=end-900")
        self.past("lgsmartad.com", 60)
        self.a.tick()
        self.a.q("DELETE FROM call")
        t = self.a.trials(1)[0]
        self.assertEqual((t["live"], t["code"]), (False, "lie"))


class Raids(Base):
    def test_background_is_separate(self):
        for h in range(8):
            self.past("push.example.com", 3600 * h + 700)
        self.past("just-before.example.com", 30)
        self.fake.add(TV, "push.example.com", -1)
        self.a.begin_raid(1, "Калькулятор")
        self.a.q("UPDATE raid SET start=start-2, end=start")
        self.a.q("UPDATE raid SET start=?, end=?", dopros.now() - 3, dopros.now())
        self.fake.items = []
        self.fake.add(TV, "app-measurement.com", 1)    # ровно на границе пяти секунд «сейчас» ещё не входит в обыск
        self.fake.add(TV, "push.example.com", 1)
        self.a.tick()
        r = self.a.raids(1)[0]
        self.assertEqual(([x["host"] for x in r["rows"]], r["bad"]), (["app-measurement.com"], 1))
        self.assertIn("push.example.com", [x["host"] for x in r["noise"]])


class Muzzles(Base):
    KEEP = ["||my-own.example^", "", "! моя заметка"]

    def test_put_on_take_off_and_leave_other_rules_alone(self):
        self.past("a.ads.example.com", 5)
        self.a.muzzle(1, "ads.example.com", 1)
        self.assertEqual(self.fake.user, [*self.KEEP, dopros.MARK, f"||ads.example.com^$client='{TV}',important"])
        self.fake.user.insert(1, "||added-by-hand.example^")
        self.a.q("UPDATE muzzle SET until=1")
        self.a.tick()
        self.assertEqual(self.fake.user, [self.KEEP[0], "||added-by-hand.example^", *self.KEEP[1:]])

    def test_refuses_what_the_thing_never_called(self):
        for h in ("never.example.com", "com", "x^$client=1.com", "", "%"):
            with self.assertRaises(dopros.Refused):
                self.a.muzzle(1, h, 0)
        self.assertEqual(self.fake.user, self.KEEP)

    def test_rolls_back_when_it_does_not_work(self):
        self.past("ads.example.com", 5)
        self.fake.works = False
        with self.assertRaises(dopros.Refused):
            self.a.muzzle(1, "ads.example.com", 0)
        self.assertEqual((self.fake.user, self.a.muzzles(1)), (self.KEEP, []))

    def test_lost_connection_is_repaired_later(self):
        self.past("ads.example.com", 5)
        self.a.muzzle(1, "ads.example.com", 0)
        real, self.fake.call = self.fake.call, mock.Mock(side_effect=dopros.Refused("нет связи"))
        with self.assertRaises(dopros.Refused):
            self.a.unmuzzle(1)
        self.fake.call = real
        self.a.tick()
        self.assertEqual(self.fake.user, self.KEEP)

    def test_attempts_are_counted_and_forgetting_cleans_up(self):
        self.past("ads.example.com", 5)
        self.a.muzzle(1, "ads.example.com", 0)
        self.fake.add(TV, "ads.example.com", 0, "FilteredBlackList", f"||ads.example.com^$client='{TV}',important")
        self.a.poll()
        self.assertEqual(self.a.muzzles(1)[0]["tries"], 1)
        self.a.forget(1)
        self.assertEqual((self.fake.user, self.a.q("SELECT count(*) FROM call")[0][0]), (self.KEEP, 0))


class Web(Base):
    def test_guards(self):
        page = type("P", (dopros.Page,), {"app": self.a})
        srv = ThreadingHTTPServer(("127.0.0.1", 0), page)
        threading.Thread(target=srv.serve_forever, daemon=True).start()

        def ask(method, path, body=None, **head):
            c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=5)
            c.request(method, path, body, {k.replace("_", "-"): v for k, v in head.items()})
            r = c.getresponse()
            r.read()
            c.close()
            return r.status
        self.assertEqual(ask("GET", "/"), 200)
        self.assertEqual(ask("GET", "/api/state"), 200)
        self.assertEqual(ask("GET", "/api/state", Host="evil.example"), 403)
        self.assertEqual(ask("GET", "/fonts/../dopros.py"), 404)
        self.assertEqual(ask("GET", "/api/ask?dev=x"), 400)
        self.assertEqual(ask("GET", "/api/ask?dev=9&q=today"), 409)
        self.assertEqual(ask("POST", "/api/forget", '{"dev":1}'), 403)
        self.assertEqual(ask("POST", "/api/muzzle", "[1]", X_Dopros="1"), 400)
        self.assertEqual(ask("POST", "/api/nothing", "{}", X_Dopros="1"), 404)
        self.assertEqual(ask("POST", "/api/forget", '{"dev":1}', X_Dopros="1"), 200)
        srv.shutdown()
        srv.server_close()


class Table(unittest.TestCase):
    def test_who(self):
        self.assertEqual(who("mc.yandex.ru"), ("Яндекс", "spy"))
        self.assertEqual(who("music.yandex.ru")[1], "work")
        self.assertEqual(who("notlgsmartad.com"), ("", "?"))
        self.assertEqual((base("a.b.co.uk"), base("a.b.example.com"), base("t.me")), ("b.co.uk", "example.com", "t.me"))
        self.assertTrue(all(k in KINDS and dopros.HOST.fullmatch(h) for h, (_, k) in KNOWN.items()))


def dns(src, host, port, kind=1):
    q = struct.pack(">HHHHHH", 7, 0x100, 1, 0, 0, 0) + b"".join(bytes([len(p)]) + p.encode() for p in host.split(".")) + struct.pack(">BHH", 0, kind, 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(5)
        s.bind((src, 0))
        s.sendto(q, ("127.0.0.1", port))
        data = s.recv(512)
    return data[-4:] if struct.unpack(">H", data[6:8])[0] else b""


@unittest.skipUnless(os.environ.get("AGH"), "нет настоящего AdGuard Home")
class Real(unittest.TestCase):
    def test_real_adguard(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        up = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        up.bind(("127.0.0.1", 0))

        def upstream():                             # отвечает 9.9.9.9 на любой вопрос
            while True:
                try:
                    data, who_ = up.recvfrom(512)
                except OSError:
                    return
                end = data.index(b"\0", 12) + 5
                up.sendto(data[:2] + b"\x81\x80\0\1\0\1\0\0\0\0" + data[12:end] + b"\xc0\x0c\0\1\0\1\0\0\0\x3c\0\4\x09\x09\x09\x09", who_)
        threading.Thread(target=upstream, daemon=True).start()
        ports = []
        for _ in range(2):
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                ports.append(s.getsockname()[1])
        web, port = ports
        agh = subprocess.Popen([os.environ["AGH"], "--no-check-update", "-w", tmp.name, "-c", str(root / "a.yaml"), "--web-addr", f"127.0.0.1:{web}"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            guard, conf = dopros.AdGuard(), {"url": f"http://127.0.0.1:{web}", "user": "admin", "password": "test-only-pass"}

            def post(path, body):
                c = http.client.HTTPConnection("127.0.0.1", web, timeout=30)
                c.request("POST", "/control/" + path, json.dumps(body), {"Content-Type": "application/json"})
                r = c.getresponse()
                out = r.status, r.read()
                c.close()
                return out
            for _ in range(50):
                try:
                    done = post("install/configure", {"web": {"ip": "127.0.0.1", "port": web}, "dns": {"ip": "127.0.0.1", "port": port}, "username": "admin", "password": conf["password"]})
                    break
                except OSError:
                    time.sleep(.3)
            self.assertEqual(done[0], 200, done)
            time.sleep(2)
            guard.call("dns_config", {"upstream_dns": [f"127.0.0.1:{up.getsockname()[1]}"], "ratelimit": 0}, conf=conf)
            guard.call("filtering/set_rules", {"rules": ["||always-blocked.example^", "! заметка"]}, conf=conf)
            (root / "c.json").write_text(json.dumps(conf))
            with mock.patch.object(dopros, "CONF", root / "c.json"), mock.patch.object(dopros, "poke"):
                a = dopros.Dopros(root / "d", guard, lambda: {"127.0.0.2": (MAC_TV, True), "127.0.0.3": (MAC_OTHER, True)})
                a.look(0)
                for i in range(1200):               # больше двух страниц журнала
                    dns("127.0.0.3", f"h{i}.mom.example", port)
                dns("127.0.0.2", "before.example.com", port)
                dev = a.add("127.0.0.2", "Телевизор", "tv")["id"]
                time.sleep(1.5)
                self.assertEqual([h for h, in a.q("SELECT host FROM call")], ["before.example.com"], "прошлые сутки подтянулись")
                dns("127.0.0.2", "info.lgsmartad.com", port)
                dns("127.0.0.2", "info.lgsmartad.com", port, 28)
                dns("127.0.0.2", "always-blocked.example", port)
                for i in range(1200):
                    dns("127.0.0.3", f"k{i}.mom.example", port)
                a.poll()
                got = {r["host"]: (r["listed"], r["bad"]) for r in a.rows(dev, 0, dopros.now() + 5)}
                self.assertEqual(got, {"before.example.com": (0, False), "info.lgsmartad.com": (0, True), "always-blocked.example": (1, True)})
                self.assertEqual(dns("127.0.0.2", "info.lgsmartad.com", port), b"\x09\x09\x09\x09")
                a.muzzle(dev, "info.lgsmartad.com", 0)
                self.assertEqual(dns("127.0.0.2", "info.lgsmartad.com", port), b"\0\0\0\0", "вещь адрес не нашла")
                self.assertEqual(dns("127.0.0.3", "info.lgsmartad.com", port), b"\x09\x09\x09\x09", "остальные находят")
                a.poll()
                self.assertEqual(a.muzzles(dev)[0]["tries"], 1)
                a.unmuzzle(a.muzzles(dev)[0]["id"])
                time.sleep(1)
                self.assertEqual(dns("127.0.0.2", "info.lgsmartad.com", port), b"\x09\x09\x09\x09", "голос вернулся")
                self.assertEqual(guard.rules(), ["||always-blocked.example^", "! заметка"])
                a.sql.close()
                (root / "c.json").write_text(json.dumps({**conf, "password": "wrong"}))
                with self.assertRaisesRegex(dopros.Refused, "пароль"):
                    dopros.AdGuard().call("status")
        finally:
            agh.terminate()
            agh.wait(10)
            up.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
