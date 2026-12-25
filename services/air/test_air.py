"""Тесты без сети: вместо чужих серверов и VictoriaMetrics свой."""
import http.client, io, json, random, threading, time, unittest
from contextlib import redirect_stderr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import air
import eye

NOW = 1_798_110_000 - 1_798_110_000 % 3600 + 600        # 10 минут какого-то часа


def sensor(i, value, lat=air.LAT + 0.01, indoor=0, kind="P2"):
    return {"sensor": {"id": i}, "location": {"latitude": str(lat), "longitude": str(air.LON), "indoor": indoor}, "sensordatavalues": [{"value_type": kind, "value": str(value)}]}


def quake(mag, lat, lon, depth, t):
    return {"geometry": {"coordinates": [lon, lat, depth]}, "properties": {"mag": mag, "time": t}}


class Fake(BaseHTTPRequestHandler):
    pages, saved = {}, []

    def do_GET(self):
        body = next((v for k, v in self.pages.items() if self.path.startswith(k)), None)
        self.send_response(500 if body is None else 200)
        self.end_headers()
        self.wfile.write(body if isinstance(body, bytes) else json.dumps(body).encode())

    def do_POST(self):
        self.saved.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
        self.send_response(204)
        self.end_headers()

    def log_message(self, *a):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        Fake.pages, Fake.saved = {}, []
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{self.srv.server_port}"
        self.patch = [mock.patch.object(air, k, url + v) for k, v in {"VM": "", "METEO": "/meteo", "SENSORS": "/sc", "EMSC": "/emsc", "USGS": "/usgs"}.items()]
        for p in self.patch:
            p.start()
        self.err = redirect_stderr(io.StringIO())
        self.err.__enter__()

    def tearDown(self):
        self.err.__exit__(None, None, None)
        for p in self.patch:
            p.stop()
        self.srv.shutdown()
        self.srv.server_close()

    def meteo(self, values, start=NOW - 600):
        Fake.pages["/meteo"] = {"hourly": {"time": [start + 3600 * i for i in range(len(values))], "pm2_5": values}}


class Advice(unittest.TestCase):
    def ahead(self, *v):
        return [(NOW - 600 + 3600 * (i + 1), x) for i, x in enumerate(v)]

    def test_levels(self):
        self.assertEqual(air.advice(10, [])[0], "Открывай окно")
        self.assertEqual(air.advice(30, [])[0], "Можно ненадолго")
        self.assertEqual(air.advice(80, self.ahead(80, 75, 70))[0], "Не открывай")

    def test_waits_for_two_clean_hours(self):
        a = self.ahead(80, 30, 80, 30, 30)
        self.assertEqual(air.advice(80, a)[0], "Не открывай до " + air.clock(a[3][0]))

    def test_least_bad_hour(self):
        a = self.ahead(100, 45, 90)
        self.assertIn(f"около {air.clock(a[1][0])}, примерно 45", air.advice(100, a)[1])

    def test_room_dirtier_than_street(self):
        title, why = air.advice(60, [], room=100)
        self.assertEqual(title, "Открывай окно")
        self.assertIn("потом закрой", why)
        self.assertEqual(air.advice(60, [], room=20)[0], "Не открывай")


class Street(Base):
    def test_sensors_win_and_pull_forecast(self):
        self.meteo([20, 20, 40])
        Fake.pages["/sc"] = [sensor(1, 60), sensor(1, 62), sensor(2, 40), sensor(3, 999.9), sensor(4, 5, indoor=1), sensor(5, 7, kind="P1")]
        a = air.Air()
        a.refresh(NOW)
        s = a.state(NOW)
        self.assertEqual((s["street"]["pm"], s["street"]["count"]), (50.5, 2))
        self.assertEqual([v for _, v in s["ahead"]], [50.5, 101.0])
        self.assertTrue(Fake.saved[0].startswith('air_pm25{place="street"} 50.5 '))

    def test_no_sensors_says_it_is_a_forecast(self):
        self.meteo([80, None, 90])
        Fake.pages["/sc"] = []
        a = air.Air()
        a.refresh(NOW)
        self.assertEqual(a.state(NOW)["street"]["pm"], 80)
        self.assertIn("прогноз по городу, а не замер", a.text(NOW))

    def test_everything_down(self):
        a = air.Air()
        a.refresh(NOW)
        self.assertFalse(a.state(NOW)["ok"])
        self.assertIn("не отвечают", a.text(NOW))

    def test_old_sensor_value_is_dropped(self):
        self.meteo([20, 20, 20])
        Fake.pages["/sc"] = [sensor(1, 60)]
        a = air.Air()
        a.refresh(NOW)
        self.assertEqual(a.state(NOW + 3700)["street"]["kind"], "model")

    def test_sensor_that_skips_a_turn_is_kept_for_an_hour(self):
        self.meteo([20, 20, 20])
        Fake.pages["/sc"] = [sensor(1, 60)]
        a = air.Air()
        a.refresh(NOW)
        Fake.pages["/sc"] = [sensor(1, -2, kind="temperature")]
        a.refresh(NOW + 600)
        self.assertEqual(a.state(NOW + 600)["street"]["pm"], 60)
        a.refresh(NOW + 3700)
        self.assertEqual(a.state(NOW + 3700)["street"]["kind"], "model")

    def test_room_expires(self):
        self.meteo([20] * 6)
        Fake.pages["/sc"] = []
        a = air.Air()
        a.refresh(NOW)
        a.set_room(12, NOW)
        self.assertIn("В комнате: 12, чисто", a.text(NOW + 60))
        self.assertIsNone(a.state(NOW + 4 * 3600)["room"])


class Shook(Base):
    def test_strong_far_quake_is_felt(self):          # 500 с лишним км южнее: такие чувствуют
        Fake.pages |= {"/emsc": {"features": [quake(7.0, air.LAT - 4.8, air.LON + 0.5, -200, "2026-12-24T15:00:00.0Z")]}, "/usgs": {"features": []}}
        r = air.shook(NOW)
        self.assertTrue(r["found"])
        at = air.clock(air.dt.datetime(2026, 12, 24, 15, tzinfo=air.dt.timezone.utc).timestamp())
        self.assertIn(f"на юге, в {at}", r["text"])

    def test_weak_one_is_not(self):
        Fake.pages |= {"/emsc": b"", "/usgs": {"features": [quake(3.1, air.LAT - 1.8, air.LON + 1.7, 10, (NOW - 60) * 1000)]}}
        r = air.shook(NOW)
        self.assertFalse(r["found"])
        self.assertIn("Скорее показалось", r["text"])

    def test_nothing_and_silence_differ(self):
        Fake.pages |= {"/emsc": b"", "/usgs": {"features": []}}
        self.assertIs(air.shook(NOW)["found"], False)
        Fake.pages.clear()
        self.assertIsNone(air.shook(NOW)["found"])

    def test_one_base_down(self):
        Fake.pages["/usgs"] = {"features": []}
        self.assertIs(air.shook(NOW)["found"], False)


class Web(Base):
    def setUp(self):
        super().setUp()
        self.meteo([20] * 30, int(time.time()) // 3600 * 3600)
        Fake.pages["/sc"] = []
        Fake.pages["/api/v1/export"] = b'{"metric":{"place":"room"},"values":[7],"timestamps":[1000]}\n'
        air.Page.air = air.Air()
        air.Page.air.refresh()
        self.web = ThreadingHTTPServer(("127.0.0.1", 0), air.Page)
        threading.Thread(target=self.web.serve_forever, daemon=True).start()

    def tearDown(self):
        self.web.shutdown()
        self.web.server_close()
        super().tearDown()

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.web.server_port, timeout=5)
        c.request(method, path, body, headers)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def test_pages(self):
        self.assertEqual(self.ask("GET", "/")[0], 200)
        d = json.loads(self.ask("GET", "/api/air")[1])
        self.assertEqual(d["history"]["room"], [[1, 7]])
        self.assertEqual(self.ask("GET", "/fonts/../air.py")[0], 404)
        self.assertEqual(self.ask("GET", "/api/air", Host="evil.example")[0], 403)

    def test_room(self):
        js = {"Content-Type": "application/json"}
        self.assertEqual(self.ask("POST", "/api/room", '{"pm": 12}', **js)[0], 200)
        self.assertEqual(air.Page.air.room["pm"], 12)
        for bad in ('{"pm": -1}', '{"pm": "9"}', '{"pm": true}', '{"pm": NaN}', "[]", "x"):
            self.assertEqual(self.ask("POST", "/api/room", bad, **js)[0], 400, bad)
        self.assertEqual(self.ask("POST", "/api/room", '{"pm": 50}', **{"Content-Type": "text/plain"})[0], 403)
        self.assertEqual(air.Page.air.room["pm"], 12)


def screen(pm, temp, hum, light=230, x0=240, y0=60, w=116, h=140, lean=4):
    """Нарисованный кадр: рамка с наклоном и цифры из прямоугольных отрезков, как на экране AF 30."""
    px = bytearray(b % 12 for b in random.Random(1).randbytes(eye.W * eye.H))

    def bar(u0, v0, u1, v1, value=light):
        for y in range(round(y0 + v0 * h), max(round(y0 + v1 * h), round(y0 + v0 * h) + 1)):
            slip = lean * (1 - (y - y0) / h)
            for x in range(round(x0 + slip + u0 * (w - slip)), max(round(x0 + slip + u1 * (w - slip)), round(x0 + slip + u0 * (w - slip)) + 1)):
                px[y * eye.W + x] = value

    def digits(text, starts, top, wide, high, thick):
        for d, u in zip(text, starts):
            for s in eye.SEGMENTS[int(d)]:
                if s in "agd":
                    v = top + (high - thick) * "agd".index(s) / 2
                    bar(u + thick, v, u + wide - thick, v + thick)
                else:
                    left, v = u + (wide - thick) * (s in "bc"), top + high / 2 * (s in "ec")
                    bar(left, v + thick * 0.6, left + thick, v + high / 2 - thick * 0.3)
    for edge in ((0, 0, 1, 0.03), (0, 0.97, 1, 1), (0, 0, 0.035, 1), (0.965, 0, 1, 1)):
        bar(*edge)
    digits(f"{pm:03d}", (0.275, 0.452, 0.627), 0.157, 0.14, 0.196, 0.027)
    digits(f"{temp:02d}", (0.206, 0.293), 0.475, 0.072, 0.1, 0.013)
    digits(f"{hum:02d}", (0.589, 0.676), 0.475, 0.072, 0.1, 0.013)
    for u in (0.27, 0.38, 0.49, 0.6):
        bar(u, 0.64, u + 0.08, 0.66)
    return bytes(px)


class Eye(unittest.TestCase):
    def test_reads_every_digit(self):
        for pm, temp, hum in ((58, 19, 35), (123, 20, 46), (407, 28, 71), (999, 31, 90), (6, 24, 58)):
            self.assertEqual(eye.read_screen(screen(pm, temp, hum)), {"pm": pm, "temp": temp, "hum": hum})

    def test_dim_screen_and_moved_laptop(self):
        got = eye.read_screen(screen(246, 17, 38, light=80, x0=60, y0=250, w=150, h=182, lean=8))
        self.assertEqual((got["pm"], got["temp"]), (246, 17))
        self.assertIn(got["hum"], (38, None))       # 8 и 9 здесь почти неотличимы: промолчать можно, ошибиться нельзя

    def test_no_screen_no_numbers(self):
        noise = random.Random(2)
        self.assertIsNone(eye.read_screen(bytes(eye.W * eye.H)))
        self.assertIsNone(eye.read_screen(bytes([255]) * (eye.W * eye.H)))
        self.assertIsNone(eye.read_screen(noise.randbytes(eye.W * eye.H)))

    def test_hand_over_the_digits(self):
        px = bytearray(screen(58, 19, 35))
        for y in range(75, 115):            # закрыта средняя цифра пыли
            px[y * eye.W + 294:y * eye.W + 312] = bytes(18)
        self.assertIsNone(eye.read_screen(bytes(px)))

    def test_two_frames_must_agree(self):
        def shots(*pm):
            return mock.patch.object(eye, "frames", side_effect=lambda exposure: [screen(p, 19, 35) for p in pm])
        with shots(58, 57):
            self.assertEqual(eye.look(), {"pm": 57, "temp": 19, "hum": 35})
        with shots(58, 158):
            self.assertIsNone(eye.look())

    def test_missing_number_is_taken_from_next_exposure(self):
        seen = {20: {"pm": 80, "temp": None, "hum": 39}, 100: {"pm": 81, "temp": 18, "hum": 40}}
        with mock.patch.object(eye, "frames", side_effect=lambda e: [e, e]) as shots, mock.patch.object(eye, "read_screen", side_effect=seen.get):
            self.assertEqual(eye.look(), {"pm": 80, "temp": 18, "hum": 39})
        self.assertEqual(shots.call_count, 2)


class Glance(Base):
    def test_number_from_camera_reaches_answer(self):
        self.meteo([20] * 30, int(time.time()) // 3600 * 3600)
        Fake.pages["/sc"] = []
        a = air.Air()
        a.refresh()
        with mock.patch.object(eye, "look", return_value={"pm": 58, "temp": 19, "hum": 35}):
            a.glance()
        self.assertTrue(a.state()["room"]["seen"])
        self.assertIn("В комнате: 58, очень грязно", a.text())
        self.assertIn("19 °C, 35 % влажности", a.text())
        self.assertTrue(any(x.startswith('air_humidity{place="room"} 35 ') for x in Fake.saved))
        for silent in (mock.patch.object(eye, "look", return_value=None), mock.patch.object(eye, "look", side_effect=OSError)):
            with silent:
                a.glance()
            self.assertEqual(a.state()["room"]["pm"], 58)


if __name__ == "__main__":
    unittest.main()
