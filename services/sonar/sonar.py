#!/usr/bin/env python3
"""Сонар: динамик homebox тихо играет тон выше 17 кГц, микрофон слушает отражения, страница :8104 рисует движение.

  sonar.py probe   проверить динамик и микрофон, начиная с самого тихого; настройки звука потом возвращаются
  sonar.py report  разобрать последний замер со страницы
  sonar.py web     страница. Тон и микрофон работают, только пока сонар включён и страница открыта

Записи не сохраняются: отсчёты живут в памяти 32 мс и превращаются в уровни движения. Исключение это кнопка «Замер»: она кладёт
в /var/lib/sonar только полосу 16-22 кГц, где нет речи, а от слышимых частот оставляет одни уровни в дБ.
Настройки: ~/.config/sonar.json, ключи как в DEFAULT.
"""
import base64, contextlib, json, os, queue, re, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

import dsp

HERE = Path(__file__).parent
CONF = Path(os.environ.get("SONAR_CONF", Path.home() / ".config/sonar.json"))
STATE = Path(os.environ.get("STATE_DIRECTORY", "/var/lib/sonar"))
PORT = int(os.environ.get("SONAR_WEB", 8104))
DEFAULT = {"card": 0, "speaker": 80, "level": 0.2, "capture": 60, "boost": 1, "mic": 0, "low": dsp.LOW, "high": dsp.HIGH}
IDLE = 15                                     # секунд без открытой страницы, потом тон выключается
CELL = 4                                      # точек расстояния в одной клетке картинки


# ---------------------------------------------------------------- звуковая карта
def amixer(card, *args):
    return subprocess.run(["amixer", "-c", str(card), *args], capture_output=True, text=True, timeout=5)


@contextlib.contextmanager
def mixer(c):
    """Включить динамик и микрофон на нужном уровне, а потом вернуть всё, как было."""
    with tempfile.TemporaryDirectory() as d:
        saved = f"{d}/state"
        subprocess.run(["alsactl", "-f", saved, "store", str(c["card"])], check=True, timeout=10)
        try:
            volumes(c)
            yield
        finally:
            subprocess.run(["alsactl", "-f", saved, "restore", str(c["card"])], timeout=10)


def volumes(c):
    for name, value in [("Master", f"{c['speaker']}%"), ("Speaker", "100%"), ("Capture", f"{c['capture']}%"),
                        ("Internal Mic Boost", str(c["boost"]))]:
        amixer(c["card"], "sset", name, value, *([] if "Boost" in name else ["cap" if name == "Capture" else "unmute"]))


FORMAT = ["-q", "-t", "raw", "-f", "S16_LE", "-c", "2", "-r", str(dsp.RATE), f"--period-size={dsp.N}", f"--buffer-size={dsp.N * 8}"]


def recorder(c):
    return subprocess.Popen(["arecord", "-D", f"hw:{c['card']},0", *FORMAT], stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def player(c):
    return subprocess.Popen(["aplay", "-D", f"hw:{c['card']},0", *FORMAT], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)


def stereo(x):
    return np.repeat(x.astype("<i2"), 2).tobytes()


def end(p):
    p.terminate()
    try:
        p.wait(2)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()


# ---------------------------------------------------------------- проверка
def tone(freq, level, seconds):
    n = int(seconds * dsp.RATE)
    ramp = np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / (0.1 * dsp.RATE))
    return np.sin(2 * np.pi * freq * np.arange(n) / dsp.RATE) * ramp * level * 32767


def measure(c, freq, level):
    """Насколько тон в микрофоне громче тишины перед ним, дБ, по каждому каналу."""
    with mixer(c):
        rec = recorder(c)
        out = None
        try:
            size = dsp.RATE * 4
            rec.stdout.read(size // 2)                          # первые полсекунды микрофон просыпается
            quiet = rec.stdout.read(size)
            out = player(c)
            out.stdin.write(stereo(tone(freq, level, 1.6)))
            out.stdin.close()
            rec.stdout.read(size // 2)
            loud = rec.stdout.read(size)
            out.wait(5)
        finally:
            end(rec)
            if out:
                end(out)
    if len(loud) < size:
        raise RuntimeError("микрофон не отдаёт звук: " + rec.stderr.read().decode()[:300])
    res = []
    for ch in (0, 1):
        q, t = (np.abs(np.fft.rfft(dsp.frames(b, 2, ch) * np.hanning(dsp.RATE))) ** 2 for b in (quiet, loud))
        noise = np.median(q[freq - 200:freq + 200]) + 1e-12
        res.append(round(float(10 * np.log10(t[freq - 2:freq + 3].max() / noise)), 1))
    return res


def probe(c):
    out = {"гудок 1 кГц": [], "высокие": {}}
    for speaker, level in [(20, 0.01), (40, 0.02), (55, 0.04), (70, 0.08), (80, 0.1), (85, 0.2)]:   # 100% это 0 дБ, 50% это -33 дБ
        got = measure({**c, "speaker": speaker}, 1000, level)
        out["гудок 1 кГц"].append({"громкость": speaker, "уровень": level, "дБ над шумом": got})
        print(json.dumps(out["гудок 1 кГц"][-1], ensure_ascii=False), flush=True)
        if max(got) > 30:                                       # слышно, громче не нужно
            break
    else:
        if max(got) < 15:
            print("ДИНАМИК НЕ СЛЫШЕН")
            return
    for freq in range(16000, 22001, 1000):
        print(freq, "Гц, дБ над шумом:", measure(c, freq, c["level"]), flush=True)


# ---------------------------------------------------------------- замер с человеком
STILL, WALK = "Сиди спокойно", "Ходи по комнате: к homebox и обратно"
OLD, LOUD = {"speaker": 80, "level": 0.2}, {"speaker": 100, "level": 0.5}
STAGES = [("тишина", None, {}, 3, STILL), ("свип 32 мс, как был", "old", OLD, 3, STILL), ("свип 256 мс", "slow", LOUD, 3, STILL),
          ("тон, тихо", "tone", OLD, 3, STILL), ("тон, громко", "tone", LOUD, 3, STILL),
          ("тон, микрофон ниже", "tone", {**LOUD, "capture": 30, "boost": 0}, 3, STILL),
          ("тон, микрофон выше", "tone", {**LOUD, "capture": 90}, 3, STILL),
          ("тон, ходьба", "tone", LOUD, 20, WALK), ("свип 256 мс, ходьба", "slow", LOUD, 20, WALK)]


def wave(kind, seconds, level):
    n = int(seconds * dsp.RATE)
    if kind == "old":
        x = np.tile(dsp.chirp(1.0) / 32767, n // dsp.N + 1)[:n]
    elif kind == "tone":
        x = np.sin(2 * np.pi * 20000 * np.arange(n) / dsp.RATE)
    else:                                                       # вверх и вниз без скачка частоты
        t = np.arange(dsp.RATE * 256 // 1000) / dsp.RATE
        phase = 2 * np.pi * np.cumsum(17500 + 3000 * (1 - np.abs(2 * t / 0.256 - 1))) / dsp.RATE
        turns = phase[-1] / 2 / np.pi
        x = np.resize(np.sin(phase * round(turns) / turns), n)
    ramp = np.minimum(1, np.minimum(np.arange(n), np.arange(n)[::-1]) / (0.3 * dsp.RATE))
    return x * ramp * level * 32767


def stage(c, kind, seconds):
    """Проиграть и записать. Возвращает полосу 16-22 кГц (6 кГц, комплексная, 2 канала), уровни остального и сбои карты."""
    rec, out, err = recorder(c), None, []
    try:
        rec.stdout.read(dsp.RATE)                               # четверть секунды
        if kind:
            out = subprocess.Popen(["aplay", "-D", f"hw:{c['card']},0", *FORMAT], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
            data = stereo(wave(kind, seconds + 1.6, c["level"]))

            def feed():
                with contextlib.suppress(OSError, ValueError):
                    out.stdin.write(data)
                    out.stdin.close()
            threading.Thread(target=feed, daemon=True).start()
        rec.stdout.read(int(0.8 * dsp.RATE) * 4)
        raw = rec.stdout.read(int(seconds * dsp.RATE) * 4)
        if out:
            with contextlib.suppress(subprocess.TimeoutExpired):
                out.wait(3)
    finally:
        for p in filter(None, (out, rec)):
            end(p)
            err.append(p.stderr.read().decode(errors="replace").strip()[-300:])
    if len(raw) < int(seconds * dsp.RATE) * 4:
        raise RuntimeError("микрофон замолчал: " + " ".join(err))
    band, low = [], []
    for ch in (0, 1):
        x = dsp.frames(raw, 2, ch)
        spec, hz = np.fft.rfft(x), dsp.RATE / len(x)
        cut = spec[round(16000 / hz):round(22000 / hz)]
        band.append(np.fft.ifft(cut).astype(np.complex64) * len(cut) / len(x) * 2)
        power = np.abs(spec) ** 2 / len(x) ** 2 * 2
        low.append([round(float(10 * np.log10(power[round(a / hz):round(b / hz)].sum() + 1e-15)), 1)
                    for a, b in [(100, 300), (300, 1000), (1000, 3000), (3000, 8000), (8000, 15000)]])
    peak = float(np.abs(np.frombuffer(raw, "<i2")).max() / 32768)
    return np.array(band), {"слышимое, дБ": low, "пик": round(peak, 3), "сбои": [e for e in err if e]}


def report():
    """Разбор последнего замера: уровни и спектр вокруг тона во время ходьбы и покоя."""
    path = max(STATE.glob("test-*.npz"))
    data = np.load(path)
    info = json.loads(str(data["info"]))
    print(path.name)
    for i, (name, kind, *_) in enumerate(STAGES):
        z = data[f"s{i}"]
        print(f"\n{name}: {json.dumps(info[i], ensure_ascii=False)}")
        for ch in (0, 1):
            print("  канал", ch, "в полосе, дБ:", round(float(10 * np.log10(np.mean(np.abs(z[ch]) ** 2) + 1e-15)), 1), end="")
            if kind == "tone":
                n = 1024                                        # 0,17 с, шаг 5,9 Гц; несущая на +4000 Гц от края полосы
                frames = z[ch][:len(z[ch]) // n * n].reshape(-1, n) * np.hanning(n)
                p = np.abs(np.fft.fft(frames)) ** 2 / (n / 2) ** 2
                c0 = int(np.argmax(p.mean(0)))
                db = lambda v: 10 * np.log10(v + 1e-20)
                car = db(p[:, c0 - 1:c0 + 2].max(1))
                far = db(np.median(p[:, [(c0 + k) % n for k in range(100, 160)]], 1))
                print(f"; тон {np.median(car):.1f}, шум {np.median(far):.1f}; сдвиг, Гц -> дБ над шумом (медиана / 90%):", end="")
                for a, b in [(3, 6), (6, 12), (12, 24), (24, 48)]:
                    for s in (-1, 1):
                        side = db(p[:, [(c0 + s * k) % n for k in range(a, b)]].mean(1)) - np.median(far)
                        print(f" {s * a * 5.86:+.0f}..{s * b * 5.86:+.0f}: {np.median(side):.1f}/{np.quantile(side, .9):.1f}", end="")
            print()


# ---------------------------------------------------------------- работа
class Engine:
    def __init__(self, conf):
        self.conf, self.lock, self.clients = conf, threading.Lock(), set()
        self.on, self.thread, self.state, self.left = False, None, {"state": "off"}, time.time()

    def join(self):
        q = queue.Queue(50)
        with self.lock:
            self.clients.add(q)
            q.put(self.state)
        return q

    def leave(self, q):
        with self.lock:
            self.clients.discard(q)
            self.left = time.time()

    def send(self, msg, keep=False):
        with self.lock:
            if keep:
                self.state = msg
            for q in self.clients:
                with contextlib.suppress(queue.Full):
                    q.put_nowait(msg)

    def switch(self, on, test=False):
        with self.lock:
            if on and self.thread and self.thread.is_alive():
                return
            old, self.on = self.thread, on
        if old and not on:
            old.join(8)
        with self.lock:
            if on and not (self.thread and self.thread.is_alive()):
                self.left = time.time()
                self.thread = threading.Thread(target=self.run, args=(test,), daemon=True)
                self.thread.start()

    def wanted(self):
        with self.lock:
            return self.on and (self.clients or time.time() - self.left < IDLE)

    def test(self):
        keep, info = {}, []
        for i, (name, kind, change, seconds, text) in enumerate(STAGES):
            if not self.wanted():
                return
            left = round(sum(x[3] + 2 for x in STAGES[i:]))
            self.send({"state": "test", "do": text, "left": left}, True)
            c = {**self.conf, "speaker": 0, **change}
            volumes(c)
            if text == WALK:
                time.sleep(2)
            keep[f"s{i}"], note = stage(c, kind, seconds)
            info.append(note)
        for old in STATE.glob("test-*.npz"):
            old.unlink()
        np.savez(STATE / f"test-{int(time.time())}.npz", info=json.dumps(info, ensure_ascii=False), **keep)
        self.send({"state": "tested"}, True)

    def run(self, test=False):
        self.send({"state": "tuning"}, True)
        why = None
        try:
            with mixer(self.conf):
                why = self.test() if test else self.listen()
        except (OSError, RuntimeError, subprocess.SubprocessError) as e:
            why = f"Звуковая карта не ответила: {e}"
        self.on = False
        if why or self.state["state"] != "tested":
            self.send({"state": "error", "text": why} if why else {"state": "off"}, True)

    def feed(self, out, stop):
        c, period = self.conf, dsp.chirp(self.conf["level"], self.conf["low"], self.conf["high"]).astype(float)
        with contextlib.suppress(OSError, ValueError):
            for i in range(16):                                 # полсекунды плавно вверх
                out.stdin.write(stereo(period * np.linspace(i / 16, (i + 1) / 16, dsp.N)))
            block = stereo(period)
            while not stop.is_set():
                out.stdin.write(block)
            out.stdin.write(stereo(period * np.linspace(1, 0, dsp.N)))
            out.stdin.close()

    def listen(self):
        c, stop = self.conf, threading.Event()
        rec, out = recorder(c), player(c)
        threading.Thread(target=lambda: rec.stderr.read(), daemon=True).start()
        feeder = threading.Thread(target=self.feed, args=(out, stop), daemon=True)
        feeder.start()
        sonar, size, group, told = dsp.Sonar(c["low"], c["high"]), dsp.N * 4, [], False
        try:
            for _ in range(int(dsp.FPS)):                       # пока тон не вышел на полный уровень
                rec.stdout.read(size)
            while self.wanted():
                raw = rec.stdout.read(size)
                if len(raw) < size or out.poll() is not None:
                    return "Звук оборвался. Включи сонар ещё раз."
                r = sonar.push(dsp.frames(raw, 2, c["mic"]))
                if r is None:
                    if told:
                        self.send({"state": "tuning"}, True)
                    told = False
                    continue
                if not told:
                    if sonar.contrast < 15:
                        return "Микрофон не слышит тон. Открой крышку ноута или прибавь уровень в настройках."
                    self.send({"state": "live", "near": dsp.NEAR, "far": dsp.FAR, "contrast": round(float(sonar.contrast))}, True)
                    told = True
                group.append(r)
                if len(group) == 3:
                    self.send(column(group))
                    group = []
        finally:
            stop.set()
            feeder.join(1)
            with contextlib.suppress(subprocess.TimeoutExpired):
                out.wait(1)
            end(out)
            end(rec)
        return None


def column(group):
    snr = np.max([g["snr"] for g in group], axis=0)
    snr = snr[:len(snr) // CELL * CELL].reshape(-1, CELL).max(1)
    d = [g["range"] for g in group if g["range"]]
    return {"c": base64.b64encode(np.clip(snr * 5, 0, 255).astype(np.uint8).tobytes()).decode(),
            "m": round(float(np.median(d)), 2) if d else None}


# ---------------------------------------------------------------- страница
class Page(BaseHTTPRequestHandler):
    engine = None

    def mine(self):
        # Только обращение по адресу или имени homebox: чужой сайт не доберётся через подмену DNS.
        return re.fullmatch(r"(\d+\.\d+\.\d+\.\d+|localhost|homebox(\.[\w.-]+)?)(:\d+)?", self.headers.get("Host", ""))

    def do_GET(self):
        if not self.mine():
            return self.send_error(403)
        if self.path == "/":
            return self.reply((HERE / "page.html").read_bytes(), "text/html; charset=utf-8")
        if m := re.fullmatch(r"/fonts/([\w-]+\.woff2)", self.path):
            if (HERE / "fonts" / m[1]).exists():
                return self.reply((HERE / "fonts" / m[1]).read_bytes(), "font/woff2")
        if self.path == "/api/stream":
            return self.stream()
        self.send_error(404)

    def do_POST(self):
        # Своего заголовка чужая страница без разрешения сервера не пришлёт, поэтому включить микрофон она не может.
        if not self.mine() or self.headers.get("X-Sonar") != "1":
            return self.send_error(403)
        if self.path not in ("/api/on", "/api/off", "/api/test"):
            return self.send_error(404)
        self.engine.switch(self.path != "/api/off", self.path == "/api/test")
        self.reply(b"{}", "application/json")

    def stream(self):
        if len(self.engine.clients) >= 6:
            return self.send_error(503)
        self.head("text/event-stream")
        self.connection.settimeout(10)
        q = self.engine.join()
        try:
            while True:
                try:
                    msg = f"data: {json.dumps(q.get(timeout=5), ensure_ascii=False)}\n\n"
                except queue.Empty:
                    msg = ":\n\n"
                self.wfile.write(msg.encode())
        except OSError:
            pass
        finally:
            self.engine.leave(q)

    def head(self, kind, size=None):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        if size is not None:
            self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()

    def reply(self, body, kind):
        self.head(kind, len(body))
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def main():
    conf = {**DEFAULT, **(json.loads(CONF.read_text()) if CONF.exists() else {})}
    if sys.argv[1:] == ["probe"]:
        return probe(conf)
    if sys.argv[1:] == ["report"]:
        return report()
    if sys.argv[1:] != ["web"]:
        sys.exit(__doc__)
    Page.engine = Engine(conf)
    ThreadingHTTPServer(("0.0.0.0", PORT), Page).serve_forever()


if __name__ == "__main__":
    main()
