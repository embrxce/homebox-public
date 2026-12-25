#!/usr/bin/env python3
"""tvcast: пульт для старого LG (NetCast 2012), который умеет только DLNA.

Телефон или ПК открывает страницу http://homebox:8097, вставляет ссылку
(YouTube или любой сайт, который понимает yt-dlp). homebox скачивает видео
в H.264 + AAC (только склейка, без перекодирования), отдаёт его по HTTP
и через UPnP AVTransport включает на телевизоре.

Только стандартная библиотека Python + yt-dlp + ffmpeg.
"""
import html
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import uuid

import browser
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("TVCAST_PORT", "8097"))
CACHE = os.environ.get("TVCAST_DIR", "/srv/tvcast")
TV_LOCATION = os.environ.get("TVCAST_TV_LOCATION", "")  # URL описания устройства, иначе SSDP
TV_NAME = os.environ.get("TVCAST_TV_NAME", "42LM660S")
MAX_HEIGHT = int(os.environ.get("TVCAST_MAX_HEIGHT", "1080"))
KEEP = int(os.environ.get("TVCAST_KEEP", "15"))  # сколько видео держать в кэше
YTDLP = os.environ.get("TVCAST_YTDLP", "yt-dlp")
TV_PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tv.html")

# ТВ 2012 года: H.264 до 1080p и 30 к/с (60 к/с = level 4.2, может не потянуть), звук AAC.
FORMAT = (
    f"bv*[vcodec^=avc1][height<={MAX_HEIGHT}][fps<=30]+ba[acodec^=mp4a]"
    f"/b[vcodec^=avc1][height<={MAX_HEIGHT}]"
    f"/bv*[vcodec^=avc1][height<={MAX_HEIGHT}]+ba"
    f"/b[ext=mp4]"
)

AVT = "urn:schemas-upnp-org:service:AVTransport:1"
RC = "urn:schemas-upnp-org:service:RenderingControl:1"
DLNA_FEATURES = ("DLNA.ORG_OP=01;DLNA.ORG_CI=0;"
                 "DLNA.ORG_FLAGS=01700000000000000000000000000000")

state = {"status": "Готов", "progress": "", "title": "", "error": "", "ready": "",
         "stream": "", "seq": 0}
lock = threading.Lock()


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ---------------- UPnP ----------------

def ssdp_discover(timeout=3):
    """Ищет MediaRenderer в сети, возвращает LOCATION первого подходящего."""
    msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
           'MAN: "ssdp:discover"\r\nMX: 2\r\n'
           "ST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n\r\n").encode()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.settimeout(timeout)
    s.sendto(msg, ("239.255.255.250", 1900))
    found = []
    end = time.time() + timeout
    try:
        while time.time() < end:
            data, _ = s.recvfrom(4096)
            m = re.search(rb"(?im)^location:\s*(\S+)", data)
            if m:
                found.append(m.group(1).decode())
    except socket.timeout:
        pass
    finally:
        s.close()
    for loc in found:
        try:
            if TV_NAME.lower() in fetch(loc).lower():
                return loc
        except OSError:
            continue
    return found[0] if found else ""


def fetch(url, timeout=5):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


class Renderer:
    def __init__(self, location):
        self.location = location
        root = ET.fromstring(fetch(location))
        ns = {"d": "urn:schemas-upnp-org:device-1-0"}
        base = root.findtext("d:URLBase", "", ns) or location
        self.name = root.findtext(".//d:friendlyName", "ТВ", ns)
        self.ctl = {}
        for svc in root.iter("{urn:schemas-upnp-org:device-1-0}service"):
            t = svc.findtext("d:serviceType", "", ns)
            c = svc.findtext("d:controlURL", "", ns)
            for want in (AVT, RC):
                if t.split(":")[:-1] == want.split(":")[:-1]:
                    self.ctl[want] = (t, urllib.parse.urljoin(base, c))
        if AVT not in self.ctl:
            raise RuntimeError("У устройства нет AVTransport")

    def call(self, service, action, **args):
        stype, url = self.ctl[service]
        body = "".join(f"<{k}>{html.escape(str(v))}</{k}>" for k, v in args.items())
        env = ('<?xml version="1.0" encoding="utf-8"?>'
               '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
               's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
               f'<u:{action} xmlns:u="{stype}">{body}</u:{action}>'
               "</s:Body></s:Envelope>").encode()
        req = urllib.request.Request(url, data=env, headers={
            "Content-Type": 'text/xml; charset="utf-8"',
            "SOAPACTION": f'"{stype}#{action}"'})
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{action}: ТВ ответил {e.code} {e.read()[:300]!r}")

    def play_url(self, url, title):
        meta = didl(url, title)
        # 701 «Transition not available»: ТВ ещё занят прошлым видео или браузером.
        last = None
        for attempt in range(4):
            try:
                self.call(AVT, "Stop", InstanceID=0)
            except RuntimeError:
                pass
            time.sleep(0.5 + attempt)
            try:
                self.call(AVT, "SetAVTransportURI", InstanceID=0, CurrentURI=url,
                          CurrentURIMetaData=meta)
                self.call(AVT, "Play", InstanceID=0, Speed=1)
                return
            except RuntimeError as e:
                last = e
                if "701" not in str(e):
                    raise
        raise RuntimeError(f"{last}. Закрой браузер или видео на ТВ и попробуй ещё раз")

    def volume(self, delta):
        x = self.call(RC, "GetVolume", InstanceID=0, Channel="Master")
        cur = int(re.search(r"<CurrentVolume>(\d+)<", x).group(1))
        new = max(0, min(100, cur + delta))
        self.call(RC, "SetVolume", InstanceID=0, Channel="Master", DesiredVolume=new)
        return new


def didl(url, title):
    item = ('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/">'
            '<item id="tvcast" parentID="0" restricted="1">'
            f"<dc:title>{html.escape(title)}</dc:title>"
            "<upnp:class>object.item.videoItem</upnp:class>"
            f'<res protocolInfo="http-get:*:video/mp4:{DLNA_FEATURES}">{html.escape(url)}</res>'
            "</item></DIDL-Lite>")
    return item


_renderer = None


def renderer():
    global _renderer
    if _renderer is None:
        loc = TV_LOCATION or ssdp_discover()
        if not loc:
            raise RuntimeError("Телевизор не найден в сети. Он включён?")
        _renderer = Renderer(loc)
        log("ТВ:", _renderer.name, loc)
    return _renderer


def with_tv(fn):
    """Вызов к ТВ; при ошибке один раз ищем ТВ заново (IP мог смениться)."""
    global _renderer
    try:
        return fn(renderer())
    except (OSError, RuntimeError):
        _renderer = None
        return fn(renderer())


# ---------------- видео ----------------

def my_ip_for(host):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((host, 1900))
        return s.getsockname()[0]
    finally:
        s.close()


def media_url(name):
    tv_host = urllib.parse.urlparse(renderer().location).hostname
    return f"http://{my_ip_for(tv_host)}:{PORT}/media/{urllib.parse.quote(name)}"


def library():
    os.makedirs(CACHE, exist_ok=True)
    out = []
    for f in os.listdir(CACHE):
        if f.endswith(".mp4"):
            p = os.path.join(CACHE, f)
            info = {}
            try:
                info = json.load(open(p[:-4] + ".json", encoding="utf-8"))
            except (OSError, ValueError):
                pass
            out.append({"file": f, "title": info.get("title", f), "t": os.path.getmtime(p)})
    return sorted(out, key=lambda x: -x["t"])


def cleanup():
    for old in library()[KEEP:]:
        for ext in (".mp4", ".json"):
            try:
                os.remove(os.path.join(CACHE, old["file"][:-4] + ext))
            except OSError:
                pass


def set_state(**kw):
    with lock:
        state.update(kw)


def download(url):
    """Качает видео, возвращает (имя файла, название)."""
    os.makedirs(CACHE, exist_ok=True)
    vid = uuid.uuid4().hex[:12]
    out = os.path.join(CACHE, vid + ".%(ext)s")
    cmd = [YTDLP, "--no-playlist", "--newline", "--progress", "-f", FORMAT,
           "--merge-output-format", "mp4", "--remux-video", "mp4",
           "--postprocessor-args", "ffmpeg:-movflags +faststart",
           "--print", "after_move:title", "-o", out, "--", url]
    log("yt-dlp", url)
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace")
    title, tail = "", []
    for line in p.stdout:
        line = line.strip()
        tail = (tail + [line])[-5:]
        m = re.search(r"\[download\]\s+([\d.]+%.*)", line)
        if m:
            set_state(progress=m.group(1))
        elif line and not line.startswith("["):
            title = line
    if p.wait() != 0 or not os.path.exists(os.path.join(CACHE, vid + ".mp4")):
        raise RuntimeError("Не удалось скачать: " + " | ".join(tail))
    title = title or url
    with open(os.path.join(CACHE, vid + ".json"), "w", encoding="utf-8") as f:
        json.dump({"title": title, "url": url}, f, ensure_ascii=False)
    return vid + ".mp4", title


def job(url=None, file=None, push=True):
    try:
        if url:
            set_state(status="Качаю", progress="", title=url, error="", ready="")
            file, title = download(url)
            cleanup()
        else:
            title = next((x["title"] for x in library() if x["file"] == file), file)
        if not push:  # ТВ-интерфейс сам играет файл в своём браузере
            set_state(status="Готово", progress="", title=title, ready=file)
            return
        set_state(status="Включаю на ТВ", title=title)
        with_tv(lambda tv: tv.play_url(media_url(file), title))
        set_state(status="Играет", progress="")
    except Exception as e:  # показываем на странице, сервис не падает
        log("ошибка:", e)
        set_state(status="Ошибка", error=str(e))


# ---------------- поток (мгновенный старт) ----------------
# yt-dlp качает видео и звук в pipe, ffmpeg без перекодирования режет их в HLS
# (сегменты по 4 с). Браузер NetCast умеет HLS, поэтому видео стартует после
# первых сегментов, а не после всей загрузки.

SID = re.compile(r"^[0-9a-f]{12}$")
HLS_FILE = re.compile(r"^(index\.m3u8|s\d{5}\.ts)$")
_procs = []


def stop_stream():
    while _procs:
        p = _procs.pop()
        try:
            p.kill()
            p.wait(timeout=5)
        except Exception:
            pass


def hls_cleanup(keep):
    d = os.path.join(CACHE, "hls")
    for sid in os.listdir(d) if os.path.isdir(d) else []:
        if sid != keep:
            import shutil
            shutil.rmtree(os.path.join(d, sid), ignore_errors=True)


_info_cache = {}  # url -> (время, путь к info.json, название, форматы)
INFO_TTL = 1800
PREFETCH_TOP = int(os.environ.get("TVCAST_PREFETCH_TOP", "4"))


_probe_locks = {}


def probe(url):
    with lock:
        lk = _probe_locks.setdefault(url, threading.Lock())
    with lk:  # префетч и OK на одну ссылку не разбирают её дважды
        return _probe(url)


def _probe(url):
    """Один раз разбирает ссылку (это самое долгое, 5–15 с) и кэширует результат.
    Загрузчики потом берут готовый info.json и ничего не извлекают заново."""
    hit = _info_cache.get(url)
    if hit and time.time() - hit[0] < INFO_TTL and os.path.exists(hit[1]):
        return hit[1], hit[2], hit[3]
    out = subprocess.run([YTDLP, "--no-playlist", "-J", "-f", FORMAT, "--", url],
                         capture_output=True, text=True, encoding="utf-8", timeout=90)
    if out.returncode != 0:
        raise RuntimeError("Не удалось открыть ссылку: " + out.stderr.strip()[-300:])
    info = json.loads(out.stdout)
    fmts = info.get("requested_formats") or [info]
    d = os.path.join(CACHE, "info")
    os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):  # старые разборы убираем
        fp = os.path.join(d, f)
        if time.time() - os.path.getmtime(fp) > INFO_TTL:
            os.remove(fp)
    path = os.path.join(d, uuid.uuid4().hex[:12] + ".json")
    with open(path, "w", encoding="utf-8") as f:
        f.write(out.stdout)
    res = (time.time(), path, info.get("title") or url, [f.get("format_id") for f in fmts])
    _info_cache[url] = res
    return res[1], res[2], res[3]


def prefetch(url):
    try:
        probe(url)
    except Exception as e:
        log("prefetch:", e)


def _reap(procs):
    for p in procs:
        try:
            p.wait()
        except Exception:
            pass


def stream(url):
    stop_stream()
    if browser.running():
        browser.stop()
    info_json, title, fids = probe(url)
    sid = uuid.uuid4().hex[:12]
    d = os.path.join(CACHE, "hls", sid)
    os.makedirs(d, exist_ok=True)
    hls_cleanup(sid)
    pipes, inputs = [], []
    for fid in fids:
        r, w = os.pipe()
        p = subprocess.Popen([YTDLP, "-q", "--no-part", "--load-info-json", info_json,
                              "-f", fid, "-o", "-"], stdout=w, stderr=subprocess.DEVNULL)
        os.close(w)
        _procs.append(p)
        pipes.append(r)
        inputs += ["-i", f"pipe:{r}"]
    maps = ["-map", "0:v:0", "-map", "1:a:0"] if len(fids) > 1 else ["-map", "0:v:0", "-map", "0:a:0?"]
    cmd = (["ffmpeg", "-loglevel", "error", "-fflags", "+genpts"] + inputs + maps +
           ["-c", "copy", "-f", "hls", "-hls_time", "2", "-hls_list_size", "0",
            "-hls_playlist_type", "event",
            "-hls_segment_filename", os.path.join(d, "s%05d.ts"), os.path.join(d, "index.m3u8")])
    ff = subprocess.Popen(cmd, pass_fds=pipes, stderr=subprocess.PIPE, text=True)
    for r in pipes:
        os.close(r)
    _procs.append(ff)
    mine = list(_procs)
    threading.Thread(target=_reap, args=(mine,), daemon=True).start()  # без зомби
    playlist = os.path.join(d, "index.m3u8")
    end = time.time() + 60
    while time.time() < end:
        try:
            if open(playlist).read().count("#EXTINF") >= 1:
                return sid, title
        except OSError:
            pass
        if ff.poll() is not None:
            if os.path.exists(playlist):
                return sid, title  # короткое видео уже целиком готово
            raise RuntimeError("ffmpeg: " + (ff.stderr.read() or "").strip()[-300:])
        time.sleep(0.2)
    raise RuntimeError("Видео не пошло за 60 секунд")


def stream_job(url):
    try:
        set_state(status="Открываю", progress="", title=url, error="", stream="")
        sid, title = stream(url)
        with lock:
            state.update(status="Играет", title=title, stream=f"/hls/{sid}/index.m3u8")
            state["seq"] += 1
    except Exception as e:
        log("ошибка потока:", e)
        set_state(status="Ошибка", error=str(e))


BROWSER_SID = "000000000000"
BROWSER_IDLE = int(os.environ.get("TVCAST_BROWSER_IDLE", "1200"))  # с без нажатий -> стоп
_last_key = [0.0]


def browser_job(url):
    try:
        stop_stream()
        set_state(status="Открываю браузер", title=url or "YouTube", error="", stream="")
        browser.start(os.path.join(CACHE, "hls", BROWSER_SID), url)
        _last_key[0] = time.time()
        with lock:
            state.update(status="Браузер", stream=f"/hls/{BROWSER_SID}/index.m3u8",
                         title=url or "YouTube")
            state["seq"] += 1
    except Exception as e:
        log("ошибка браузера:", e)
        browser.stop()
        set_state(status="Ошибка", error=str(e))


def idle_watch():
    while True:
        time.sleep(30)
        if browser.running() and time.time() - _last_key[0] > BROWSER_IDLE:
            log("браузер простаивает, выключаю")
            browser.stop()
            set_state(status="Готов", stream="")


def start_job(**kw):
    with lock:
        if state["status"] in ("Качаю", "Включаю на ТВ", "Открываю", "Открываю браузер"):
            return False
        live = kw.pop("live", False)
        state["status"] = "Открываю" if live else ("Качаю" if kw.get("url") else "Включаю на ТВ")
    if live:
        threading.Thread(target=stream_job, args=(kw["url"],), daemon=True).start()
    else:
        threading.Thread(target=job, kwargs=kw, daemon=True).start()
    return True


YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


def search(q, n=12):
    """Поиск YouTube через yt-dlp, без скачивания."""
    out = subprocess.run([YTDLP, "--flat-playlist", "-J", "--", f"ytsearch{n}:{q}"],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    if out.returncode != 0:
        raise RuntimeError("Поиск не удался: " + out.stdout[-300:] + out.stderr[-300:])
    res = []
    for e in json.loads(out.stdout).get("entries") or []:
        if YT_ID.match(e.get("id") or ""):
            d = int(e.get("duration") or 0)
            res.append({"id": e["id"], "title": e.get("title") or e["id"],
                        "channel": e.get("channel") or e.get("uploader") or "",
                        "dur": f"{d // 60}:{d % 60:02d}" if d else ""})
    return res


def thumb(vid):
    """Обложка через homebox: старый браузер ТВ не тянет современный HTTPS."""
    d = os.path.join(CACHE, "thumbs")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, vid + ".jpg")
    if not os.path.exists(p):
        with urllib.request.urlopen(f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg", timeout=10) as r:
            data = r.read(512 * 1024)
        with open(p + ".tmp", "wb") as f:
            f.write(data)
        os.replace(p + ".tmp", p)
    return open(p, "rb").read()


# ---------------- HTTP ----------------

PAGE = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Пульт ТВ</title><style>
body{font:17px system-ui,sans-serif;margin:0;padding:16px;background:#111;color:#eee;max-width:560px}
input,button{font:inherit;border:0;border-radius:10px;padding:14px}
input{width:100%;box-sizing:border-box;margin:8px 0;background:#222;color:#eee}
button{background:#2d6cdf;color:#fff;margin:4px 4px 4px 0;min-width:64px}
.row{display:flex;flex-wrap:wrap}.s{background:#333}
#st{margin:12px 0;color:#9cf;white-space:pre-wrap}li{margin:8px 0}
a{color:#9cf}
</style></head><body>
<h2>Пульт LG</h2>
<form onsubmit="go(event)"><input id="u" placeholder="Ссылка на YouTube или другое видео" autocomplete="off">
<button>На ТВ (страница /tv)</button><button type="button" class="s" onclick="dl()">Через DLNA</button></form>
<div class="row">
<button class="s" onclick="c('pause')">⏸</button><button class="s" onclick="c('play')">▶</button>
<button class="s" onclick="c('stop')">⏹</button><button class="s" onclick="c('livestop')">⏹ /tv</button><button class="s" onclick="c('voldown')">🔉</button>
<button class="s" onclick="c('volup')">🔊</button></div>
<div id="st"></div><h3>Недавние</h3><ul id="lib"></ul>
<script>
async function j(u,o){const r=await fetch(u,o);return r.json()}
async function go(e){e.preventDefault();const u=document.getElementById('u').value.trim();
 if(!u)return;await j('/api/cast',{method:'POST',body:new URLSearchParams({url:u})});
 document.getElementById('u').value='';tick()}
async function dl(){const u=document.getElementById('u').value.trim();if(!u)return;
 await j('/api/cast',{method:'POST',body:new URLSearchParams({url:u,mode:'dlna'})});tick()}
async function c(a){const r=await j('/api/'+a,{method:'POST'});if(r.msg)show(r.msg)}
async function again(f){await j('/api/cast',{method:'POST',body:new URLSearchParams({file:f})});tick()}
function show(t){document.getElementById('st').textContent=t}
async function tick(){const s=await j('/api/state');
 show(s.status+(s.progress?' '+s.progress:'')+(s.title?'\\n'+s.title:'')+(s.error?'\\n'+s.error:''));
 const l=document.getElementById('lib');l.innerHTML='';
 for(const x of s.library){const li=document.createElement('li');const a=document.createElement('a');
  a.href='#';a.textContent=x.title;a.onclick=e=>{e.preventDefault();again(x.file)};li.append(a);l.append(li)}}
tick();setInterval(tick,2000);
</script></body></html>"""

SAFE = re.compile(r"^[0-9a-f]{12}\.mp4$")


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
        body = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head=False):
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            return self.send(200, PAGE, "text/html; charset=utf-8")
        if path == "/tv":
            return self.send(200, open(TV_PAGE, encoding="utf-8").read(), "text/html; charset=utf-8")
        if path == "/api/search":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("q", [""])[0].strip()
            if not q:
                return self.send(400, {"msg": "Пустой запрос"})
            try:
                res = search(q[:200])
                # Первые результаты разбираем заранее, по одному, чтобы OK стартовал за 2 с.
                top = ["https://www.youtube.com/watch?v=" + r["id"] for r in res[:PREFETCH_TOP]]
                threading.Thread(target=lambda: [prefetch(u) for u in top], daemon=True).start()
                return self.send(200, {"results": res})
            except Exception as e:
                return self.send(502, {"msg": str(e)})
        if path.startswith("/thumb/"):
            vid = path[7:]
            if not YT_ID.match(vid):
                return self.send(404, {"msg": "нет такого"})
            try:
                return self.send(200, thumb(vid), "image/jpeg")
            except OSError:
                return self.send(404, {"msg": "нет обложки"})
        if path == "/api/state":
            with lock:
                s = dict(state)
            s["library"] = [{"file": x["file"], "title": x["title"]} for x in library()]
            return self.send(200, s)
        if path.startswith("/hls/"):
            parts = path[5:].split("/")
            if len(parts) == 2 and SID.match(parts[0]) and HLS_FILE.match(parts[1]):
                p = os.path.join(CACHE, "hls", parts[0], parts[1])
                if os.path.exists(p):
                    ct = "application/vnd.apple.mpegurl" if p.endswith("m3u8") else "video/mp2t"
                    return self.send(200, open(p, "rb").read(), ct)
            return self.send(404, {"msg": "нет такого"})
        if path.startswith("/media/"):
            return self.media(urllib.parse.unquote(path[7:]), head)
        self.send(404, {"msg": "нет такого"})

    def media(self, name, head):
        if not SAFE.match(name):
            return self.send(404, {"msg": "нет такого"})
        p = os.path.join(CACHE, name)
        try:
            size = os.path.getsize(p)
        except OSError:
            return self.send(404, {"msg": "нет такого"})
        start, end = 0, size - 1
        rng = self.headers.get("Range", "")
        m = re.match(r"bytes=(\d*)-(\d*)", rng)
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("transferMode.dlna.org", "Streaming")
        self.send_header("contentFeatures.dlna.org", DLNA_FEATURES)
        self.end_headers()
        if head:
            return
        with open(p, "rb") as f:
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass  # ТВ сам рвёт соединение при перемотке

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        n = int(self.headers.get("Content-Length") or 0)
        form = urllib.parse.parse_qs(self.rfile.read(min(n, 8192)).decode("utf-8", "replace"))
        try:
            if path == "/api/cast":
                url = form.get("url", [""])[0].strip()
                file = form.get("file", [""])[0].strip()
                mode = form.get("mode", ["live"])[0]
                push = mode != "local"
                vid = form.get("yt", [""])[0].strip()
                if YT_ID.match(vid):
                    url = "https://www.youtube.com/watch?v=" + vid
                if url:
                    if not re.match(r"^https?://", url, re.I):
                        return self.send(400, {"msg": "Нужна ссылка http(s)://"})
                    ok = start_job(url=url, push=push, live=(mode == "live"))
                elif SAFE.match(file) and os.path.exists(os.path.join(CACHE, file)):
                    ok = start_job(file=file, push=push)
                else:
                    return self.send(400, {"msg": "Нечего включать"})
                return self.send(200 if ok else 409,
                                 {"msg": "Принято" if ok else "Подожди, уже качаю"})
            if path == "/api/browser":
                url = form.get("url", [""])[0].strip()
                if url and not re.match(r"^https?://", url, re.I):
                    url = "https://" + url
                if browser.running():
                    if url:
                        browser.navigate(url)
                    _last_key[0] = time.time()
                    with lock:
                        state.update(status="Браузер", stream=f"/hls/{BROWSER_SID}/index.m3u8")
                        state["seq"] += 1
                    return self.send(200, {"msg": "ОК"})
                threading.Thread(target=browser_job, args=(url,), daemon=True).start()
                return self.send(200, {"msg": "Запускаю браузер"})
            if path == "/api/key":
                _last_key[0] = time.time()
                browser.key(form.get("k", [""])[0])
                return self.send(200, {"msg": "ОК"})
            if path == "/api/type":
                _last_key[0] = time.time()
                browser.type_text(form.get("text", [""])[0])
                return self.send(200, {"msg": "ОК"})
            if path == "/api/prefetch":
                vid = form.get("yt", [""])[0].strip()
                if YT_ID.match(vid):
                    threading.Thread(target=prefetch, args=("https://www.youtube.com/watch?v=" + vid,),
                                     daemon=True).start()
                return self.send(200, {"msg": "ОК"})
            if path == "/api/livestop":
                if browser.running():
                    browser.stop()
                stop_stream()
                set_state(status="Остановлено", stream="")
                return self.send(200, {"msg": "ОК"})
            if path in ("/api/play", "/api/pause", "/api/stop"):
                act = path[5:].capitalize()
                args = {"InstanceID": 0}
                if act == "Play":
                    args["Speed"] = 1
                with_tv(lambda tv: tv.call(AVT, act, **args))
                if act == "Stop":
                    set_state(status="Остановлено")
                return self.send(200, {"msg": "ОК"})
            if path in ("/api/volup", "/api/voldown"):
                v = with_tv(lambda tv: tv.volume(5 if path.endswith("up") else -5))
                return self.send(200, {"msg": f"Громкость {v}"})
        except Exception as e:
            return self.send(502, {"msg": f"ТВ не ответил: {e}"})
        self.send(404, {"msg": "нет такого"})


def main():
    os.makedirs(CACHE, exist_ok=True)
    threading.Thread(target=idle_watch, daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
    log(f"tvcast слушает :{PORT}, кэш {CACHE}")
    srv.serve_forever()


if __name__ == "__main__":
    main()
