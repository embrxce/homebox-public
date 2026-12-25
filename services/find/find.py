#!/usr/bin/env python3
"""Поиск по своим файлам: по словам и по смыслу.

  find.py index     обойти папки и дописать новое в индекс
  find.py web       страница поиска (порт 8100, только через Tailscale)
  find.py q ЗАПРОС  поиск в терминале
  find.py stat      что в индексе

Файлы только читаются. Индекс можно удалить и собрать заново.
Модель смысла занимает сотни мегабайт, поэтому живёт в отдельном процессе: он запускается с первым запросом
и выключается через три минуты тишины. Когда памяти мало, страница ищет только по словам и говорит об этом.
"""
import json, os, re, sqlite3, subprocess, sys, threading, time, urllib.parse, zipfile
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("FIND_DATA", Path.home() / ".local/share/find"))
PORT = int(os.environ.get("FIND_PORT", 8100))
IDLE, NEED_MB = 180, int(os.environ.get("FIND_NEED_MB", 1300))
# папка на сервере, как её видно на ПК, вид
ROOTS = [
    ("/srv/backup/pc/Documents", r"D:\Documents", "ПК"),
    ("/srv/backup/pc/Desktop", r"D:\Desktop", "ПК"),
    ("/srv/backup/pc/Projects", r"D:\Projects", "ПК"),
    ("/srv/files", r"\\192.168.1.10\files", "Сервер"),
    ("/srv/photos/phone", r"\\192.168.1.10\phone", "Телефон"),
    ("/home/claude/homebox/reports", "", "Сервер"),
]
if os.environ.get("FIND_ROOTS"):
    ROOTS = [tuple(r) for r in json.loads(os.environ["FIND_ROOTS"])]
CLIPS = Path(os.environ.get("CLIPS_JSON", Path.home() / ".local/share/clips/clips.json"))
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "env", "site-packages", "dist", "build", "target", "vendor", "игры", "torrent", "torrent links",
             "my games", "$recycle.bin", "system volume information", "appdata", "cache", "logs"}
# Сейвы и моды игр: тысячи служебных текстов, которые забивают поиск.
GAMES = re.compile(r"(klei|medal|anno 1800|kovaak)\b", re.I)
# Пароли и ключи в индекс не попадают даже именем.
SECRET = re.compile(r"secret|passw|парол|credential|token|\.env|id_rsa|id_ed25519|wallet|\.pem$|\.key$|\.kdbx?$|recovery.?code|seed.?phrase", re.I)
TEXT = {".txt", ".md", ".csv", ".rst", ".rtf"}
OFFICE = {".docx", ".pptx", ".xlsx"}
MEDIA = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic", ".mp4", ".mov", ".mkv", ".webm", ".mp3", ".m4a", ".ogg", ".wav", ".flac"}
NAMED = MEDIA | {".pdf", ".doc", ".xls", ".ppt", ".zip", ".rar", ".7z", ".iso", ".exe", ".apk", ".epub", ".fb2", ".djvu", ".drawio", ".vsdx", ".psd", ".ipynb"}
MAX_TEXT, MAX_FILE, CHUNK, OVERLAP, MAX_CHUNKS, MIN_IMAGE = 300_000, 80_000_000, 700, 100, 150, 15_000
INLINE = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif", ".pdf": "application/pdf",
          ".mp4": "video/mp4", ".mov": "video/quicktime", ".webm": "video/webm", ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".ogg": "audio/ogg", ".wav": "audio/wav"}


# ---------- база ----------
def db():
    DATA.mkdir(parents=True, exist_ok=True, mode=0o700)
    c = sqlite3.connect(DATA / "find.db", timeout=60)
    c.row_factory = sqlite3.Row
    c.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, mtime INTEGER, size INTEGER, kind TEXT, title TEXT, shown TEXT);
    CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY, file INTEGER NOT NULL, text TEXT NOT NULL, vec BLOB);
    CREATE INDEX IF NOT EXISTS chunks_file ON chunks(file);
    CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(text, content='chunks', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
    CREATE TRIGGER IF NOT EXISTS chunks_in AFTER INSERT ON chunks BEGIN INSERT INTO words(rowid, text) VALUES(new.id, new.text); END;
    CREATE TRIGGER IF NOT EXISTS chunks_out AFTER DELETE ON chunks BEGIN INSERT INTO words(words, rowid, text) VALUES('delete', old.id, old.text); END;
    CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
    """)
    return c


def drop(c, fid):
    c.execute("DELETE FROM chunks WHERE file=?", (fid,))
    c.execute("DELETE FROM files WHERE id=?", (fid,))


# ---------- чтение файлов ----------
def decode(b):
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", "replace")
    try:
        return b.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        # обрезанный на середине буквы конец файла ещё не повод считать его cp1251
        return b.decode("utf-8-sig", "ignore") if e.start > len(b) - 4 else b.decode("cp1251", "replace")


def office(p):
    ext, out, n = p.suffix.lower(), [], 0
    want = {".docx": r"word/(document|footnotes)\.xml", ".pptx": r"ppt/(slides|notesSlides)/[^/]+\.xml", ".xlsx": r"xl/(sharedStrings|workbook)\.xml"}[ext]
    with zipfile.ZipFile(p) as z:
        names = [i for i in z.infolist() if re.fullmatch(want, i.filename) and i.file_size < 30_000_000]
        for i in sorted(names, key=lambda i: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", i.filename)]):
            for e in ET.fromstring(z.read(i)).iter():
                tag = e.tag.rsplit("}", 1)[-1]
                if tag == "t" and e.text:
                    out.append(e.text)
                    n += len(e.text)
                elif tag in ("p", "si", "tr"):
                    out.append("\n")
                elif tag == "sheet":
                    out.append(e.get("name", "") + "\n")
            if n > MAX_TEXT:
                break
    return "".join(out)


def pdf(p):
    """Отдельный процесс с пределом времени и памяти: битый PDF не должен остановить весь обход."""
    code = ("import resource,sys;resource.setrlimit(resource.RLIMIT_AS,(700<<20,)*2)\nfrom pypdf import PdfReader\nn=0\n"
            "for g in PdfReader(sys.argv[1]).pages:\n t=g.extract_text() or '';sys.stdout.buffer.write((t+'\\n').encode('utf-8','replace'));n+=len(t)\n if n>%d: break" % MAX_TEXT)
    r = subprocess.run([sys.executable, "-I", "-c", code, str(p)], capture_output=True, timeout=120)
    if r.returncode and not r.stdout:
        raise ValueError("PDF не читается")
    return r.stdout.decode("utf-8", "replace")


def text_of(p, size):
    ext = p.suffix.lower()
    if size > MAX_FILE:
        return ""
    if ext in TEXT:
        with open(p, "rb") as f:
            s = decode(f.read(MAX_TEXT))
        return re.sub(r"\\'[0-9a-f]{2}|\\[a-z]+-?\d* ?|[{}]", "", s) if ext == ".rtf" else s
    if ext in OFFICE:
        return office(p)
    return pdf(p) if ext == ".pdf" else ""


def split(s):
    """Куски около CHUNK знаков, граница по абзацу или предложению, с небольшим нахлёстом."""
    s = re.sub(r"[ \t\r\f\v\x00]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s).strip()[:MAX_TEXT]
    out, i = [], 0
    while i < len(s) and len(out) < MAX_CHUNKS:
        j = min(i + CHUNK, len(s))
        if j < len(s):
            cut = max(s.rfind("\n", i + CHUNK // 2, j), s.rfind(". ", i + CHUNK // 2, j))
            j = cut + 1 if cut > 0 else j
        if len(re.findall(r"\w", s[i:j])) > 20:
            out.append(s[i:j].strip())
        if j >= len(s):
            break
        i = max(j - OVERLAP, i + 1)
    return out


def walk(root):
    for d, dirs, names in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x.lower() not in SKIP_DIRS and not x.startswith(".") and not SECRET.search(x) and not GAMES.match(x))
        for n in names:
            ext = os.path.splitext(n)[1].lower()
            if (ext in TEXT or ext in OFFICE or ext in NAMED) and not n.startswith((".", "~$")) and not SECRET.search(n):
                yield Path(d, n)


def wanted():
    """Что должно быть в индексе: путь -> (mtime, размер, вид, заголовок, путь на ПК, готовый текст)."""
    out, clips = {}, {}
    try:
        clips = {x["path"]: x for x in json.loads(CLIPS.read_text())}
    except (OSError, ValueError):
        pass
    for root, shown, kind in ROOTS:
        if not os.path.isdir(root):
            continue
        for p in walk(root):
            try:
                st = p.lstat()
            except OSError:
                continue
            if not os.path.isfile(p) or p.is_symlink() or p.suffix.lower() in MEDIA and st.st_size < MIN_IMAGE and str(p) not in clips:
                continue
            rel, clip = str(p.relative_to(root)), clips.get(str(p))
            pc = f"{shown}\\{rel}".replace("/", "\\") if shown else str(p)
            if clip:
                # Описание клипа может измениться без изменения файла, поэтому входит в отметку.
                stamp = int(st.st_mtime) ^ (sum(clip["text"].encode()) << 8)
                out[str(p)] = (stamp, st.st_size, "Клип", clip["title"], pc, clip["text"])
            else:
                out[str(p)] = (int(st.st_mtime), st.st_size, "Клип" if "Клипы Valorant" in rel else kind, p.name, pc, None)
    return out


def label(p, kind, title):
    """Имя и папки тоже ищутся: «договор_аренды_2025» и «Фото/Самарканд» говорят сами за себя."""
    folders = [x for x in Path(p).parts[3:-1] if x not in ("backup", "pc")]
    return re.sub(r"[_\-.]+", " ", f"{Path(title).stem}. {' / '.join(folders[-3:])}. {Path(p).suffix[1:]}").strip()


def index(embed=None):
    c = db()
    want, have = wanted(), {r["path"]: r for r in c.execute("SELECT * FROM files")}
    # Папка бэкапа не смонтирована или пуста: это сбой, а не повод забыть всё.
    if have and len(want) < len(have) * 0.3:
        raise SystemExit(f"файлов {len(want)}, а в индексе {len(have)}: похоже на сбой папок, индекс не трогаю")
    for path in set(have) - set(want):
        drop(c, have[path]["id"])
    bad = done = 0
    for path, (mtime, size, kind, title, shown, text) in want.items():
        h = have.get(path)
        if h and (h["mtime"], h["size"], h["title"]) == (mtime, size, title):
            continue
        if h:
            drop(c, h["id"])
        try:
            body = text if text is not None else text_of(Path(path), size)
        except Exception as e:
            bad += 1
            body = ""
            print(f"не прочитан {path}: {type(e).__name__}", file=sys.stderr)
        fid = c.execute("INSERT INTO files(path, mtime, size, kind, title, shown) VALUES(?,?,?,?,?,?)", (path, mtime, size, kind, title, shown)).lastrowid
        c.executemany("INSERT INTO chunks(file, text) VALUES(?,?)", [(fid, t) for t in [label(path, kind, title), *split(body)]])
        done += 1
        if done % 50 == 0:
            c.commit()
    c.commit()
    todo = c.execute("SELECT count(*) FROM chunks WHERE vec IS NULL").fetchone()[0]
    print(f"файлов {len(want)}, новых {done}, не прочитано {bad}, считаю смысл для {todo} кусков", flush=True)
    if todo:
        embed = embed or Model().passages
        t0 = time.time()
        # По одному куску: на N4120 это и быстрее пакетов (110 против 80 в минуту), и на 70 МБ легче.
        while rows := c.execute("SELECT id, text FROM chunks WHERE vec IS NULL LIMIT 16").fetchall():
            c.executemany("UPDATE chunks SET vec=? WHERE id=?", [(embed([r["text"]])[0], r["id"]) for r in rows])
            c.commit()
        print(f"готово за {time.time() - t0:.0f} с", flush=True)
    c.execute("INSERT OR REPLACE INTO kv VALUES('indexed', ?)", (str(int(time.time())),))
    c.commit()


# ---------- смысл ----------
class Model:
    """multilingual-e5-small, int8, через onnxruntime. Вектор 384 числа, длина 1."""
    def __init__(self):
        import numpy as np, onnxruntime as ort
        from tokenizers import Padding, Tokenizer, Truncation
        self.np, o = np, ort.SessionOptions()
        o.intra_op_num_threads = int(os.environ.get("FIND_THREADS", 2))
        o.enable_cpu_mem_arena = False      # иначе память пакета остаётся занятой навсегда
        tok = Tokenizer.from_file(str(DATA / "model/tokenizer.json"))
        tok.truncation, tok.padding = Truncation(max_length=384), Padding(pad_id=1, pad_token="<pad>")
        self.tok = tok.compile()
        self.net = ort.InferenceSession(str(DATA / "model/model.onnx"), o, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.net.get_inputs()}

    def run(self, texts):
        np, enc = self.np, self.tok.encode_batch(texts)
        ids, mask = (np.array([getattr(e, k) for e in enc], dtype=np.int64) for k in ("ids", "attention_mask"))
        feed = {"input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids)}
        h = self.net.run(None, {k: v for k, v in feed.items() if k in self.inputs})[0]
        m = mask[..., None].astype(np.float32)
        v = (h * m).sum(1) / m.sum(1)
        return (v / np.linalg.norm(v, axis=1, keepdims=True)).astype(np.float32)

    def passages(self, texts):
        return [v.tobytes() for v in self.run(["passage: " + t for t in texts])]

    def query(self, text):
        return self.run(["query: " + text])[0]


def worker():
    """Дочерний процесс: строка с запросом на входе, номера ближайших кусков на выходе."""
    m = Model()
    np, c, stamp, ids, mat = m.np, db(), None, None, None
    print("ready", flush=True)
    for line in sys.stdin:
        now = c.execute("SELECT v FROM kv WHERE k='indexed'").fetchone()
        if mat is None or stamp != (now and now[0]):
            rows = c.execute("SELECT id, vec FROM chunks WHERE vec IS NOT NULL").fetchall()
            ids = np.array([r["id"] for r in rows], dtype=np.int64)
            mat = np.frombuffer(b"".join(r["vec"] for r in rows), dtype=np.float32).reshape(len(rows), -1) if rows else np.zeros((0, 384), np.float32)
            # У этой модели все тексты похожи друг на друга на 0,8. Без общей части видно, чем они отличаются.
            mean = mat.mean(0) if len(rows) > 50 else np.zeros(384, np.float32)
            mat = mat - mean
            mat /= np.linalg.norm(mat, axis=1, keepdims=True) + 1e-9
            stamp = now and now[0]
        v = m.query(json.loads(line)) - mean
        s = mat @ (v / (np.linalg.norm(v) + 1e-9))
        top = np.argsort(-s)[:80]
        print(json.dumps([[int(ids[i]), round(float(s[i]), 4)] for i in top]), flush=True)


class Meaning:
    """Держит процесс с моделью, пока им пользуются."""
    def __init__(self):
        self.p, self.used, self.lock = None, 0, threading.Lock()

    @staticmethod
    def free_mb():
        with open("/proc/meminfo") as f:
            return next(int(x.split()[1]) // 1024 for x in f if x.startswith("MemAvailable"))

    def stop(self):
        if self.p:
            self.p.kill()
            self.p.communicate()
            self.p = None

    def ask(self, q):
        """Ближайшие куски или None, если модель сейчас недоступна."""
        with self.lock:
            try:
                if self.p and self.p.poll() is not None:
                    self.stop()
                if not self.p:
                    if self.free_mb() < NEED_MB or not (DATA / "model/model.onnx").exists():
                        return None
                    self.p = subprocess.Popen([sys.executable, str(HERE / "find.py"), "worker"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
                    threading.Thread(target=self.watch, args=(self.p,), daemon=True).start()
                    kill = threading.Timer(60, self.p.kill)
                    kill.start()
                    ok = self.p.stdout.readline().strip() == "ready"
                    kill.cancel()
                    if not ok:
                        self.stop()
                        return None
                self.used = time.time()
                kill = threading.Timer(30, self.p.kill)
                kill.start()
                self.p.stdin.write(json.dumps(q) + "\n")
                self.p.stdin.flush()
                line = self.p.stdout.readline()
                kill.cancel()
                self.used = time.time()
                return json.loads(line)
            except (OSError, ValueError):
                self.stop()
                return None

    def watch(self, p):
        while True:
            time.sleep(10)
            with self.lock:
                if self.p is not p:
                    return
                if time.time() - self.used > IDLE:
                    self.stop()
                    return


# ---------- поиск ----------
STOP = set("без был была были быть вам вас весь все всё где для его если есть еще ещё или как какой какая какие когда кто мне мой моя моё мои над нас "
           "она они оно ото под при про так там тот тут что чтобы эта эти это этот друг друга сколько the and for with from what how".split())


def fts(q, glue=" OR "):
    """Слова запроса без окончаний: «договоры» находят «договор». Кавычки не дают запросу стать командой FTS."""
    words = [w for w in re.findall(r"\w+", q.lower()) if len(w) > 2 and w not in STOP or w.isdigit()][:12]
    return glue.join('"%s"%s' % (w if len(w) < 5 else w[:max(4, len(w) - 2)], "" if len(w) < 4 else "*") for w in words)


def search(c, q, meaning, kind=None, limit=30):
    score, best = {}, {}
    near = meaning.ask(q) if meaning else None

    def byword(glue):
        m = fts(q, glue)
        return [r["rowid"] for r in c.execute("SELECT rowid FROM words WHERE words MATCH ? ORDER BY rank LIMIT 80", (m,))] if m else []
    # Все слова рядом это почти точное попадание. Одно случайное слово из запроса весит мало и не перебивает смысл.
    for weight, ids in ((1, byword(" AND ")), (.3, byword(" OR ")), (.9, [i for i, _ in near or []])):
        seen = set()
        for i in ids:
            r = c.execute("SELECT file FROM chunks WHERE id=?", (i,)).fetchone()
            if not r or r["file"] in seen:      # от файла в каждом списке считается только лучший кусок
                continue
            seen.add(r["file"])
            score[r["file"]] = score.get(r["file"], 0) + weight / (30 + len(seen))
            best.setdefault(r["file"], i)
    out = []
    for f in sorted(score, key=score.get, reverse=True):
        r = c.execute("SELECT * FROM files WHERE id=?", (f,)).fetchone()
        if not r or kind and r["kind"] != kind:
            continue
        # Первый кусок это имя и папка, их видно и так: вместо него показываем начало текста.
        name = c.execute("SELECT min(id) FROM chunks WHERE file=?", (f,)).fetchone()[0]
        text = c.execute("SELECT text FROM chunks WHERE file=? AND id>=? ORDER BY id LIMIT 1", (f, max(best[f], name + 1))).fetchone()
        text = text["text"] if text else ""
        ext = Path(r["path"]).suffix.lower()
        out.append(dict(id=f, title=r["title"], shown=r["shown"], kind=r["kind"], text=text[:420], ext=ext[1:], size=r["size"],
                        day=time.strftime("%d.%m.%Y", time.localtime(os.path.getmtime(r["path"]))) if os.path.exists(r["path"]) else "",
                        image=ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"), video=ext in (".mp4", ".webm", ".mov")))
        if len(out) >= limit:
            break
    return dict(items=out, meaning=near is not None)


def recent_clips(c):
    try:
        clips = json.loads(CLIPS.read_text())
    except (OSError, ValueError):
        return []
    out = []
    for x in sorted(clips, key=lambda x: -x["at"])[:60]:
        r = c.execute("SELECT id FROM files WHERE path=?", (x["path"],)).fetchone()
        if r:
            out.append(dict(id=r["id"], title=x["title"], text=x["text"], day=time.strftime("%d.%m %H:%M", time.localtime(x["at"])),
                            video=not x.get("image"), image=bool(x.get("image")), marks=x.get("marks", [])))
    return out


# ---------- страница ----------
class Page(BaseHTTPRequestHandler):
    meaning, hosts, protocol_version = Meaning(), set(), "HTTP/1.1"

    def reply(self, body, kind="application/json; charset=utf-8", code=200):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        # Чужой сайт не должен прочитать файлы через браузер хозяина, подменив DNS.
        if self.headers.get("Host", "").rsplit(":", 1)[0] not in self.hosts:
            return self.reply("нет", "text/plain; charset=utf-8", 403)
        u = urllib.parse.urlparse(self.path)
        a = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        c = db()
        try:
            if u.path == "/":
                self.reply((HERE / "page.html").read_bytes(), "text/html; charset=utf-8")
            elif u.path == "/api/search":
                q = a.get("q", "").strip()[:300]
                self.reply(json.dumps(search(c, q, self.meaning, a.get("kind") or None) if q else dict(items=[], meaning=True), ensure_ascii=False))
            elif u.path == "/api/clips":
                self.reply(json.dumps(recent_clips(c), ensure_ascii=False))
            elif u.path == "/api/stat":
                self.reply(json.dumps(stat(c), ensure_ascii=False))
            elif u.path == "/file" and a.get("id", "").isdigit():
                self.file(c, int(a["id"]))
            else:
                self.reply("{}", code=404)
        finally:
            c.close()

    do_HEAD = do_GET

    def file(self, c, fid):
        r = c.execute("SELECT path FROM files WHERE id=?", (fid,)).fetchone()
        real = os.path.realpath(r["path"]) if r else ""
        if not real or not any(real.startswith(os.path.realpath(x[0]) + "/") for x in ROOTS) or not os.path.isfile(real):
            return self.reply("{}", code=404)
        ext, size = os.path.splitext(real)[1].lower(), os.path.getsize(real)
        kind = INLINE.get(ext) or ("text/plain; charset=utf-8" if ext in TEXT else "application/octet-stream")
        a, b, part = 0, size - 1, False
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m and (m[1] or m[2]):
            a = int(m[1]) if m[1] else max(0, size - int(m[2]))
            b = min(int(m[2]), size - 1) if m[1] and m[2] else size - 1
            part = True
            if a > b:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                return self.end_headers()
        self.send_response(206 if part else 200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(b - a + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'")
        way = "inline" if kind != "application/octet-stream" else "attachment"
        self.send_header("Content-Disposition", f"{way}; filename*=UTF-8''{urllib.parse.quote(os.path.basename(real))}")
        if part:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(real, "rb") as f:
            f.seek(a)
            left = b - a + 1
            try:
                while left > 0 and (chunk := f.read(min(1 << 18, left))):
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

    def log_message(self, *a):
        pass        # запросы личные, в журнал не пишем


def stat(c):
    one = lambda q: c.execute(q).fetchone()[0]
    t = c.execute("SELECT v FROM kv WHERE k='indexed'").fetchone()
    return dict(files=one("SELECT count(*) FROM files"), chunks=one("SELECT count(*) FROM chunks"), ready=one("SELECT count(*) FROM chunks WHERE vec IS NOT NULL"),
                kinds=[r[0] for r in c.execute("SELECT kind FROM files GROUP BY kind ORDER BY count(*) DESC")],
                indexed=time.strftime("%d.%m %H:%M", time.localtime(int(t[0]))) if t else "")


def web():
    host = os.environ.get("FIND_HOST") or subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True).stdout.strip().split("\n")[0]
    if not host:
        raise SystemExit("Tailscale ещё не поднялся")      # systemd попробует снова
    Page.hosts = {host, "homebox", "localhost"}
    ThreadingHTTPServer((host, PORT), Page).serve_forever()


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "index":
        index()
    elif cmd == "web":
        web()
    elif cmd == "worker":
        worker()
    elif cmd == "stat":
        print(json.dumps(stat(db()), ensure_ascii=False))
    elif cmd == "q" and len(sys.argv) > 2:
        m = Meaning()
        t = time.time()
        r = search(db(), " ".join(sys.argv[2:]), m, limit=10)
        m.stop()
        print(f"{time.time() - t:.1f} с, {'по словам и смыслу' if r['meaning'] else 'только по словам'}")
        for x in r["items"]:
            print(f"\n[{x['kind']}] {x['title']}\n  {x['shown']}\n  {re.sub(chr(10), ' ', x['text'])[:200]}")
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
