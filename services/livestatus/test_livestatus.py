"""Тесты без сервера: свой журнал пинга, свой DNS, вместо GitHub репозиторий в папке."""
import datetime as dt, json, os, socket, subprocess, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

import livestatus as ls

NOW = dt.datetime(2026, 12, 24, 18, 2).timestamp()


def minute(ago, router=0, google=0, cf=0, ms="40.5"):
    t = dt.datetime.fromtimestamp(NOW) - dt.timedelta(minutes=ago)
    return [f"{t:%F %T} {h} loss={x}% avg={'NA' if x == 100 else ms}ms" for h, x in (("192.168.1.1", router), ("8.8.8.8", google), ("1.1.1.1", cf))]


class Network(unittest.TestCase):
    def net(self, *rows):
        return ls.network([x for r in rows for x in r], NOW)

    def test_clean(self):
        n = self.net(minute(10), minute(11))
        self.assertEqual((sum(n["home"]), sum(n["isp"]), n["minutes"], len(n["ping_ms"])), (0, 0, 2, 288))
        self.assertEqual([p for p in n["ping_ms"] if p is not None], [40])

    def test_blame(self):
        n = self.net(minute(10, 20, 20, 20), minute(20, 0, 100, 100), minute(30, 0, 40, 20), minute(40, 0, 20, 0))
        self.assertEqual((sum(n["home"]), sum(n["isp"])), (1, 2))      # один больной адрес снаружи не считается

    def test_old_and_broken_lines(self):
        self.assertIsNone(self.net(minute(60 * 30), ["мусор", "2026-12-24 18:00:00 8.8.8.8 loss="]))

    def test_place(self):
        n = self.net(minute(3))                                        # 17:59 лежит в последней точке, 17:55-18:00
        self.assertEqual(n["ping_ms"][-1], 40)
        self.assertEqual(n["start"], ls.iso(dt.datetime(2026, 12, 23, 18, 0).timestamp()))


class Dns(unittest.TestCase):
    def ask(self, reply):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))

        def serve():
            for _ in range(2):
                q, who = s.recvfrom(512)
                s.sendto(reply(q), who)
        threading.Thread(target=serve, daemon=True).start()
        self.addCleanup(s.close)
        return ls.dns("127.0.0.1", s.getsockname()[1])

    def test_answers(self):
        self.assertEqual(self.ask(lambda q: q[:2] + b"\x81\x80\0\1\0\1\0\0\0\0" + q[12:]), "ok")
        self.assertEqual(self.ask(lambda q: q[:2] + b"\x81\x82\0\1\0\0\0\0\0\0" + q[12:]), "down")


class Publish(unittest.TestCase):
    def test_filter(self):
        for bad in ("192.168.1.1", "x.ts.net", "aa:bb:cc:dd:ee:ff", "a@b.c", "/srv/x"):
            with self.assertRaises(SystemExit):
                ls.pack({"x": bad})

    def test_collect_is_clean(self):
        ok = subprocess.CompletedProcess([], 0, "Result=success\nExecMainExitTimestamp=@1798162200\n", "")
        with mock.patch.object(ls, "services", return_value={"dns": "ok"}), mock.patch.object(ls, "run", return_value=ok):
            state = {}
            d = json.loads(ls.pack(ls.collect(state)))
        self.assertTrue(d["backup"]["restore_test"]["ok"])
        self.assertEqual(state["restore"], d["backup"]["restore_test"])
        forgot = subprocess.CompletedProcess([], 0, "Result=success\nExecMainExitTimestamp=\n", "")
        with mock.patch.object(ls, "run", return_value=forgot):        # после перезагрузки
            self.assertEqual(ls.restore_test(state), d["backup"]["restore_test"])

    def test_push_keeps_one_commit(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", "--bare", "-b", "main", d], check=True)
            with mock.patch.object(ls, "REMOTE", d):
                self.assertEqual(ls.publish('{"a":1}'), "")
                self.assertEqual(ls.publish('{"a":2}'), "")
            git = lambda *a: subprocess.run(["git", "-C", d, *a], capture_output=True, text=True).stdout.strip()
            self.assertEqual((git("rev-list", "--count", "main"), git("show", "main:status.json")), ("1", '{"a":2}'))

    def test_failure_warns_once(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(ls, "STATE", Path(d, "s.json")), mock.patch.object(ls, "collect", return_value={}), \
                mock.patch.object(ls, "publish", return_value="нет сети"), mock.patch("sys.stderr"), mock.patch("sys.argv", ["x"]):
            codes = [ls.main() for _ in range(ls.WARN_AFTER + 3)]
        self.assertEqual((sum(codes), codes[ls.WARN_AFTER - 1]), (1, 1))


if __name__ == "__main__":
    unittest.main()
