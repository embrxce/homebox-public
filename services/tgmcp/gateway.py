"""homebox tgmcp gateway: the only part of the Telegram connector that the internet can reach.

Claude calls connectors from Anthropic's cloud, so the MCP endpoint needs a public HTTPS address.
Tailscale Funnel on a separate node brings requests here. The gateway has two listeners:

  public  (Funnel, port 443)          metadata, client registration, tokens and /mcp.
                                      Answers only to Anthropic's published address range.
  private (Tailscale only, port 8443) the login page. It is never published.

/mcp needs an OAuth token issued after the owner typed the password on the private page. Only a
short list of MCP methods goes on to the Telegram server, which listens on 127.0.0.1.
The OAuth protocol itself (PKCE, client authentication) is handled by the official MCP SDK.
"""

import asyncio
import hashlib
import hmac
import html
import ipaddress
import json
import logging
import os
import secrets
import sys
import time
from pathlib import Path

import httpx
import uvicorn
from mcp.server.auth.handlers.authorize import AuthorizationHandler
from mcp.server.auth.handlers.register import RegistrationHandler
from mcp.server.auth.handlers.token import TokenHandler
from mcp.server.auth.middleware.client_auth import ClientAuthenticator
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    RefreshToken,
    RegistrationError,
    TokenError,
    construct_redirect_uri,
)
from mcp.server.auth.settings import ClientRegistrationOptions
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.applications import Starlette
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.routing import Route

log = logging.getLogger("tgmcp")

ANTHROPIC = ipaddress.ip_network("160.79.104.0/21")  # platform.claude.com/docs/en/api/ip-addresses
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
SCOPE = "telegram"
ACCESS_TTL = 3600
REFRESH_TTL = 60 * 86400
REFRESH_GRACE = 120  # Claude may repeat a refresh whose answer got lost
CODE_TTL = 120
LOGIN_TTL = 600
MAX_FAILS, FAIL_WINDOW = 5, 900
MAX_CLIENTS, MAX_PENDING = 20, 50
MAX_BODY = 1024 * 1024
METHODS = {"initialize", "ping", "tools/list", "tools/call"}  # and notifications/*
PASS_UP = ("accept", "content-type", "mcp-session-id", "mcp-protocol-version", "last-event-id", "mcp-method", "mcp-name")
PASS_DOWN = ("content-type", "mcp-session-id", "mcp-protocol-version", "cache-control")


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"scrypt:{salt.hex()}:{key.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt = bytes.fromhex(stored.split(":")[1])
    return hmac.compare_digest(hash_password(password, salt), stored)


class Provider:
    """OAuth storage. Tokens are kept as hashes, so a copy of the file gives no access."""

    def __init__(self, path: Path, login_url: str, resource: str):
        self.path, self.login_url, self.resource = path, login_url, resource
        self.pending: dict = {}
        self.codes: dict[str, AuthorizationCode] = {}
        self.state: dict = {"clients": {}, "access": {}, "refresh": {}}
        if path.exists():
            self.state = json.loads(path.read_text())

    def save(self) -> None:
        now = time.time()
        for kind in ("access", "refresh"):
            self.state[kind] = {k: v for k, v in self.state[kind].items() if v["expires_at"] > now}
        tmp = self.path.with_suffix(".tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(self.state, f)
        tmp.replace(self.path)

    async def get_client(self, client_id: str):
        found = self.state["clients"].get(client_id)
        return OAuthClientInformationFull.model_validate(found) if found else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        if [str(u) for u in client_info.redirect_uris or []] != [CALLBACK]:
            raise RegistrationError("invalid_redirect_uri", "only claude.ai may connect")
        clients = self.state["clients"]
        used = {v["client_id"] for v in self.state["refresh"].values()}
        used |= {p["client"].client_id for p in self.pending.values()}
        while len(clients) >= MAX_CLIENTS:  # anyone on Claude can register, so forget unused ones first
            idle = next((c for c in clients if c not in used), None)
            if idle is None:
                raise RegistrationError("invalid_client_metadata", "too many clients")
            del clients[idle]
        clients[client_info.client_id] = client_info.model_dump(mode="json", exclude_none=True)
        self.save()

    async def authorize(self, client, params) -> str:
        now = time.time()
        self.pending = {k: v for k, v in self.pending.items() if v["until"] > now}
        while len(self.pending) >= MAX_PENDING:
            del self.pending[next(iter(self.pending))]
        ticket = secrets.token_urlsafe(32)
        self.pending[ticket] = {"client": client, "params": params, "until": now + LOGIN_TTL}
        return f"{self.login_url}?t={ticket}"

    def get_pending(self, ticket: str):
        found = self.pending.get(ticket)
        return found if found and found["until"] > time.time() else None

    def approve(self, ticket: str) -> str:
        found = self.pending.pop(ticket)
        params = found["params"]
        code = secrets.token_urlsafe(32)
        self.codes[code] = AuthorizationCode(
            code=code,
            scopes=[SCOPE],
            expires_at=time.time() + CODE_TTL,
            client_id=found["client"].client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=self.resource,
        )
        return construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(self, client, authorization_code: str):
        return self.codes.get(authorization_code)

    def issue(self, client_id: str) -> OAuthToken:
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = int(time.time())
        self.state["access"][digest(access)] = {"client_id": client_id, "expires_at": now + ACCESS_TTL}
        self.state["refresh"][digest(refresh)] = {"client_id": client_id, "expires_at": now + REFRESH_TTL}
        self.save()
        return OAuthToken(access_token=access, refresh_token=refresh, expires_in=ACCESS_TTL, scope=SCOPE)

    async def exchange_authorization_code(self, client, authorization_code) -> OAuthToken:
        if self.codes.pop(authorization_code.code, None) is None:
            raise TokenError("invalid_grant", "authorization code was already used")
        return self.issue(client.client_id)

    async def load_refresh_token(self, client, refresh_token: str):
        found = self.state["refresh"].get(digest(refresh_token))
        if not found or found["expires_at"] <= time.time():
            return None
        return RefreshToken(token=refresh_token, client_id=found["client_id"], scopes=[SCOPE], expires_at=found["expires_at"])

    async def exchange_refresh_token(self, client, refresh_token, scopes) -> OAuthToken:
        old = self.state["refresh"][digest(refresh_token.token)]
        old["expires_at"] = min(old["expires_at"], int(time.time()) + REFRESH_GRACE)
        return self.issue(client.client_id)

    async def load_access_token(self, token: str):
        found = self.state["access"].get(digest(token))
        if not found or found["expires_at"] <= time.time():
            return None
        return AccessToken(token=token, client_id=found["client_id"], scopes=[SCOPE], expires_at=found["expires_at"])


PAGE = """<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Вход в Telegram-коннектор</title><style>body{{font:17px/1.5 system-ui;max-width:26rem;margin:12vh auto;padding:0 1rem}}
input,button{{font:inherit;width:100%;box-sizing:border-box;padding:.6rem;margin:.4rem 0}}.e{{color:#b00020}}</style>
<h1>Telegram для Claude</h1><p>Доступ получит <b>{host}</b>. Он сможет читать твои чаты и писать от твоего имени.</p>
<p><b>Вводи пароль, только если сам прямо сейчас нажал «Connect» в Claude.</b> Если страницу открыла чужая ссылка, закрой её.</p>
<p class="e">{error}</p><form method="post"><input type="hidden" name="t" value="{ticket}">
<input type="password" name="password" autocomplete="current-password" autofocus required placeholder="Пароль коннектора">
<button>Разрешить</button></form></html>"""
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'",
}


def private_app(provider: Provider, password_hash: str) -> Starlette:
    fails: list[float] = []

    def page(ticket: str, error: str = "", status: int = 200) -> Response:
        body = PAGE.format(host="claude.ai", error=html.escape(error), ticket=html.escape(ticket))
        return HTMLResponse(body, status, HEADERS)

    async def login(request: Request) -> Response:
        data = await request.form() if request.method == "POST" else request.query_params
        ticket = str(data.get("t", ""))
        if not provider.get_pending(ticket):
            return HTMLResponse("Ссылка устарела. Нажми Connect в Claude ещё раз.", 400, HEADERS)
        if request.method == "GET":
            return page(ticket)
        now = time.time()
        fails[:] = [t for t in fails if t > now - FAIL_WINDOW]
        if len(fails) >= MAX_FAILS:
            return page(ticket, "Слишком много попыток. Подожди 15 минут.", 429)
        fails.append(now)  # counted before the slow check, so parallel guesses do not slip through
        if not await asyncio.to_thread(check_password, str(data.get("password", "")), password_hash):
            log.warning("login: wrong password")
            return page(ticket, "Неверный пароль.", 403)
        fails.clear()
        if not provider.get_pending(ticket):
            return HTMLResponse("Ссылка устарела. Нажми Connect в Claude ещё раз.", 400, HEADERS)
        log.info("login: access granted")
        return RedirectResponse(provider.approve(ticket), 302, HEADERS)

    return Starlette(routes=[
        Route("/authorize", AuthorizationHandler(provider).handle, methods=["GET", "POST"]),
        Route("/login", login, methods=["GET", "POST"]),
    ])


class OnlyAnthropic:
    """tailscaled sets X-Forwarded-For itself and drops the caller's own value."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            values = [v for k, v in scope["headers"] if k == b"x-forwarded-for"]
            try:
                (value,) = values
                allowed = ipaddress.ip_address(value.decode()) in ANTHROPIC
            except ValueError:
                allowed = False
            if not allowed:
                return await Response(status_code=404)(scope, receive, send)
        await self.app(scope, receive, send)


def public_app(provider: Provider, base: str, private: str, upstream: str, upstream_token: str) -> Starlette:
    client = httpx.AsyncClient(timeout=httpx.Timeout(10, read=180), trust_env=False)
    resource = f"{base}/mcp"
    challenge = {"WWW-Authenticate": f'Bearer resource_metadata="{base}/.well-known/oauth-protected-resource/mcp", scope="{SCOPE}"'}

    async def resource_metadata(_):
        return JSONResponse({
            "resource": resource,
            "authorization_servers": [base],
            "scopes_supported": [SCOPE],
            "bearer_methods_supported": ["header"],
        })

    async def server_metadata(_):
        return JSONResponse({
            "issuer": base,
            "authorization_endpoint": f"{private}/authorize",
            "token_endpoint": f"{base}/token",
            "registration_endpoint": f"{base}/register",
            "scopes_supported": [SCOPE],
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
            "code_challenge_methods_supported": ["S256"],
        })

    async def limited_body(request: Request) -> bytes | None:
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY:
                return None
        return bytes(body)

    async def mcp(request: Request) -> Response:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not await provider.load_access_token(token.strip()):
            return JSONResponse({"error": "invalid_token"}, 401, challenge)
        body = b""
        if request.method == "POST":
            body = await limited_body(request)
            if body is None:
                return Response(status_code=413)
            try:
                message = json.loads(body)
                method = message.get("method")
            except (ValueError, AttributeError):  # not JSON, or a batch
                return JSONResponse({"error": "one JSON-RPC message expected"}, 400)
            if not isinstance(method, str) or not (method in METHODS or method.startswith("notifications/")):
                log.warning("mcp: method refused")
                error = {"code": -32601, "message": "Method not found"}
                return JSONResponse({"jsonrpc": "2.0", "id": message.get("id"), "error": error})
            if method == "tools/call":
                params = message.get("params")
                name = params.get("name") if isinstance(params, dict) else None
                log.info("mcp: tool %s", name if isinstance(name, str) and name.isidentifier() else "?")  # never the arguments
        headers = {k: v for k in PASS_UP if (v := request.headers.get(k))}
        headers["authorization"] = f"Bearer {upstream_token}"
        try:
            answer = await client.send(client.build_request(request.method, upstream, headers=headers, content=body), stream=True)
        except httpx.HTTPError:
            log.error("mcp: the Telegram server does not answer")
            return JSONResponse({"error": "Telegram server is down"}, 502)
        down = {k: v for k in PASS_DOWN if (v := answer.headers.get(k))}
        status = 502 if answer.status_code == 401 else answer.status_code  # our own fault, not Claude's token
        return StreamingResponse(answer.aiter_bytes(), status, down, background=BackgroundTask(answer.aclose))

    register = RegistrationHandler(provider, ClientRegistrationOptions(enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]))
    token = TokenHandler(provider, ClientAuthenticator(provider))

    def small(handler):  # unauthenticated endpoints accept only small bodies
        async def run(request: Request) -> Response:
            length = request.headers.get("content-length", "")
            if not length.isdigit() or int(length) > 16384:
                return Response(status_code=413)
            try:
                return await handler(request)
            except json.JSONDecodeError:
                return Response(status_code=400)
        return run

    app = Starlette(routes=[
        Route("/.well-known/oauth-protected-resource", resource_metadata),
        Route("/.well-known/oauth-protected-resource/mcp", resource_metadata),
        Route("/.well-known/oauth-authorization-server", server_metadata),
        Route("/register", small(register.handle), methods=["POST"]),
        Route("/token", small(token.handle), methods=["POST"]),
        Route("/mcp", mcp, methods=["GET", "POST", "DELETE"]),
    ])
    app.add_middleware(OnlyAnthropic)
    return app


def build(env) -> tuple[Starlette, Starlette]:
    host = env["TGMCP_HOST"]  # <name>.<tailnet>.ts.net of the separate node
    base, private = f"https://{host}", f"https://{host}:8443"
    provider = Provider(Path(env["STATE_DIRECTORY"]) / "oauth.json", f"{private}/login", f"{base}/mcp")
    upstream = env.get("TGMCP_UPSTREAM", "http://127.0.0.1:8765/mcp")
    return (
        public_app(provider, base, private, upstream, env["TELEGRAM_MCP_HTTP_TOKEN"]),
        private_app(provider, env["TGMCP_PASSWORD_HASH"]),
    )


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    servers = [
        uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, proxy_headers=False,
                                      server_header=False, log_level="warning", limit_concurrency=40))
        for app, port in zip(build(os.environ), (8766, 8767))
    ]
    tasks = [asyncio.create_task(s.serve()) for s in servers]
    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for s in servers:  # one listener without the other is useless: stop both, systemd restarts
        s.should_exit = True
    await asyncio.gather(*tasks)


if __name__ == "__main__":
    if sys.argv[1:] == ["hash"]:
        print(hash_password(sys.stdin.readline().rstrip("\n")))
    else:
        asyncio.run(main())
