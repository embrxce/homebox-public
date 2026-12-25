#!/usr/bin/env python3
"""Push a media URL to a DLNA MediaRenderer (e.g. the old LG NetCast TV) and report what it does.

usage: dlna-push-test.py <media-url> [mime] [--tv 192.168.1.30] [--nometa] [--wait 6] [--stop]
Finds the renderer via SSDP (AVTransport), reads controlURL from its description, then
SetAVTransportURI -> Play -> GetTransportInfo / GetPositionInfo.
"""
import socket, sys, time, re, argparse, urllib.request, urllib.parse
from xml.sax.saxutils import escape

AVT = "urn:schemas-upnp-org:service:AVTransport:1"

def ssdp(st, wait=3, want_ip=None):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2); s.settimeout(1)
    msg = f'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: {st}\r\n\r\n'.encode()
    for _ in range(3): s.sendto(msg, ("239.255.255.250", 1900)); time.sleep(0.2)
    end, found = time.time() + wait, {}
    while time.time() < end:
        try: data, (ip, _) = s.recvfrom(4096)
        except socket.timeout: continue
        loc = re.search(rb"(?im)^location:\s*(\S+)", data)
        if loc and (want_ip is None or ip == want_ip): found[ip] = loc.group(1).decode()
    return found

def control_url(desc_url):
    x = urllib.request.urlopen(desc_url, timeout=5).read().decode("utf-8", "replace")
    for svc in re.findall(r"<service>(.*?)</service>", x, re.S):
        if AVT in svc:
            c = re.search(r"<controlURL>(.*?)</controlURL>", svc).group(1).strip()
            return urllib.parse.urljoin(desc_url, c), re.search(r"<friendlyName>(.*?)</friendlyName>", x).group(1)
    raise SystemExit("no AVTransport in description")

def soap(url, action, args):
    body = "".join(f"<{k}>{v}</{k}>" for k, v in args)
    env = ('<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
           's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
           f'<u:{action} xmlns:u="{AVT}">{body}</u:{action}></s:Body></s:Envelope>').encode()
    r = urllib.request.Request(url, data=env, method="POST", headers={
        "Content-Type": 'text/xml; charset="utf-8"', "SOAPACTION": f'"{AVT}#{action}"'})
    try:
        with urllib.request.urlopen(r, timeout=10) as x: return x.status, x.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        t = e.read().decode("utf-8", "replace")
        code = re.search(r"<errorCode>(\d+)</errorCode>", t); desc = re.search(r"<errorDescription>(.*?)</errorDescription>", t)
        return e.code, f"UPnP error {code.group(1) if code else '?'} {desc.group(1) if desc else ''}".strip()

def tag(x, t):
    m = re.search(f"<{t}>(.*?)</{t}>", x, re.S); return m.group(1) if m else None

def didl(url, mime):
    cls = "object.item.imageItem.photo" if mime.startswith("image") else "object.item.videoItem"
    flags = "DLNA.ORG_OP=01;DLNA.ORG_FLAGS=01700000000000000000000000000000" if not mime.startswith("image") else "DLNA.ORG_FLAGS=00900000000000000000000000000000"
    return escape('<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:dc="http://purl.org/dc/elements/1.1/" '
                  'xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/"><item id="1" parentID="0" restricted="1">'
                  f'<dc:title>homebox test</dc:title><upnp:class>{cls}</upnp:class>'
                  f'<res protocolInfo="http-get:*:{mime}:{flags}">{escape(url)}</res></item></DIDL-Lite>')

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("url"); ap.add_argument("mime", nargs="?", default="video/mp4")
    ap.add_argument("--tv", default="192.168.1.30"); ap.add_argument("--nometa", action="store_true")
    ap.add_argument("--wait", type=float, default=6); ap.add_argument("--stop", action="store_true")
    a = ap.parse_args()
    loc = ssdp(AVT, want_ip=a.tv).get(a.tv) or ssdp("ssdp:all", want_ip=a.tv).get(a.tv)
    if not loc: raise SystemExit(f"{a.tv}: no SSDP answer (TV off?)")
    ctl, name = control_url(loc); print("renderer:", name, "| description:", loc, "| control:", ctl)
    if a.stop: print("Stop", soap(ctl, "Stop", [("InstanceID", 0)])[0]); sys.exit()
    soap(ctl, "Stop", [("InstanceID", 0)])
    meta = "" if a.nometa else didl(a.url, a.mime)
    ok = lambda r: (r[0], r[1] if r[0] != 200 else "OK")
    print("SetAVTransportURI", ok(soap(ctl, "SetAVTransportURI", [("InstanceID", 0), ("CurrentURI", escape(a.url)), ("CurrentURIMetaData", meta)])))
    print("Play", ok(soap(ctl, "Play", [("InstanceID", 0), ("Speed", 1)])))
    for i in range(2):
        time.sleep(a.wait / 2)
        s, t = soap(ctl, "GetTransportInfo", [("InstanceID", 0)]); s2, p = soap(ctl, "GetPositionInfo", [("InstanceID", 0)])
        print(f"t+{(i+1)*a.wait/2:.0f}s state={tag(t,'CurrentTransportState')} status={tag(t,'CurrentTransportStatus')} "
              f"pos={tag(p,'RelTime')} dur={tag(p,'TrackDuration')} uri={tag(p,'TrackURI')}")
