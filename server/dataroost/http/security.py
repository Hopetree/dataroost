"""Security-related ASGI middleware.

* Request ID + security headers + structured request logging
* Host validation (Starlette ``TrustedHostMiddleware`` is installed by app.py)
* CORS for the sync API only, disabled by default
* Early request body size rejection
* ``503 not_initialized`` guard for the admin API before an admin exists
"""

from __future__ import annotations

import logging
import time
import uuid

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ..domain.admin import is_admin_initialized
from ..storage.db import Database
from .common import json_response

SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
)


def _remote_addr(scope: Scope) -> str:
    client = scope.get("client")
    if isinstance(client, (tuple, list)) and client and client[0]:
        return str(client[0])
    return "-"


class RequestContextMiddleware:
    """Attach a request id, add security headers, and log every request."""

    def __init__(self, app: ASGIApp, logger: logging.Logger | None = None) -> None:
        self.app = app
        self.logger = logger or logging.getLogger("dataroost.http")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = scope.setdefault("state", {})
        request_id = uuid.uuid4().hex[:12]
        state["request_id"] = request_id
        start = time.perf_counter()
        status_code = 500
        remote = _remote_addr(scope)

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                headers = MutableHeaders(scope=message)
                headers["X-Request-ID"] = request_id
                for name, value in SECURITY_HEADERS:
                    headers.setdefault(name, value)
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            if isinstance(state, dict):
                state["error_code"] = "internal_error"
            self.logger.exception(
                "unhandled error method=%s path=%s request_id=%s client=%s remote=%s",
                scope.get("method"),
                scope.get("path"),
                request_id,
                state.get("client_id") if isinstance(state, dict) else "-",
                remote,
            )
            raise
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            client_id = state.get("client_id") if isinstance(state, dict) else None
            error_code = state.get("error_code") if isinstance(state, dict) else None
            if status_code >= 500 or error_code == "internal_error":
                level = logging.ERROR
            elif status_code < 400 and error_code:
                level = logging.WARNING
            else:
                level = logging.INFO
            if error_code:
                self.logger.log(
                    level,
                    "%s %s status=%s duration_ms=%.1f request_id=%s client=%s remote=%s error_code=%s",
                    scope.get("method"),
                    scope.get("path"),
                    status_code,
                    elapsed_ms,
                    request_id,
                    client_id or "-",
                    remote,
                    error_code,
                )
            else:
                self.logger.log(
                    level,
                    "%s %s status=%s duration_ms=%.1f request_id=%s client=%s remote=%s",
                    scope.get("method"),
                    scope.get("path"),
                    status_code,
                    elapsed_ms,
                    request_id,
                    client_id or "-",
                    remote,
                )


class SyncCorsMiddleware:
    """CORS restricted to ``/api/v1/*`` and explicit configured origins.

    The admin API is never exposed cross-origin.
    """

    def __init__(self, app: ASGIApp, allowed_origins: tuple[str, ...]) -> None:
        self.app = app
        self.allowed_origins = {origin.rstrip("/") for origin in allowed_origins}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not self.allowed_origins or not path.startswith("/api/v1"):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        if not origin or origin.rstrip("/") not in self.allowed_origins:
            await self.app(scope, receive, send)
            return

        if scope.get("method") == "OPTIONS" and headers.get("access-control-request-method"):
            response = Response(
                status_code=204,
                headers={
                    "Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Methods": "GET, POST, PUT, OPTIONS",
                    "Access-Control-Allow-Headers": "Authorization, Content-Type, X-Dataroost-SDK",
                    "Access-Control-Max-Age": "600",
                    "Vary": "Origin",
                },
            )
            await response(scope, receive, send)
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                response_headers["Access-Control-Allow-Origin"] = origin
                existing_vary = response_headers.get("vary")
                response_headers["Vary"] = (
                    f"{existing_vary}, Origin" if existing_vary else "Origin"
                )
            await send(message)

        await self.app(scope, receive, send_wrapper)


class BodyLimitMiddleware:
    """Reject obviously oversized API requests before the endpoint reads them."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("path", "").startswith("/api/"):
            ctx = scope["app"].state.ctx
            raw = Headers(scope=scope).get("content-length")
            if raw is not None and raw.strip().isdigit():
                method = scope.get("method")
                path = scope.get("path", "")
                is_app_upload = (
                    method == "POST" and path == "/api/admin/apps"
                ) or (
                    method == "PUT"
                    and path.startswith("/api/admin/apps/")
                    and path != "/api/admin/apps/"
                    and "/" not in path[len("/api/admin/apps/"):]
                )
                is_collection_import = (
                    method == "POST"
                    and path.startswith("/api/admin/collections/")
                    and path.endswith("/import")
                    and path.count("/") == 5
                )
                if is_app_upload:
                    limit_name = "max_app_upload_bytes"
                    limit = ctx.config.limits.max_app_upload_bytes
                elif is_collection_import:
                    limit_name = "max_import_bytes"
                    limit = ctx.config.limits.max_import_bytes
                else:
                    limit_name = "max_request_bytes"
                    limit = ctx.config.limits.max_request_bytes
                length = int(raw.strip())
                if length > limit:
                    state = scope.setdefault("state", {})
                    if isinstance(state, dict):
                        state["error_code"] = "payload_too_large"
                    response = json_response(
                        {
                            "error": {
                                "code": "payload_too_large",
                                "message": f"请求体超过上限 {limit} 字节",
                                "details": {
                                    limit_name: limit,
                                    "content_length": length,
                                },
                            }
                        },
                        status_code=413,
                    )
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)


def _admin_exists(db: Database) -> bool:
    # Database/schema failures should surface as an internal error with traceback,
    # not be misreported as "admin not initialized".
    return is_admin_initialized(db)


class AdminGuardMiddleware:
    """Return ``503 not_initialized`` for admin APIs until ``dataroost init`` ran."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] == "http" and (path == "/api/admin" or path.startswith("/api/admin/")):
            ctx = scope["app"].state.ctx
            initialized = await run_in_threadpool(_admin_exists, ctx.db)
            if not initialized:
                state = scope.setdefault("state", {})
                if isinstance(state, dict):
                    state["error_code"] = "not_initialized"
                response = json_response(
                    {
                        "error": {
                            "code": "not_initialized",
                            "message": "服务尚未初始化管理员，请先运行 python3.12 -B -m dataroost init",
                            "details": {},
                        }
                    },
                    status_code=503,
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
