#!/usr/bin/env python3
"""Пульт homebox в Telegram: тот же бот, что присылает алерты, теперь ещё и отвечает.

Кнопки: состояние сервера и ПК, интернет за неделю, последний матч, разбудить ПК, воздух, землетрясение.
Любой текст: поиск по своим файлам, найденное бот присылает по нажатию.
Ссылка: скачать видео в общую папку или прислать звук.

Отвечает только владельцу из bot.json, остальных не замечает. Входящих портов нет, sudo не нужен.
Скачивает по одному, не быстрее RATE, и ждёт, пока на ПК закроют Valorant.
"""
import collections, datetime as dt, http.client, json, os, re, shutil, signal, socket, statistics, subprocess, sys, threading, time
import urllib.error, urllib.parse, urllib.request, uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HOME = Path.home()
BOT = Path(os.environ.get("BOT_JSON", HOME / ".config/homebox-notify/bot.json"))
TG_API = os.environ.get("TG_API", "https://api.telegram.org")
PC_STATUS = Path(os.environ.get("PC_STATUS", "/var/lib/pcwatch/status.json"))
EVENTS = Path(os.environ.get("EVENTS", "/var/lib/pcwatch/events.log"))
PING_LOG = Path(os.environ.get("PING_LOG", "/var/log/pinglog.log"))
SPEED_LOG = Path(os.environ.get("SPEED_LOG", "/var/log/speedlog.log"))
VALCOACH = os.environ.get("VALCOACH_URL", "http://127.0.0.1:8099")
AIR = os.environ.get("AIR_URL", "http://127.0.0.1:8108")
YOUTUBE = Path(os.environ.get("YOUTUBE_DIR", "/srv/files/YouTube"))
SHARE = os.environ.get("YOUTUBE_SHARE", r"\\192.168.1.10\files\YouTube")
WAKEPC = os.environ.get("WAKEPC", "/usr/local/bin/wakepc")
PC, PC_PORT, ROUTER, WORLD = "192.168.1.20", 445, "192.168.1.1", ("8.8.8.8", "1.1.1.1")
RATE = 1_000_000                    # байт/с на скачивание и отправку
MAX_SEND = 49_000_000               # Telegram принимает от бота файлы до 50 МБ
MIN_FREE, SMALL, STALE = 60 * 2**30, 3_000_000, 15 * 60
KEYS = [["📊 Состояние", "🌐 Интернет"], ["🎯 Последний матч", "⏰ Разбудить ПК"], ["🪟 Окно?", "🫨 Тряхнуло?"]]
HELP = """Я пульт homebox. Кнопки внизу, а ещё:

🔎 Напиши любые слова, найду их в твоих файлах и пришлю нужный.
🪟 «Окно?» скажу, открывать ли. «Окно 35»: сравню с числом на экране очистителя.
🎬 Кинь ссылку на видео, скачаю в общую папку или пришлю звук.

Качаю медленно и только когда на ПК не открыт Valorant."""
WINDOW = re.compile(r"(?:🪟\s*)?(?:окно|воздух|смог)\s*(\d{1,3})?\s*\??", re.I)
SHOOK = re.compile(r"(?:🫨\s*)?(?:тряхнуло|трясло|землетрясение)\s*\??", re.I)
SHOOK_AGAIN = 7 * 60               # толчок появляется в базах через несколько минут, тогда спрашиваем ещё раз
URL = re.compile(r"https?://[^\s<>\"]+", re.I)


# ---------- Telegram ----------
class Telegram:
    def __init__(self, token):
        self.url = f"{TG_API}/bot{token}/"

    def call(self, method, _wait=30, **params):
        body = json.dumps(params).encode()
        req = urllib.request.Request(self.url + method, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=_wait) as r:
                return json.load(r)["result"]
        except urllib.error.HTTPError as e:         # в самой ошибке есть адрес с токеном, поэтому дальше идёт только код
            raise RuntimeError(f"{method}: HTTP {e.code}") from None
        except (OSError, ValueError, http.client.HTTPException) as e:
            raise RuntimeError(f"{method}: {type(e).__name__}") from None

    def say(self, chat, text, buttons=None, keyboard=False):
        extra = {}
        if buttons:
            extra["reply_markup"] = {"inline_keyboard": buttons}
        elif keyboard:
            extra["reply_markup"] = {"keyboard": KEYS, "resize_keyboard": True, "is_persistent": True}
        return self.call("sendMessage", chat_id=chat, text=text[:4000], disable_notification=True,
                         link_preview_options={"is_disabled": True}, **extra)

    def document(self, chat, name, size, read):
        """Отправить файл потоком, не держа его в памяти и не быстрее RATE."""
        mark = uuid.uuid4().hex
        name = re.sub(r'[\r\n"\\]', "_", name)
        head = (f'--{mark}\r\nContent-Disposition: form-data; name="chat_id"\r\n\r\n{chat}\r\n'
                f'--{mark}\r\nContent-Disposition: form-data; name="disable_notification"\r\n\r\ntrue\r\n'
                f'--{mark}\r\nContent-Disposition: form-data; name="document"; filename="{name}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode()
        tail = f"\r\n--{mark}--\r\n".encode()

        def body():
            yield head
            left, start, done = size, time.monotonic(), 0
            while left > 0:
                part = read(min(65536, left))
                if not part:
                    raise OSError("файл оборвался")
                yield part
                left -= len(part)
                done += len(part)
                time.sleep(max(0, done / RATE - (time.monotonic() - start)))
            yield tail
        req = urllib.request.Request(self.url + "sendDocument", data=body(), headers={
            "Content-Type": f"multipart/form-data; boundary={mark}", "Content-Length": str(len(head) + size + len(tail))})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                r.read()
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"sendDocument: HTTP {e.code}") from None
        except (OSError, http.client.HTTPException) as e:
            raise RuntimeError(f"sendDocument: {type(e).__name__}") from None


# ---------- состояние ----------
def run(*cmd, timeout=15):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 1, "", type(e).__name__)


def pc():
    """Последний отчёт ПК или None, если он старше 15 минут."""
    try:
        if time.time() - PC_STATUS.stat().st_mtime > STALE:
            return None
        return json.loads(PC_STATUS.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return None


def playing():
    return bool((pc() or {}).get("valorant"))


def span(minutes):
    d, h, m = minutes // 1440, minutes % 1440 // 60, minutes % 60
    return f"{d} д {h} ч" if d else f"{h} ч {m} мин" if h else f"{m} мин"


def pc_lines():
    s = pc()
    if not s:
        return ["🔴 ПК: отчётов нет больше 15 минут, он выключен или завис"]
    gpu = [x.strip() for x in (s.get("gpu") or "").split(",")]
    out = [f"🟢 ПК: работает {span(int(s.get('uptimeMin') or 0))}" + (", идёт Valorant" if s.get("valorant") else ""),
           f"процессор {s.get('cpu', '?')}%, свободно памяти {(s.get('ramFreeMB') or 0) / 1024:.1f} ГБ" + (f", видеокарта {gpu[0].partition('.')[0]}°C" if gpu[0] else ""),
           f"свободно C: {s.get('cFreeGB', '?')} ГБ, D: {s.get('dFreeGB', '?')} ГБ"]
    if (s.get("cFreeGB") or 99) < 10:
        out.append("⚠️ на C: меньше 10 ГБ")
    return out + [f"⚠️ диск {d.get('name')}: {d['health']}" for d in s.get("disks") or [] if d.get("health") not in ("Healthy", None)]


def server_lines():
    mem = {x.split(":")[0]: int(x.split()[1]) for x in Path("/proc/meminfo").read_text().splitlines()}
    up, load = float(Path("/proc/uptime").read_text().split()[0]), Path("/proc/loadavg").read_text().split()[0]
    failed = [x.split()[0] for scope in ([], ["--user"])
              for x in run("systemctl", *scope, "list-units", "--failed", "--plain", "--no-legend").stdout.splitlines()
              if x.split() and not re.match(r"run-\w+\.", x)]        # run-*: чьи-то разовые запуски, а не службы
    out = [f"{'🔴' if failed else '🟢'} homebox: работает {span(int(up // 60))}",
           f"нагрузка {load}, свободно памяти {mem['MemAvailable'] / 2**20:.1f} ГБ, диска {shutil.disk_usage('/').free // 2**30} ГБ"]
    return out + (["упали службы: " + ", ".join(failed)] if failed else ["все службы в порядке"])


def backup_line():
    try:
        last = [x for x in tail(EVENTS, 200_000) if "Бэкап ПК" in x or "бэкап сервера" in x][-2:]
    except OSError:
        last = []
    return "\n".join(["", "💾 Бэкапы"] + [f"{x[8:10]}.{x[5:7]} {x[11:16]} {x[20:]}" for x in last]) if last else ""


def status():
    return "\n".join(server_lines() + [""] + pc_lines()) + ("\n" + b if (b := backup_line()) else "")


# ---------- интернет ----------
def tail(path, size):
    with open(path, "rb") as f:
        f.seek(0, 2)
        cut = max(0, f.tell() - size)
        f.seek(cut)
        lines = f.read().decode("utf-8", "replace").splitlines()
    return lines[1:] if cut else lines


def minutes(lines, since):
    """Минута -> {адрес: (потери %, пинг)}."""
    out = collections.defaultdict(dict)
    for x in lines:
        m = re.fullmatch(r"(\d{4}-\d\d-\d\d \d\d:\d\d):\d\d (\S+) loss=([\d.]+)% avg=(\S+)ms", x)
        if m and m[1] >= since:
            out[m[1]][m[2]] = (float(m[3]), None if m[4] == "NA" else float(m[4]))
    return out


def blame(hosts):
    """Кто виноват в эту минуту. Сервер стоит на Wi-Fi: потери до роутера это дом, а не провайдер.
    Провайдер: до роутера чисто, а снаружи потери сразу до двух адресов (один может болеть сам)."""
    if ROUTER not in hosts or not all(h in hosts for h in WORLD):
        return None
    if hosts[ROUTER][0] > 0:
        return "home"
    lost = [hosts[h][0] for h in WORLD]
    return "down" if min(lost) == 100 else "isp" if min(lost) > 0 else "ok"


def internet(now=None):
    now = now or dt.datetime.now()
    try:
        by = minutes(tail(PING_LOG, 6_000_000), f"{now - dt.timedelta(days=7):%Y-%m-%d %H:%M}")
    except OSError:
        return "Журнала пинга нет."
    who = {k: b for k in sorted(by) if (b := blame(by[k]))}
    if not who:
        return "Замеров пока нет."
    n, count = len(who), collections.Counter(who.values())
    last = by[max(who)]
    pings = [v[1] for k in who for h, v in by[k].items() if h == WORLD[0] and v[1] is not None]
    out = [f"Сейчас: до роутера {ms(last[ROUTER])}, до Google {ms(last[WORLD[0]])}", "",
           f"За 7 дней ({n} минут замеров)", f"✅ чисто: {100 * count['ok'] / n:.1f}%",
           f"🏠 терял Wi-Fi сервера или роутер: {count['home']} мин",
           f"🏢 терял провайдер: {count['isp']} мин", f"❌ интернета не было совсем: {count['down']} мин"]
    if pings:
        out.append(f"обычный пинг до Google {statistics.median(pings):.0f} мс")
    total, bad = collections.Counter(k[11:13] for k in who), collections.Counter(k[11:13] for k, b in who.items() if b in ("isp", "down"))
    worst = sorted((h for h in bad if total[h] >= 60), key=lambda h: -bad[h] / total[h])[:3]
    if worst:
        out += ["", "Худшие часы у провайдера: " + ", ".join(f"{h}:00 ({100 * bad[h] / total[h]:.1f}%)" for h in worst)]
    speed = speeds()
    if speed:
        out += ["", f"Скорость ночью, середина за {len(speed)} замеров: {statistics.median(s[0] for s in speed):.0f} вниз, {statistics.median(s[1] for s in speed):.0f} вверх, Мбит/с",
                "Меряет сервер по Wi-Fi, по кабелю может быть больше."]
    return "\n".join(out)


def ms(v):
    return "нет ответа" if v[1] is None else f"{v[1]:.0f} мс" + (f", потери {v[0]:.0f}%" if v[0] else "")


def speeds():
    try:
        got = [re.search(r"Download: ([\d.]+) \S+ .*Upload: ([\d.]+)", x) for x in tail(SPEED_LOG, 20_000)[-21:]]
    except OSError:
        return []
    return [(float(m[1]), float(m[2])) for m in got if m]


# ---------- Valorant и ПК ----------
def last_match():
    try:
        with urllib.request.urlopen(VALCOACH + "/api/display", timeout=20) as r:
            d = json.load(r)
    except (OSError, ValueError):
        return "Тренер сейчас не отвечает."
    if not d.get("last_map"):
        return "Матчей в базе пока нет."
    out = [f"🎯 {d['last_map']}" + (f": оценка {d['last_score']} из 1000" if d.get("last_score") is not None else "")]
    if d.get("rank"):
        out.append(f"Ранг {d['rank']}, {d.get('rr')} RR" + (f" ({d['last_change']:+d} за матч)" if d.get("last_change") is not None else ""))
    out += ["", "Последние матчи"]
    out += [f"{name} {round(d[k])}{unit}" for k, name, unit in (("score", "средняя оценка", ""), ("hs", "в голову", "%"), ("tap", "одной пулей", "%"), ("winrate", "побед", "%")) if d.get(k) is not None]
    if g := d.get("goal"):
        out += ["", f"Цель недели: {g['name']} {g['target']:.0f}, сейчас {g['now']:.0f}" if g.get("now") is not None else f"Цель недели: {g['name']} {g['target']:.0f}"]
    return "\n".join(out)


def alive():
    """ПК отвечает по сети. Не ping: службе с NoNewPrivileges он на homebox запрещён, а общие папки Windows открыты всегда."""
    try:
        socket.create_connection((PC, PC_PORT), 2).close()
        return True
    except OSError:
        return False


def wake(tries=30, pause=4):
    if alive():
        return "ПК уже включён."
    p = subprocess.Popen([WAKEPC], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        for _ in range(tries):
            if alive():
                return "✅ ПК включился."
            if p.poll():
                return "Не получилось отправить сигнал: wakepc закончился с ошибкой."
            time.sleep(pause)
    finally:
        if p.poll() is None:            # wakepc сам ждёт ответа на ping, здесь это уже не нужно
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
    return "Сигнал отправил, но за 2 минуты ПК не ответил."


# ---------- воздух и землетрясения (services/air) ----------
def window(room=None):
    """Открывать ли окно. room: число PM2.5 с экрана очистителя."""
    req = urllib.request.Request(AIR + ("/api/air" if room is None else "/api/room"), headers={"Content-Type": "application/json"},
                                 data=None if room is None else json.dumps({"pm": room}).encode())
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)["text"]


def shook():
    with urllib.request.urlopen(AIR + "/api/shook", timeout=60) as r:
        return json.load(r)


# ---------- поиск ----------
def find_url():
    if u := os.environ.get("FIND_URL"):
        return u
    ip = run("tailscale", "ip", "-4").stdout.split()
    return f"http://{ip[0]}:8100" if ip else ""


def search(q):
    with urllib.request.urlopen(f"{find_url()}/api/search?{urllib.parse.urlencode({'q': q[:300]})}", timeout=120) as r:
        return json.load(r)["items"][:6]


# ---------- скачивание ----------
def fetch(url, audio, wait=30):
    """Скачать через yt-dlp. Пока идёт Valorant, процесс стоит на паузе. Возвращает путь к файлу."""
    out = YOUTUBE / ("Звук" if audio else ".")
    out.mkdir(parents=True, exist_ok=True)
    kind = ["-f", "ba[ext=m4a]/ba"] if audio else [
        "-f", "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b", "--merge-output-format", "mp4"]
    cmd = [os.environ.get("YTDLP", "yt-dlp"), "--ignore-config", *kind, "--limit-rate", str(RATE), "--max-filesize", "6G", "--no-playlist", "--playlist-items", "1",
           "--windows-filenames", "--no-progress", "--quiet", "--no-warnings", "--no-simulate", "--print", "after_move:filepath",
           "-o", f"{out}/%(uploader,extractor)s - %(title).120B.%(ext)s", "--", url]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    paused = False
    try:
        while True:
            try:
                text = p.communicate(timeout=wait)[0]
                break
            except subprocess.TimeoutExpired:
                if playing() != paused:
                    paused = not paused
                    os.killpg(p.pid, signal.SIGSTOP if paused else signal.SIGCONT)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
    lines = [x for x in text.splitlines() if x.strip()]
    if p.returncode == 0 and lines and Path(lines[-1]).is_file():
        return Path(lines[-1])
    why = next((x for x in lines if x.startswith("ERROR")), "файл не появился, возможно он больше 6 ГБ")
    raise RuntimeError(re.sub(r"^ERROR: (\[[^\]]*\] )?", "", why)[:300])


# ---------- разговор ----------
class Pult:
    def __init__(self, tg, owner):
        self.tg, self.owner = tg, owner
        self.links = collections.OrderedDict()
        self.quick, self.heavy = ThreadPoolExecutor(2), ThreadPoolExecutor(1)

    def go(self, pool, f, *a):
        def safe():
            try:
                f(*a)
            except Exception as e:
                # Текст запроса и имена файлов личные, в журнал идёт только вид ошибки.
                print(f"{f.__name__}: {type(e).__name__}" + (f": {e}" if isinstance(e, RuntimeError) and f != self.download else ""), file=sys.stderr, flush=True)
                try:
                    self.say("Не получилось: " + (str(e) if isinstance(e, RuntimeError) else "нужная служба не ответила"))
                except RuntimeError:
                    pass
        return pool.submit(safe)

    def say(self, text, **kw):
        return self.tg.say(self.owner, text, **kw)

    def update(self, u, now=None):
        """Разобрать одно сообщение или нажатие. Чужие и старые пропускаются."""
        now = now or time.time()
        if q := u.get("callback_query"):
            if (q.get("from") or {}).get("id") != self.owner:
                return None
            try:
                self.tg.call("answerCallbackQuery", callback_query_id=q["id"])
            except RuntimeError:
                pass            # нажатие старое, но сделать дело это не мешает
            return self.press(q.get("data") or "")
        m = u.get("message") or {}
        if (m.get("from") or {}).get("id") != self.owner or (m.get("chat") or {}).get("type") != "private":
            return None
        if now - m.get("date", 0) > 600:        # пока сервер лежал, команды устарели
            return None
        text = (m.get("text") or m.get("caption") or "").strip()
        return self.text(text) if text else None

    def text(self, text):
        if f := {KEYS[0][0]: status, KEYS[0][1]: internet, KEYS[1][0]: last_match}.get(text):
            return self.go(self.quick, self.answer, f)
        if text == KEYS[1][1]:
            return self.go(self.quick, self.wake)
        if m := WINDOW.fullmatch(text):
            return self.go(self.quick, lambda: self.say(window(m[1] and int(m[1])), keyboard=True))
        if SHOOK.fullmatch(text):
            return self.go(self.quick, self.shook)
        if text.startswith("/"):
            return self.go(self.quick, lambda: self.say(HELP, keyboard=True))
        if m := URL.search(text):
            key = uuid.uuid4().hex[:12]
            self.links[key] = m[0]
            while len(self.links) > 50:
                self.links.popitem(last=False)
            return self.go(self.quick, lambda: self.say("Что сделать со ссылкой?", buttons=[
                [{"text": "🎬 Скачать видео", "callback_data": "v:" + key}, {"text": "🎵 Прислать звук", "callback_data": "a:" + key}]]))
        return self.go(self.quick, self.find, text)

    def press(self, data):
        kind, _, arg = data.partition(":")
        if kind == "f" and arg.isdigit():
            return self.go(self.heavy, self.send_found, int(arg))
        if kind in ("a", "v"):
            url = self.links.pop(arg, None)
            if not url:
                return self.go(self.quick, lambda: self.say("Эта ссылка уже в работе или устарела. Если нужно, пришли её ещё раз."))
            return self.go(self.heavy, self.download, url, kind == "a")
        return None

    def answer(self, f):
        self.say(f(), keyboard=True)

    def wake(self):
        self.say("Проверяю ПК, это займёт до двух минут.")
        self.say(wake())

    def shook(self, again=True):
        r = shook()
        later = again and r["found"] is False
        self.say(r["text"] + (" Проверю ещё раз через 7 минут и напишу." if later else ""))
        if later:
            t = threading.Timer(SHOOK_AGAIN, lambda: self.go(self.quick, self.shook, False))
            t.daemon = True
            t.start()

    def find(self, q):
        self.tg.call("sendChatAction", chat_id=self.owner, action="typing")
        try:
            items = search(q)
        except (OSError, ValueError, KeyError):
            return self.say("Поиск по файлам сейчас не отвечает.")
        if not items:
            return self.say("Ничего не нашёл. Попробуй другие слова.")
        text = "\n\n".join(f"{i}. {x['title']}\n{x.get('shown') or ''}" for i, x in enumerate(items, 1))
        nums = [{"text": f"📎 {i}", "callback_data": f"f:{x['id']}"} for i, x in enumerate(items, 1)]
        return self.say(text + "\n\nНажми номер, пришлю файл.", buttons=[nums[:3], nums[3:]] if len(nums) > 3 else [nums])

    def wait_game(self):
        """Подождать, пока на ПК играют."""
        if playing():
            self.say("Ты играешь, сделаю это после матча.")
            while playing():
                time.sleep(60)

    def send_found(self, fid):
        with urllib.request.urlopen(f"{find_url()}/file?id={fid}", timeout=30) as r:
            size = int(r.headers["Content-Length"])
            name = urllib.parse.unquote(r.headers.get("Content-Disposition", "").partition("filename*=UTF-8''")[2]) or "file"
            if 0 < size <= SMALL or 0 < size <= MAX_SEND and not playing():
                return self.tg.document(self.owner, name, size, r.read)
        if size > MAX_SEND:
            return self.say(f"{name}: {size / 1e6:.0f} МБ, Telegram такие от бота не берёт.\nОткрой через Tailscale: {find_url()}/file?id={fid}")
        if not size:
            return self.say(f"{name}: файл пустой.")
        self.wait_game()
        return self.send_found(fid)

    def download(self, url, audio):
        if shutil.disk_usage(YOUTUBE if YOUTUBE.exists() else "/").free < MIN_FREE:
            return self.say("На сервере меньше 60 ГБ, скачивать не стал.")
        self.wait_game()
        self.say("Качаю, напишу, когда будет готово.")
        f = fetch(url, audio)
        size = f.stat().st_size
        if audio and size <= MAX_SEND:
            self.wait_game()
            with open(f, "rb") as r:
                return self.tg.document(self.owner, f.name, size, r.read)
        return self.say(f"✅ {f.name}\n{size / 1e6:.0f} МБ, лежит в {SHARE}" + (r"\Звук" if audio else ""))


def main():
    cfg = json.loads(BOT.read_text())
    tg, offset, fails = Telegram(cfg["token"]), 0, 0
    bot = Pult(tg, int(cfg["owner"]))
    print("пульт запущен", flush=True)
    while True:
        try:
            got = tg.call("getUpdates", _wait=70, timeout=50, offset=offset, allowed_updates=["message", "callback_query"])
            fails = 0
        except RuntimeError as e:
            fails += 1
            if fails in (1, 10):        # без интернета журнал не засоряем
                print(e, file=sys.stderr, flush=True)
            time.sleep(min(60, 5 * fails))
            continue
        for u in got:
            offset = u["update_id"] + 1
            try:
                bot.update(u)
            except Exception as e:
                print(f"update: {type(e).__name__}", file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
