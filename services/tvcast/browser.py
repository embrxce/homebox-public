"""Удалённый браузер для старого ТВ.

На homebox в виртуальном экране (Xvfb) работает настоящий Chromium. ffmpeg
снимает экран и звук и отдаёт их телевизору как HLS (H.264 + AAC, кодирование
на встроенной графике через VAAPI, если она доступна). Кнопки пульта
приходят по HTTP и превращаются в нажатия клавиш через xdotool.

Задержка картинки: 2–5 с (браузер ТВ буферизует HLS). Для просмотра видео
это незаметно, для кликов по меню ощущается.
"""
import os
import shutil
import subprocess
import time
import urllib.parse
import urllib.request

DISPLAY = os.environ.get("TVCAST_DISPLAY", ":99")
W, H = os.environ.get("TVCAST_BROWSER_SIZE", "1280x720").split("x")
FPS = os.environ.get("TVCAST_BROWSER_FPS", "25")
BITRATE = os.environ.get("TVCAST_BROWSER_BITRATE", "3M")  # только для libx264
QP = os.environ.get("TVCAST_BROWSER_QP", "26")  # iHD на N4120 умеет в h264_vaapi только CQP
CDP = int(os.environ.get("TVCAST_CDP_PORT", "9222"))
HOME = os.environ.get("TVCAST_BROWSER_HOME", "https://www.youtube.com/tv")
# С ТВ-строкой браузера YouTube отдаёт интерфейс для пульта (youtube.com/tv).
UA = os.environ.get("TVCAST_BROWSER_UA",
                    "Mozilla/5.0 (SMART-TV; Linux; Tizen 6.0) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0.0.0 TV Safari/537.36")
CHROME = os.environ.get("TVCAST_CHROME", shutil.which("chromium") or shutil.which("chromium-browser")
                        or shutil.which("google-chrome") or "chromium")
VAAPI = os.environ.get("TVCAST_VAAPI", "/dev/dri/renderD128")
SINK = "tvcast"

KEYS = {"left": "Left", "right": "Right", "up": "Up", "down": "Down", "ok": "Return",
        "back": "Escape", "backspace": "BackSpace", "tab": "Tab", "space": "space",
        "pgup": "Prior", "pgdn": "Next", "f": "f", "k": "k"}

_procs = {}


def _env():
    e = dict(os.environ, DISPLAY=DISPLAY, PULSE_SINK=SINK)
    return e


def _alive(name):
    p = _procs.get(name)
    return p is not None and p.poll() is None


def _run(name, cmd, **kw):
    if not _alive(name):
        _procs[name] = subprocess.Popen(cmd, env=_env(), stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, **kw)


def _audio():
    """Виртуальная колонка: Chromium играет в неё, ffmpeg записывает её .monitor.
    Возвращает аргументы входа ffmpeg для звука (тишина, если PulseAudio нет)."""
    if not shutil.which("pactl"):
        return ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    if subprocess.run(["pactl", "info"], capture_output=True).returncode != 0:
        subprocess.run(["pulseaudio", "--start", "--exit-idle-time=-1"], capture_output=True)
    sinks = subprocess.run(["pactl", "list", "short", "sinks"], capture_output=True, text=True).stdout
    if SINK not in sinks:
        subprocess.run(["pactl", "load-module", "module-null-sink", f"sink_name={SINK}"],
                       capture_output=True)
    return ["-f", "pulse", "-i", f"{SINK}.monitor"]


def start(hls_dir, url=None):
    """Запускает Xvfb, Chromium и захват. Возвращает путь к плейлисту."""
    _run("xvfb", ["Xvfb", DISPLAY, "-screen", "0", f"{W}x{H}x24", "-nolisten", "tcp"])
    time.sleep(0.5)
    audio_in = _audio()
    profile = os.path.join(os.path.dirname(hls_dir.rstrip("/")), "..", "chrome")
    _run("chrome", [CHROME, "--kiosk", "--no-first-run", "--no-default-browser-check",
                    "--disable-translate", "--noerrdialogs", "--disable-infobars",
                    f"--user-agent={UA}", f"--window-size={W},{H}", "--window-position=0,0",
                    "--autoplay-policy=no-user-gesture-required",
                    f"--remote-debugging-port={CDP}", "--remote-debugging-address=127.0.0.1",
                    f"--user-data-dir={os.path.abspath(profile)}"]
         + os.environ.get("TVCAST_CHROME_ARGS", "").split() + [url or HOME])
    if url and _alive("chrome"):
        navigate(url)
    if not _alive("ffmpeg"):
        shutil.rmtree(hls_dir, ignore_errors=True)
        os.makedirs(hls_dir, exist_ok=True)
        if not os.path.exists(VAAPI) and os.environ.get("TVCAST_ALLOW_SW") != "1":
            raise RuntimeError("Нет аппаратного кодировщика (VAAPI), а программный Celeron не потянет")
        if os.path.exists(VAAPI):
            venc = ["-vaapi_device", VAAPI, "-vf", "format=nv12,hwupload",
                    "-c:v", "h264_vaapi", "-profile:v", "main", "-level", "40",
                    "-rc_mode", "CQP", "-qp", QP]
        else:
            venc = ["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
                    "-profile:v", "main", "-level", "4.0", "-pix_fmt", "yuv420p",
                    "-b:v", BITRATE, "-maxrate", BITRATE, "-bufsize", BITRATE]
        cmd = (["ffmpeg", "-loglevel", "error",
                "-f", "x11grab", "-draw_mouse", "0", "-framerate", FPS, "-video_size", f"{W}x{H}",
                "-i", DISPLAY] + audio_in + venc +
               ["-g", FPS,
                "-c:a", "aac", "-b:a", "128k", "-ac", "2",
                "-f", "hls", "-hls_time", "1", "-hls_list_size", "6",
                "-hls_flags", "delete_segments+omit_endlist",
                "-hls_segment_filename", os.path.join(hls_dir, "s%05d.ts"),
                os.path.join(hls_dir, "index.m3u8")])
        _run("ffmpeg", cmd)
    playlist = os.path.join(hls_dir, "index.m3u8")
    end = time.time() + 20
    while time.time() < end:
        if os.path.exists(playlist) and open(playlist).read().count("#EXTINF") >= 2:
            return playlist
        if not _alive("ffmpeg"):
            raise RuntimeError("Захват экрана не запустился (ffmpeg)")
        time.sleep(0.3)
    raise RuntimeError("Браузер не показал картинку за 20 секунд")


def stop():
    for name in ("ffmpeg", "chrome", "xvfb"):
        p = _procs.pop(name, None)
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()


def running():
    return _alive("ffmpeg") and _alive("chrome")


def navigate(url):
    """Открывает адрес в текущей вкладке через DevTools HTTP-эндпоинт."""
    base = f"http://127.0.0.1:{CDP}/json"
    for _ in range(100):  # первый запуск с пустым профилем Chrome идёт 15+ с
        try:
            tabs = [t for t in __import__("json").load(urllib.request.urlopen(base, timeout=3))
                    if t.get("type") == "page"]
            break
        except OSError:
            time.sleep(0.3)
    else:
        raise RuntimeError("Chromium не отвечает")
    req = urllib.request.Request(f"{base}/new?{urllib.parse.quote(url, safe=':/?&=%#')}", method="PUT")
    urllib.request.urlopen(req, timeout=15).read()
    for t in tabs:  # одна вкладка: старые закрываем
        try:
            urllib.request.urlopen(f"{base}/close/{t['id']}", timeout=2).read()
        except OSError:
            pass


def key(name):
    k = KEYS.get(name)
    if not k:
        raise ValueError("нет такой кнопки")
    subprocess.run(["xdotool", "key", "--clearmodifiers", k], env=_env(), timeout=5)


def type_text(text):
    subprocess.run(["xdotool", "type", "--delay", "20", "--", text[:500]], env=_env(), timeout=30)
