"""Checks of the gateway without Telegram: a fake upstream and the full OAuth path. Run: python test_gateway.py"""

import asyncio
import base64
import hashlib
import json
import tempfile
import time
from urllib.parse import parse_qs, urlparse

import httpx
import gateway as g

CLAUDE = {"x-forwarded-for": "160.79.104.10"}
REG = {"redirect_uris": [g.CALLBACK], "token_endpoint_auth_method": "none",
       "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"], "client_name": "Claude"}
PING = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
bad = 0


def ok(name, got, want):
    global bad
    good = got == want
    bad += not good
    print("ok  " if good else "FAIL", name, "" if good else f": got {got!r}, expected {want!r}")


async def run(tmp):
    seen = []

    async def upstream(reader, writer):
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        fields = dict(line.lower().split(": ", 1) for line in head.split("\r\n")[1:] if line)
        body = await reader.readexactly(int(fields.get("content-length", 0)))
        seen.append((fields, body))
        writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\nmcp-session-id: s1\r\nx-secret: 1\r\n"
                     b"content-length: 2\r\nconnection: close\r\n\r\n{}")
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(upstream, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    env = {"TGMCP_HOST": "tg.example.ts.net", "STATE_DIRECTORY": tmp, "TGMCP_UPSTREAM": f"http://127.0.0.1:{port}/mcp",
           "TELEGRAM_MCP_HTTP_TOKEN": "u" * 40, "TGMCP_PASSWORD_HASH": g.hash_password("right")}

    def clients():
        public, private = g.build(env)
        return (httpx.AsyncClient(transport=httpx.ASGITransport(public), base_url="https://tg.example.ts.net", headers=CLAUDE),
                httpx.AsyncClient(transport=httpx.ASGITransport(private), base_url="https://tg.example.ts.net:8443"))

    pub, prv = clients()
    meta = "/.well-known/oauth-authorization-server"
    ok("stranger sees nothing", (await pub.get(meta, headers={"x-forwarded-for": "8.8.8.8"})).status_code, 404)
    ok("no address, no answer", (await httpx.AsyncClient(transport=pub._transport, base_url="https://x").get(meta)).status_code, 404)
    ok("two addresses are refused", (await pub.get(meta, headers={"x-forwarded-for": "160.79.104.10, 8.8.8.8"})).status_code, 404)
    doc = (await pub.get(meta)).json()
    ok("login is on the private port", doc["authorization_endpoint"], "https://tg.example.ts.net:8443/authorize")
    ok("login is not on the public port", (await pub.get("/authorize")).status_code, 404)
    ok("mcp is not on the private port", (await prv.post("/mcp", json=PING)).status_code, 404)
    r = await pub.post("/mcp", json=PING)
    ok("no token is refused", r.status_code, 401)
    ok("401 points at the metadata", "oauth-protected-resource/mcp" in r.headers["www-authenticate"], True)
    ok("resource matches the URL", (await pub.get("/.well-known/oauth-protected-resource/mcp")).json()["resource"], "https://tg.example.ts.net/mcp")
    r = await pub.post("/register", json=REG | {"redirect_uris": ["https://evil.example/cb"]})
    ok("foreign callback is refused", r.status_code, 400)
    ok("broken registration", (await pub.post("/register", content=b"{")).status_code, 400)
    ok("large registration", (await pub.post("/register", content=b"x" * 20000)).status_code, 413)
    cid = (await pub.post("/register", json=REG)).json()["client_id"]

    verifier = "v" * 50
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    query = {"client_id": cid, "redirect_uri": g.CALLBACK, "response_type": "code", "code_challenge": challenge,
             "code_challenge_method": "S256", "state": "st", "scope": "telegram", "resource": "https://tg.example.ts.net/mcp"}

    async def ticket():
        r = await prv.get("/authorize", params=query)
        return parse_qs(urlparse(r.headers["location"]).query)["t"][0]

    t = await ticket()
    ok("login page opens", (await prv.get("/login", params={"t": t})).status_code, 200)
    ok("wrong password", (await prv.post("/login", data={"t": t, "password": "no"})).status_code, 403)
    r = await prv.post("/login", data={"t": t, "password": "right"})
    back = parse_qs(urlparse(r.headers["location"]).query)
    ok("goes back to Claude", (r.headers["location"].split("?")[0], back["state"]), (g.CALLBACK, ["st"]))
    ok("login link works once", (await prv.post("/login", data={"t": t, "password": "right"})).status_code, 400)

    form = {"grant_type": "authorization_code", "code": back["code"][0], "redirect_uri": g.CALLBACK, "client_id": cid}
    ok("wrong PKCE", (await pub.post("/token", data=form | {"code_verifier": "x" * 50})).status_code, 400)
    first = (await pub.post("/token", data=form | {"code_verifier": verifier})).json()
    ok("code works once", (await pub.post("/token", data=form | {"code_verifier": verifier})).json()["error"], "invalid_grant")

    auth = {"authorization": "Bearer " + first["access_token"], "cookie": "a=b"}
    r = await pub.post("/mcp", json=PING, headers=auth)
    ok("allowed call passes", (r.status_code, r.text, r.headers.get("mcp-session-id")), (200, "{}", "s1"))
    ok("unknown answer headers are dropped", "x-secret" in r.headers, False)
    ok("upstream gets its own token", seen[-1][0]["authorization"], "bearer " + "u" * 40)
    ok("other headers are dropped", {"cookie", "x-forwarded-for"} & set(seen[-1][0]), set())
    count = len(seen)
    for method in ("events/subscribe", "resources/read", "completion/complete", None):
        r = await pub.post("/mcp", json=PING | {"method": method}, headers=auth)
        ok(f"method {method} is refused", r.json()["error"]["code"], -32601)
    ok("batch is refused", (await pub.post("/mcp", json=[PING], headers=auth)).status_code, 400)
    ok("large body is refused", (await pub.post("/mcp", content=b"x" * (g.MAX_BODY + 1), headers=auth)).status_code, 413)
    ok("refused calls did not reach Telegram", len(seen), count)
    ok("stranger with a token", (await pub.post("/mcp", json=PING, headers=auth | {"x-forwarded-for": "8.8.8.8"})).status_code, 404)

    refresh = {"grant_type": "refresh_token", "refresh_token": first["refresh_token"], "client_id": cid}
    second = (await pub.post("/token", data=refresh)).json()
    ok("refresh rotates", second["refresh_token"] != first["refresh_token"], True)
    ok("refresh from another client", (await pub.post("/token", data=refresh | {"client_id": "x"})).status_code, 401)

    text = open(f"{tmp}/oauth.json").read()
    ok("no tokens in the file", any(x in text for x in (first["access_token"], second["refresh_token"])), False)
    pub, prv = clients()
    auth = {"authorization": "Bearer " + second["access_token"]}
    ok("login survives a restart", (await pub.post("/mcp", json=PING, headers=auth)).status_code, 200)

    state = json.loads(text)
    for kind in ("access", "refresh"):
        for item in state[kind].values():
            item["expires_at"] = int(time.time()) - 1
    open(f"{tmp}/oauth.json", "w").write(json.dumps(state))
    pub, prv = clients()
    ok("expired access", (await pub.post("/mcp", json=PING, headers=auth)).status_code, 401)
    ok("expired refresh", (await pub.post("/token", data=refresh | {"refresh_token": second["refresh_token"]})).json()["error"], "invalid_grant")

    for _ in range(30):
        last = await pub.post("/register", json=REG)
    ok("registrations are bounded", (last.status_code, len(json.load(open(f"{tmp}/oauth.json"))["clients"])), (201, g.MAX_CLIENTS))
    query["client_id"] = last.json()["client_id"]
    t = await ticket()
    codes = [(await prv.post("/login", data={"t": t, "password": "no"})).status_code for _ in range(5)]
    ok("five wrong passwords", codes, [403] * 5)
    ok("then even the right one waits", (await prv.post("/login", data={"t": t, "password": "right"})).status_code, 429)
    server.close()


with tempfile.TemporaryDirectory() as d:
    asyncio.run(run(d))
raise SystemExit(bool(bad))
