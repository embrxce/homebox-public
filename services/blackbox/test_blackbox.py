"""Проверки приёма и разбора: python3 -m unittest. Часть со службой Windows идёт в CI, см. windows_check.py."""
import gzip, hashlib, hmac, json, os, socket, tempfile, threading, time, unittest
from pathlib import Path

os.environ["BLACKBOX_SETTLE"] = "0.2"
os.environ["BLACKBOX_NOTIFY"] = "true"
import blackbox as b

T = 1766570000000


def log(t, src, id, lvl=2, **data):
    return {"k": "log", "t": t, "s": 1, "src": src, "id": id, "lvl": lvl, "data": data, "text": ""}


def k41(t, **data):
    return log(t, "Microsoft-Windows-Kernel-Power", 41, 1, **{"BugcheckCode": "0", "PowerButtonTimestamp": "0", "LongPowerButtonPressDetected": "false", **data})


class Verdicts(unittest.TestCase):
    def kind(self, gap=50, before=(), after=None, **kw):
        boot = T + gap * 1000
        return b.diagnose(T, boot, list(before), [k41(boot + 9000)] if after is None else after, **kw)

    def test_reset(self):
        v = self.kind(lan=0)
        self.assertEqual((v["kind"], v["sure"]), ("reset", "вероятно"))

    def test_bsod(self):
        v = self.kind(after=[k41(T + 60000, BugcheckCode="270", BugcheckParameter1="0x33")])
        self.assertEqual((v["kind"], v["code"]), ("bsod", "0x10E"))
        self.assertIn("видеопамятью", v["why"])

    def test_bsod_only_in_dump_record(self):
        r = log(T + 60000, "Microsoft-Windows-WER-SystemErrorReporting", 1001, param1="0x0000001e (0xffffffffc0000005, 0x0)")
        self.assertEqual(self.kind(after=[r])["code"], "0x1E")

    def test_yesterdays_button_is_ignored(self):
        # Настоящий случай 24.12: Windows показала нажатие, сделанное накануне.
        stamp = lambda ms: str(ms * 10000 + 116444736000000000)
        self.assertEqual(self.kind(after=[k41(T + 60000, PowerButtonTimestamp=stamp(T - 72000000))])["kind"], "reset")
        self.assertEqual(self.kind(after=[k41(T + 60000, PowerButtonTimestamp=stamp(T + 20000))])["kind"], "button")

    def test_mains(self):
        self.assertEqual(self.kind(gap=600, mains=[(T - 9e7, True), (T + 1000, False)])["kind"], "mains")
        self.assertEqual(self.kind(mains=[(T - 9e6, False), (T - 8e6, True)])["kind"], "reset")

    def test_hang_and_long_off(self):
        self.assertEqual(self.kind(gap=400, lan=20)["kind"], "hang")
        self.assertEqual(self.kind(gap=400, lan=0)["sure"], "не доказано")

    def test_shutdown_in_progress(self):
        self.assertEqual(self.kind(before=[log(T - 40000, "User32", 1074, 4)])["kind"], "leaving")

    def test_signs(self):
        before = [{"k": "drv+", "t": T - 60000, "s": 1, "path": "\\SystemRoot\\x\\bad.sys", "built": 0}, {"k": "ps+", "t": T - 400, "s": 2, "pid": 9, "name": "game.exe"},
                  {"k": "ps-", "t": T - 9000, "s": 3, "pid": 8, "name": "app.exe", "exit": -1073741819}, log(T - 5000, "nvlddmkm", 153),
                  {"k": "sys", "t": T - 1000, "s": 5, "commit": 35000, "limit": 36000, "cpu": 40}]
        text = " | ".join(s["text"] for s in self.kind(before=before)["signs"])
        for part in ("bad.sys", "game.exe", "app.exe", "видеодрайвер", "Память почти кончилась"):
            self.assertIn(part, text)


class Flow(unittest.TestCase):
    """Настоящий сокет: ПК пишет, пропадает на полуслове, возвращается с новым ядром и досылает долг."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.box = b.Box({"token": "t"}, Path(self.dir.name) / "d")

    def tearDown(self):
        time.sleep(1.6)      # второй разбор той же аварии ещё пишет файл
        self.box.store.close()
        self.dir.cleanup()

    def connect(self, run, boot, token="t"):
        a, c = socket.socketpair()

        def serve():
            with c:
                try:
                    self.box.talk(c)
                except OSError:
                    pass
        threading.Thread(target=serve, daemon=True).start()
        f = a.makefile("r")
        nonce = json.loads(f.readline())["nonce"]
        a.sendall(json.dumps({"auth": hmac.new(token.encode(), nonce.encode(), hashlib.sha256).hexdigest(), "run": run, "boot": boot, "now": b.now()}).encode() + b"\n")
        a.settimeout(2)
        return a, f.readline()

    def test_wrong_token(self):
        a, line = self.connect("20261224100000000", 0, "нет")
        a.close()
        self.assertEqual(line, "")
        self.assertFalse(self.box.last)

    def test_crash(self):
        t0 = b.now()
        run = time.strftime("%Y%m%d%H%M%S", time.gmtime(t0 / 1000 - 60)) + "000"
        a, _ = self.connect(run, t0 - 9e6)
        put = lambda s, **r: a.sendall(json.dumps({"s": s, "t": b.now(), **r}, separators=(",", ":")).encode() + b"\n")
        put(1, k="ps", pid=10, name="explorer.exe")
        put(2, k="ps+", pid=11, name="game.exe")
        put(3, k="ps+", pid=12, name="gone.exe")
        put(4, k="ps-", pid=12, name="gone.exe", exit=0)
        put(5, k="hb")
        a.sendall(b'{"s":6,"t":1')            # питание пропало посреди строки
        time.sleep(0.2)
        a.close()
        time.sleep(0.2)
        self.assertEqual(self.box.have[run], 5)
        boot = b.now() + 1000
        run2 = time.strftime("%Y%m%d%H%M%S", time.gmtime(boot / 1000)) + "999"
        a, have = self.connect(run2, boot)
        self.assertEqual(json.loads(have)[run], 5)
        lines = [{"k": "debt", "run": run}, {"s": 4, "t": t0, "k": "ps-", "pid": 10, "name": "повтор", "exit": 0}, {"s": 7, "t": b.now(), "k": "drv+", "path": "late.sys"},
                 {"k": "live"}, {"s": 1, **{k: v for k, v in k41(boot + 500).items() if k != "s"}}]
        a.sendall("".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n" for x in lines).encode())
        for _ in range(50):
            time.sleep(0.1)
            if self.box.incidents():
                break
        a.close()
        [inc] = self.box.incidents()
        x = json.loads(gzip.decompress((self.box.store.root / "incidents" / f"{inc['id']}.json.gz").read_bytes()))
        self.assertEqual(sorted(p["name"] for p in x["procs"]), ["explorer.exe", "game.exe"])
        self.assertIn("late.sys", json.dumps(x["events"]))
        self.assertEqual(x["after"][0]["id"], 41)

    def test_homebox_killed_before_saving_numbers(self):
        # Запись уже на диске, а номер ещё не сохранён; последняя строка оборвана. ПК присылает хвост снова.
        run, t = "20261224100000000", b.now()
        put = lambda box, n: box.store.add(json.dumps({"s": n, "t": t + n, "k": "ps-", "exit": n}, separators=(",", ":")), {"t": t + n, "k": "ps-"}, run)
        for n in (1, 2):
            put(self.box, n)
        self.box.store.flush()
        with open(self.box.store.path(b.clock(t, "%Y-%m-%d"), False), "a") as f:
            f.write('{"s":3,"t":1')
        again = b.Box({"token": "t"}, self.box.store.root)
        for n in (1, 2, 3):
            put(again, n)
        self.assertEqual([r["s"] for r in again.store.read(t, t + 10)], [1, 2, 3])
        again.store.close()

    def test_service_restart_is_not_a_crash(self):
        a, _ = self.connect("20261224100000000", b.now() - 9e6)
        a.close()
        a, _ = self.connect("20261224110000000", b.now() - 9e6)
        time.sleep(0.6)
        a.close()
        self.assertEqual(self.box.incidents(), [])


if __name__ == "__main__":
    unittest.main()
