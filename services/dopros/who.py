"""Кто стоит за адресом и зачем вещи к нему ходят. Таблица короткая и ручная: только то, что можно назвать уверенно.

Чего в таблице нет, то честно «не опознан». Блокировка по спискам AdGuard считается отдельно, в dopros.py.
"""
KINDS = {
    "ads": "реклама", "spy": "сбор данных", "err": "отчёты о сбоях", "maker": "служба изготовителя", "push": "уведомления", "time": "сверка часов",
    "net": "проверка интернета", "video": "видео и музыка", "social": "общение", "files": "хранилище файлов", "work": "обычная работа", "?": "не опознан",
}
BAD = {"ads", "spy"}

TABLE = """
ads Google: doubleclick.net googlesyndication.com googleadservices.com googletagservices.com admob.com adservice.google.com
spy Google: google-analytics.com app-measurement.com googletagmanager.com firebaselogging-pa.googleapis.com firebaselogging.googleapis.com
err Google: crashlytics.com firebasecrashlytics.googleapis.com crashlyticsreports-pa.googleapis.com
push Google: mtalk.google.com fcm.googleapis.com
time Google: time.google.com time.android.com
net Google: connectivitycheck.gstatic.com connectivitycheck.android.com clients3.google.com
video Google: youtube.com googlevideo.com ytimg.com youtubei.googleapis.com youtu.be
work Google: google.com googleapis.com gstatic.com googleusercontent.com gvt1.com gvt2.com ggpht.com android.com
ads LG: lgsmartad.com
maker LG: lgtvsdp.com lgappstv.com lgtvcommon.com lge.com lgtviot.com lgthinq.com
spy Xiaomi: tracking.miui.com data.mistat.xiaomi.com data.mistat.intl.xiaomi.com
ads Xiaomi: ad.xiaomi.com ad.intl.xiaomi.com
maker Xiaomi: xiaomi.com miui.com mi.com
maker Vivo: vivo.com vivo.com.cn vivoglobal.com
maker Samsung: samsung.com samsungcloud.com samsungcloudsolution.com samsungcloudsolution.net
ads Samsung: samsungads.com
maker Apple: apple.com icloud.com mzstatic.com aaplimg.com
time Apple: time.apple.com
spy Amazon: device-metrics-us.amazon.com device-metrics-us-2.amazon.com
files Amazon: amazonaws.com cloudfront.net
work Amazon: amazon.com
spy Microsoft: events.data.microsoft.com vortex.data.microsoft.com telemetry.microsoft.com
time Microsoft: time.windows.com
net Microsoft: msftconnecttest.com msftncsi.com
work Microsoft: microsoft.com windowsupdate.com live.com office.com msn.com bing.com
ads Яндекс: an.yandex.ru adfox.ru
spy Яндекс: mc.yandex.ru mc.yandex.com appmetrica.yandex.net appmetrica.yandex.com
work Яндекс: yandex.ru yandex.net yandex.com yandex.uz ya.ru yastatic.net
social Meta: facebook.com facebook.net fbcdn.net instagram.com cdninstagram.com whatsapp.net whatsapp.com
social Telegram: telegram.org t.me telegram.me
social ByteDance: tiktok.com tiktokv.com tiktokcdn.com byteoversea.com ibytedtos.com
social VK: vk.com userapi.com vk.ru
social Discord: discord.com discord.gg discordapp.com discordapp.net
ads Unity: unityads.unity3d.com
ads AppLovin: applovin.com applvn.com
ads Vungle: vungle.com
ads ironSource: supersonicads.com ironsrc.com
ads InMobi: inmobi.com
ads Criteo: criteo.com criteo.net
ads Taboola: taboola.com
ads Outbrain: outbrain.com
ads PubMatic: pubmatic.com
ads Magnite: rubiconproject.com
ads Xandr: adnxs.com
spy Comscore: scorecardresearch.com
spy AppsFlyer: appsflyer.com appsflyersdk.com
spy Adjust: adjust.com adjust.io
spy Branch: branch.io app.link
spy Amplitude: amplitude.com
spy Mixpanel: mixpanel.com
spy Segment: segment.io segment.com
spy Hotjar: hotjar.com
err Sentry: sentry.io
err Bugsnag: bugsnag.com
video Netflix: netflix.com nflxvideo.net nflximg.net nflxso.net
video Spotify: spotify.com scdn.co
video Twitch: twitch.tv ttvnw.net jtvnw.net
work Riot Games: riotgames.com pvp.net
work Valve: steampowered.com steamcommunity.com steamstatic.com steamserver.net
files Cloudflare: cloudflare.com cloudflare.net
files Akamai: akamai.net akamaiedge.net akamaihd.net akadns.net
files Fastly: fastly.net
time «общие часы интернета»: pool.ntp.org ntp.org
work Tailscale: tailscale.com tailscale.io
"""
KNOWN = {}
for _line in TABLE.strip().splitlines():
    _head, _hosts = _line.split(": ")
    _kind, _owner = _head.split(" ", 1)
    for _host in _hosts.split():
        KNOWN[_host] = (_owner, _kind)

SECOND = {"co", "com", "net", "org", "gov", "edu", "ac"}        # co.uk, com.cn


def who(host):
    """(владелец, вид) по самому длинному известному окончанию адреса."""
    parts = host.split(".")
    for i in range(len(parts) - 1):
        if hit := KNOWN.get(".".join(parts[i:])):
            return hit
    return "", "?"


def base(host):
    """Адрес сайта без поддоменов: tv.shop.example.com -> example.com."""
    parts = host.split(".")
    n = 3 if len(parts) > 2 and len(parts[-1]) == 2 and parts[-2] in SECOND else 2
    return ".".join(parts[-n:])
