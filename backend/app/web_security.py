"""Authentication and signed, request-local state for the hosted API only."""

import base64
import hashlib
import hmac
import os
import re
import secrets
import time
from collections import OrderedDict
from threading import Lock
from uuid import UUID, uuid4

from fastapi import HTTPException, Request, Response
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .main import _error, limited_body, scene_ttl
from .schemas import Result, Scene

COOKIE = "__Host-graphvoice"
MAX_BODY = 4_000_000
MAX_TOKEN = 500_000
NS = 1_000_000_000


class WebSecurity:
    def __init__(self) -> None:
        self.password = os.getenv("GRAPHVOICE_PASSWORD", "").encode()
        self.key = os.getenv("GRAPHVOICE_SIGNING_KEY", "").encode()
        ttl = os.getenv("GRAPHVOICE_LOGIN_TTL_SECONDS", "")
        self.login_ttl = int(ttl) if re.fullmatch(r"[1-9][0-9]{0,8}", ttl) else 43200
        self.failures: OrderedDict[str, tuple[float, int]] = OrderedDict()
        self.lock = Lock()

    @property
    def ready(self) -> bool:
        return bool(self.password.strip()) and len(self.key.strip()) >= 32

    def sign(self, purpose: str, value: str) -> str:
        return hmac.digest(self.key, f"{purpose}:{value}".encode(), "sha256").hex()

    def unlock(self, password: str, peer: str) -> str:
        # Per-instance protection for the password form. Never count AI operations here.
        now = time.monotonic()
        with self.lock:
            until, count = self.failures.get(peer, (now + 60, 0))
            if until <= now:
                until, count = now + 60, 0
            if count >= 20:
                raise HTTPException(429, "CAPACITY")
            if not hmac.compare_digest(
                hashlib.sha256(password.encode()).digest(), hashlib.sha256(self.password).digest()
            ):
                self.failures[peer] = until, count + 1
                if len(self.failures) > 4096:
                    self.failures.popitem(last=False)
                raise HTTPException(403, "INCORRECT_PASSWORD")
            self.failures.pop(peer, None)
        return self.issue(secrets.token_hex(16))

    def issue(self, nonce: str) -> str:
        payload = f"{time.time_ns() + self.login_ttl * NS}.{nonce}"
        return payload + "." + self.sign("login", payload)

    def cookie_header(self, ticket: str) -> str:
        response = Response()
        response.set_cookie(
            COOKIE, ticket, secure=True, httponly=True, samesite="strict", max_age=self.login_ttl
        )
        return response.headers["set-cookie"]

    def authenticate(self, cookie: str) -> tuple[str, bool] | None:
        match = re.fullmatch(r"([0-9]{19})[.]([0-9a-f]{32})[.]([0-9a-f]{64})", cookie)
        if not match or not self.ready:
            return None
        deadline, nonce, mac = match.groups()
        remaining = int(deadline) - time.time_ns()
        if remaining <= 0 or not hmac.compare_digest(mac, self.sign("login", f"{deadline}.{nonce}")):
            return None
        return nonce, remaining * 2 < self.login_ttl * NS

    def seal(self, nonce: str, value: Scene | Result) -> str:
        payload = base64.urlsafe_b64encode(value.model_dump_json().encode()).decode()
        if len(payload) + 65 > MAX_TOKEN:
            raise HTTPException(413, "REQUEST_TOO_LARGE")
        return payload + "." + self.sign(f"{type(value).__name__}:{nonce}", payload)

    def restore[T: (Scene, Result)](
        self, nonce: str, token: str, model: type[T], scene_id: UUID, session: UUID
    ) -> T:
        payload, _, mac = token.partition(".")
        error = "EXPIRED_SCENE" if model is Scene else "EXPIRED_RESULT"
        if not token.isascii() or not hmac.compare_digest(
            mac, self.sign(f"{model.__name__}:{nonce}", payload)
        ):
            raise HTTPException(404, error)
        try:
            value = model.model_validate_json(base64.urlsafe_b64decode(payload))
        except ValueError:
            raise HTTPException(404, error) from None
        if value.scene_id != scene_id or (
            isinstance(value, Scene)
            and (value.session_id != session or value.created_at.timestamp() + scene_ttl <= time.time())
        ):
            raise HTTPException(404, error)
        return value


class WebBoundary:
    def __init__(self, app: ASGIApp, security: WebSecurity) -> None:
        self.app = app
        self.security = security

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        origin = headers.getlist("origin")
        expected = "https://" + headers.get("host", "")
        if (
            len(headers.getlist("host")) != 1
            or headers.getlist("sec-fetch-site") not in ([], ["same-origin"])
            or ((origin or scope["method"] != "GET") and origin != [expected])
        ):
            await _error("FORBIDDEN", 403, request_id)(scope, receive, send)
            return
        if not self.security.ready:
            await _error("UNAVAILABLE", 503, request_id)(scope, receive, send)
            return
        renew = False
        if scope["path"] != "/api/unlock" or scope["method"] != "POST":
            cookie = Request(scope).cookies.get(COOKIE, "")
            login = self.security.authenticate(cookie)
            if login is None:
                await _error("LOCKED", 401, request_id)(scope, receive, send)
                return
            scope["state"]["login"], renew = login

        async def uncached(message: Message) -> None:
            if message["type"] == "http.response.start":
                outgoing = MutableHeaders(scope=message)
                if renew:
                    ticket = self.security.issue(scope["state"]["login"])
                    outgoing.append("Set-Cookie", self.security.cookie_header(ticket))
                outgoing["Cache-Control"] = "private, no-store"
                outgoing["X-Content-Type-Options"] = "nosniff"
            await send(message)

        if scope["method"] == "GET":
            await self.app(scope, receive, uncached)
            return
        limit = {
            "/api/unlock": 2048,
            "/api/v1/scenes": MAX_BODY,
            "/api/v1/touch/read": MAX_BODY,
            "/api/v1/touch/board": MAX_BODY,
            "/api/v1/transcriptions": 1_025_536,
        }.get(scope["path"], MAX_TOKEN * 2 + 32_768)
        await limited_body(self.app, scope, receive, uncached, request_id, limit)
