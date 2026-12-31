"""Shared HTTP helpers: JSON responses, guarded body reading, auth helpers."""

from __future__ import annotations

import re
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse

from ..domain.admin import SESSION_COOKIE_NAME, get_session, verify_csrf
from ..domain.errors import DomainError, bad_request, forbidden, unauthorized
from ..domain.jsonutil import JsonValidationError, strict_loads, validate_tree
from ..domain.models import Client
from ..domain.tokens import authenticate_token

CONTENT_TYPE_JSON = "application/json; charset=utf-8"
_INT_RE = re.compile(r"^-?\d+$")


def resolve_apps_origin(request: Request) -> str:
    """Absolute origin that serves hosted apps for this request's host/scheme."""
    config = request.app.state.ctx.config
    if config.server.apps_public_url:
        return config.server.apps_public_url.rstrip("/")
    scheme = request.url.scheme or "http"
    hostname = request.url.hostname or config.server.host
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"
    port = config.server.effective_apps_port
    default_port = 443 if scheme == "https" else 80
    if port == default_port:
        return f"{scheme}://{hostname}"
    return f"{scheme}://{hostname}:{port}"


def json_response(
    data: Any,
    *,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
    cache_control: str = "no-store",
) -> JSONResponse:
    response_headers = dict(headers or {})
    if cache_control and not any(key.lower() == "cache-control" for key in response_headers):
        response_headers["Cache-Control"] = cache_control
    response = JSONResponse(data, status_code=status_code, headers=response_headers)
    response.headers["Content-Type"] = CONTENT_TYPE_JSON
    return response


def domain_error_response(exc: DomainError) -> JSONResponse:
    return json_response(exc.to_body(), status_code=exc.status, headers=exc.headers)


def payload_too_large(message: str = "请求体超过大小上限", *, details: dict[str, Any] | None = None) -> DomainError:
    return DomainError("payload_too_large", message, status=413, details=details)


async def read_raw_body(
    request: Request,
    *,
    max_bytes: int,
    limit_name: str = "max_request_bytes",
) -> bytes:
    """Read a raw upload body with a hard byte limit (Content-Length + streamed)."""
    content_length_raw = request.headers.get("content-length")
    if content_length_raw is not None and content_length_raw.strip() != "":
        if not content_length_raw.strip().isdigit():
            raise bad_request("Content-Length 头部非法")
        content_length = int(content_length_raw.strip())
        if content_length > max_bytes:
            raise payload_too_large(
                f"请求体超过上限 {max_bytes} 字节",
                details={limit_name: max_bytes, "content_length": content_length},
            )
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise payload_too_large(
                f"请求体超过上限 {max_bytes} 字节",
                details={limit_name: max_bytes},
            )
        chunks.append(chunk)
    if total == 0:
        raise bad_request("上传内容不能为空", field="file")
    return b"".join(chunks)


async def read_json_body(
    request: Request,
    *,
    max_bytes: int,
    max_depth: int,
    allow_empty: bool = False,
) -> Any:
    """Read and strictly parse a JSON request body with a hard byte limit.

    Both ``Content-Length`` and the number of bytes actually read are checked;
    an oversized body is rejected without buffering it in memory.
    """
    content_length_raw = request.headers.get("content-length")
    content_length: int | None = None
    if content_length_raw is not None and content_length_raw.strip() != "":
        if not content_length_raw.strip().isdigit():
            raise bad_request("Content-Length 头部非法")
        content_length = int(content_length_raw.strip())
        if content_length > max_bytes:
            raise payload_too_large(
                f"请求体超过上限 {max_bytes} 字节",
                details={"max_request_bytes": max_bytes, "content_length": content_length},
            )

    if allow_empty and content_length == 0:
        return None

    content_type = request.headers.get("content-type", "")
    media_type = content_type.split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise DomainError(
            "invalid_request",
            "Content-Type 必须为 application/json",
            status=415,
            details={"content_type": content_type or None},
        )

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise payload_too_large(
                f"请求体超过上限 {max_bytes} 字节",
                details={"max_request_bytes": max_bytes},
            )
        chunks.append(chunk)

    if total == 0:
        if allow_empty:
            return None
        raise DomainError("invalid_json", "请求体不能为空", status=400)

    raw = b"".join(chunks)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise DomainError(
            "invalid_json", "请求体必须是合法的 UTF-8 编码", status=400
        ) from exc

    try:
        data = strict_loads(text)
        validate_tree(data, max_depth)
    except JsonValidationError as exc:
        raise DomainError(exc.code, exc.message, status=exc.http_status, details=exc.details) from exc
    return data


def parse_int_query(
    request: Request,
    name: str,
    *,
    default: int | None = None,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int | None:
    raw = request.query_params.get(name)
    if raw is None or raw == "":
        return default
    if not _INT_RE.match(raw):
        raise bad_request(f"查询参数 {name} 必须是整数", field=name)
    value = int(raw)
    if minimum is not None and value < minimum:
        raise bad_request(f"查询参数 {name} 不能小于 {minimum}", field=name)
    if maximum is not None and value > maximum:
        raise bad_request(f"查询参数 {name} 不能大于 {maximum}", field=name)
    return value


def get_bearer_token(request: Request) -> str:
    header = request.headers.get("authorization")
    if not header:
        raise unauthorized("缺少认证令牌")
    parts = header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise unauthorized("认证令牌格式必须为 Bearer <token>")
    return parts[1].strip()


async def require_client(request: Request) -> Client:
    from starlette.concurrency import run_in_threadpool

    ctx = request.app.state.ctx
    token = get_bearer_token(request)
    client = await run_in_threadpool(authenticate_token, ctx.db, token)
    request.state.client_id = client.id
    return client


def get_admin_cookie(request: Request) -> str | None:
    value = request.cookies.get(SESSION_COOKIE_NAME)
    return value if value else None


def authenticate_admin_sync(
    ctx: Any,
    session_token: str | None,
    csrf_header: str | None,
    *,
    require_csrf: bool,
) -> dict[str, str]:
    """Validate an admin session cookie and (for writes) the CSRF header."""
    if not session_token:
        raise unauthorized("未登录或会话已失效")
    session = get_session(ctx.db, session_token)
    if session is None:
        raise unauthorized("管理员会话无效或已过期")
    if require_csrf and not verify_csrf(session, csrf_header):
        raise forbidden("CSRF 校验失败，请刷新页面后重试", details={"reason": "csrf_failed"})
    return session


async def require_admin(request: Request, *, csrf: bool = False) -> dict[str, str]:
    from starlette.concurrency import run_in_threadpool

    ctx = request.app.state.ctx
    session = await run_in_threadpool(
        authenticate_admin_sync,
        ctx,
        get_admin_cookie(request),
        request.headers.get("x-csrf-token"),
        require_csrf=csrf,
    )
    request.state.admin_authenticated = True
    return session
