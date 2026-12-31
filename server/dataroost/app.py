"""Starlette application factory and lifecycle management."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from starlette.applications import Starlette
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .config import AppConfig
from .domain.admin import LoginThrottle
from .domain.errors import DomainError
from .domain.hosted_apps import cleanup_stale_upload_dirs
from .domain.timeutil import now_iso
from .http.admin_api import admin_routes
from .http.ai_api import ai_routes
from .http.common import domain_error_response, json_response
from .http.security import (
    SECURITY_HEADERS,
    AdminGuardMiddleware,
    BodyLimitMiddleware,
    RequestContextMiddleware,
    SyncCorsMiddleware,
)
from .http.static import static_routes
from .http.sync_api import sync_routes
from .logging_setup import format_log_value, get_logger
from .maintenance import start_maintenance_thread
from .storage.db import Database


@dataclass
class AppContext:
    config: AppConfig
    db: Database
    logger: logging.Logger = field(default_factory=lambda: logging.getLogger("dataroost.app"))
    throttle: LoginThrottle = field(default_factory=LoginThrottle)


_HTTP_ERROR_MESSAGES: dict[int, tuple[str, str]] = {
    400: ("invalid_request", "请求无效"),
    401: ("unauthorized", "未认证"),
    403: ("forbidden", "禁止访问"),
    404: ("not_found", "资源不存在"),
    405: ("method_not_allowed", "请求方法不被允许"),
    409: ("conflict", "请求冲突"),
    413: ("payload_too_large", "请求体过大"),
    415: ("invalid_request", "不支持的 Content-Type"),
    429: ("rate_limited", "请求过于频繁"),
}


async def _domain_error_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DomainError)
    request.state.error_code = exc.code
    if exc.status >= 500:
        get_logger("dataroost.http").error(
            "request domain error method=%s path=%s status=%d code=%s message=%s details=%s request_id=%s",
            request.method,
            request.url.path,
            exc.status,
            exc.code,
            exc.message,
            format_log_value(exc.details),
            getattr(request.state, "request_id", "-"),
        )
    return domain_error_response(exc)


async def _http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    code, default_message = _HTTP_ERROR_MESSAGES.get(
        exc.status_code, ("http_error", "请求失败")
    )
    detail = exc.detail if isinstance(exc.detail, str) else ""
    if not detail or detail in ("Not Found", "Method Not Allowed"):
        message = default_message
    else:
        message = detail
    request.state.error_code = code
    if exc.status_code >= 500:
        get_logger("dataroost.http").error(
            "request http error method=%s path=%s status=%d code=%s message=%s request_id=%s",
            request.method,
            request.url.path,
            exc.status_code,
            code,
            message,
            getattr(request.state, "request_id", "-"),
        )
    headers = dict(getattr(exc, "headers", None) or {})
    return json_response(
        {"error": {"code": code, "message": message, "details": {}}},
        status_code=exc.status_code,
        headers=headers,
    )


async def _unhandled_exception_handler(request: Request, __: Exception) -> JSONResponse:
    # The request-context middleware logs the traceback with the request id.
    request.state.error_code = "internal_error"
    headers = {name: value for name, value in SECURITY_HEADERS}
    request_id = getattr(request.state, "request_id", None)
    if request_id:
        headers["X-Request-ID"] = request_id
    return json_response(
        {"error": {"code": "internal_error", "message": "服务器内部错误", "details": {}}},
        status_code=500,
        headers=headers,
    )


def _build_app(
    config: AppConfig,
    *,
    logger: logging.Logger | None,
    run_maintenance: bool,
    surface: str,
) -> Starlette:
    app_logger = logger or get_logger("dataroost.app")
    ctx = AppContext(config=config, db=Database(config.paths.database_path), logger=app_logger)
    is_admin_surface = surface == "admin"

    @asynccontextmanager
    async def lifespan(app: Starlette):
        app.state.started_at_iso = now_iso()
        stop_event = None
        thread = None
        if is_admin_surface:
            try:
                removed = cleanup_stale_upload_dirs(config.paths.apps_dir)
                if removed:
                    app_logger.info("已清理遗留上传临时目录 %s 个", removed)
            except Exception:  # pragma: no cover - cleanup must never block startup
                app_logger.exception("清理上传临时目录失败")
            if run_maintenance:
                thread, stop_event = start_maintenance_thread(config, app_logger)
        try:
            yield
        finally:
            if stop_event is not None:
                stop_event.set()
            if thread is not None:
                thread.join(timeout=5.0)

    middleware = [
        Middleware(RequestContextMiddleware, logger=get_logger("dataroost.http")),
        Middleware(TrustedHostMiddleware, allowed_hosts=list(config.server.allowed_hosts)),
        Middleware(SyncCorsMiddleware, allowed_origins=config.server.cors_allowed_origins),
        Middleware(BodyLimitMiddleware),
    ]
    if is_admin_surface:
        middleware.append(Middleware(AdminGuardMiddleware))

    if is_admin_surface:
        routes = [*sync_routes(), *admin_routes(), *ai_routes(), *static_routes("admin")]
    else:
        routes = [*sync_routes(), *static_routes("apps")]
    exception_handlers = {
        DomainError: _domain_error_handler,
        StarletteHTTPException: _http_exception_handler,
        Exception: _unhandled_exception_handler,
    }

    app = Starlette(
        debug=False,
        routes=routes,
        middleware=middleware,
        exception_handlers=exception_handlers,
        lifespan=lifespan,
    )
    app.state.ctx = ctx
    app.state.started_at_iso = now_iso()
    return app


def create_app(
    config: AppConfig,
    *,
    logger: logging.Logger | None = None,
    run_maintenance: bool = True,
) -> Starlette:
    """Build the admin + sync Starlette application for ``config``."""
    return _build_app(
        config,
        logger=logger,
        run_maintenance=run_maintenance,
        surface="admin",
    )


def create_apps_app(
    config: AppConfig,
    *,
    logger: logging.Logger | None = None,
) -> Starlette:
    """Build the isolated hosted-apps + sync application served on ``server.apps_port``.

    It exposes ``/apps/*``, ``/sdk/*`` and ``/api/v1/*`` only; admin and AI
    routes are never mounted on this origin.
    """
    return _build_app(config, logger=logger, run_maintenance=False, surface="apps")
