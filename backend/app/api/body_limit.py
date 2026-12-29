"""Byte-accurate request body limits for the market write routes.

The Phase 03.1.1 guard only inspected ``Content-Length``. A client that omits
it (``Transfer-Encoding: chunked``) streamed an arbitrarily large body, which
Starlette buffered in memory and then handed to the JSON parser — the size
check never ran, and the 413 became a 422 produced *after* the abuse had
already been paid for.

This middleware counts the bytes actually received, before the request body
reaches FastAPI's parser, and answers ``413 payload_too_large`` in the market
error shape as soon as the configured ceiling is crossed. It is a pure ASGI
middleware (not ``BaseHTTPMiddleware``) so the ``receive`` channel can be
wrapped without an extra task per request:

* a declared ``Content-Length`` over the cap is rejected without reading a
  single body byte;
* a chunked body is buffered up to the cap and then rejected — the buffered
  bytes are bounded by the cap, so the check itself cannot be abused;
* bodies within the cap are replayed to the application unchanged.

Only ``/v1/market`` writes are affected; every other route keeps its existing
behaviour (and its existing, larger, form/JSON handling).
"""

from __future__ import annotations

import json

from starlette.types import ASGIApp, Message, Receive, Scope, Send

DEFAULT_PATH_PREFIX = "/v1/market"
DEFAULT_METHODS = frozenset({"POST", "PUT", "PATCH"})


class RequestBodyLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        max_bytes: int,
        path_prefix: str = DEFAULT_PATH_PREFIX,
        methods: frozenset[str] = DEFAULT_METHODS,
    ) -> None:
        self.app = app
        self.max_bytes = max(1, int(max_bytes))
        self.path_prefix = path_prefix
        self.methods = frozenset(methods)

    def _applies(self, scope: Scope) -> bool:
        if scope.get("type") != "http":
            return False
        if scope.get("method", "").upper() not in self.methods:
            return False
        path = scope.get("path", "")
        return path == self.path_prefix or path.startswith(self.path_prefix + "/")

    @staticmethod
    def _declared_length(scope: Scope) -> int | None:
        for name, value in scope.get("headers", ()):
            if name == b"content-length":
                try:
                    return int(value)
                except (TypeError, ValueError):
                    return None
        return None

    async def _reject(self, send: Send) -> None:
        body = json.dumps(
            {
                "detail": "Request body is too large.",
                "code": "payload_too_large",
                "retryAfter": None,
            }
        ).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"cache-control", b"no-store"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body, "more_body": False})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self._applies(scope):
            await self.app(scope, receive, send)
            return

        declared = self._declared_length(scope)
        if declared is not None and declared > self.max_bytes:
            await self._reject(send)
            return

        body = bytearray()
        while True:
            message = await receive()
            if message.get("type") != "http.request":
                # Disconnect (or anything else): let the app see it unchanged.
                break
            chunk = message.get("body", b"")
            body.extend(chunk)
            if len(body) > self.max_bytes:
                await self._reject(send)
                return
            if not message.get("more_body", False):
                break

        buffered = bytes(body)
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": buffered, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)
