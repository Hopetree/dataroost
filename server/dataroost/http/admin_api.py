"""Admin API (``/api/admin/*``): session auth, collections, records, clients, backups."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from .. import PROTOCOL_VERSION, SERVER_VERSION, __version__
from ..config import AppConfig, public_config
from ..domain.admin import (
    MAX_PASSWORD_LENGTH,
    SESSION_COOKIE_NAME,
    change_admin_password,
    create_session,
    delete_session,
    verify_admin_password,
)
from ..domain.audit import list_audit_entries
from ..domain.collections import (
    create_collection,
    delete_collection,
    list_collections_with_stats,
    update_schema_version,
)
from ..domain.errors import DomainError, bad_request, not_found
from ..domain.hosted_apps import (
    create_hosted_app,
    delete_hosted_app,
    list_hosted_apps,
    rename_hosted_app,
    save_hosted_app_metadata,
    update_hosted_app,
)
from ..domain.portability import export_collection, import_collection
from ..domain.records import (
    ADMIN_ACTOR,
    admin_delete_record,
    admin_put_record,
    admin_restore_version,
    get_admin_record,
    get_record_version,
    list_admin_records,
    list_record_versions,
    overall_stats,
)
from ..domain.timeutil import parse_iso, utc_now
from ..domain.tokens import (
    create_client,
    delete_client,
    list_clients,
    revoke_client,
    rotate_client,
    update_client_expiry,
)
from ..maintenance import create_backup_and_record
from ..storage.backups import (
    backup_file_info,
    is_valid_backup_name,
    list_backups,
)
from .common import (
    get_admin_cookie,
    json_response,
    parse_int_query,
    read_json_body,
    read_raw_body,
    require_admin,
    resolve_apps_origin,
)

_DIGITS_RE = re.compile(r"^\d+$")


def _ctx(request: Request) -> Any:
    return request.app.state.ctx


def _client_key(request: Request) -> str:
    client = request.client
    return client.host if client is not None and client.host else "unknown"


def _is_secure_request(request: Request, config: AppConfig) -> bool:
    return config.server.tls_enabled or request.url.scheme == "https"


def _apply_session_cookie(
    response: JSONResponse, token: str, config: AppConfig, request: Request
) -> None:
    max_age = int(config.auth.admin_session_ttl_hours * 3600)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=max_age,
        path="/",
        httponly=True,
        secure=_is_secure_request(request, config),
        samesite="strict",
    )


# ---------------------------------------------------------------------------
# login / session
# ---------------------------------------------------------------------------


async def login(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    config = ctx.config
    client_key = _client_key(request)
    retry_after = ctx.throttle.retry_after(client_key)
    if retry_after > 0:
        wait = math.ceil(retry_after)
        ctx.logger.warning(
            "admin login rate limited request_id=%s client=%s retry_after_seconds=%d",
            request.state.request_id,
            client_key,
            wait,
        )
        raise DomainError(
            "rate_limited",
            f"登录失败次数过多，请在 {wait} 秒后重试",
            status=429,
            details={"retry_after_seconds": wait},
            headers={"Retry-After": str(wait)},
        )

    body = await read_json_body(
        request,
        max_bytes=config.limits.max_request_bytes,
        max_depth=config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict) or not isinstance(body.get("password"), str) or not body["password"]:
        raise bad_request("请提供管理员密码", field="password")
    password = body["password"]
    if len(password) > MAX_PASSWORD_LENGTH:
        raise bad_request("密码长度超出上限", field="password")

    ok = await run_in_threadpool(verify_admin_password, ctx.db, password)
    if not ok:
        ctx.throttle.record_failure(client_key)
        ctx.logger.warning(
            "admin login failed request_id=%s client=%s",
            request.state.request_id,
            client_key,
        )
        raise DomainError("unauthorized", "密码错误", status=401, details={})
    ctx.throttle.record_success(client_key)
    ctx.logger.info(
        "admin login succeeded request_id=%s client=%s",
        request.state.request_id,
        client_key,
    )

    session = await run_in_threadpool(
        create_session, ctx.db, config.auth.admin_session_ttl_hours
    )
    response = json_response(
        {
            "authenticated": True,
            "csrf_token": session["csrf_token"],
            "expires_at": session["expires_at"],
        }
    )
    _apply_session_cookie(response, session["session_token"], config, request)
    return response


async def change_password(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    session = await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    current_password = body.get("current_password")
    new_password = body.get("new_password")
    if not isinstance(current_password, str) or not current_password:
        raise bad_request("请输入当前密码", field="current_password")
    if not isinstance(new_password, str) or not new_password:
        raise bad_request("请输入新密码", field="new_password")
    await run_in_threadpool(
        change_admin_password,
        ctx.db,
        current_password,
        new_password,
        keep_session_hash=session["session_hash"],
    )
    ctx.logger.info("admin password changed request_id=%s", request.state.request_id)
    return json_response({"ok": True})


async def session_info(request: Request) -> JSONResponse:
    session = await require_admin(request, csrf=False)
    return json_response(
        {
            "authenticated": True,
            "csrf_token": session["csrf_token"],
            "expires_at": session["expires_at"],
        }
    )


async def logout(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    token = get_admin_cookie(request)
    await run_in_threadpool(delete_session, ctx.db, token)
    ctx.logger.info("admin logout request_id=%s", request.state.request_id)
    response = json_response({"ok": True})
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        secure=_is_secure_request(request, ctx.config),
        httponly=True,
        samesite="strict",
    )
    return response


# ---------------------------------------------------------------------------
# overview / settings
# ---------------------------------------------------------------------------


def _overview_sync(ctx: Any, started_at_iso: str) -> dict[str, Any]:
    stats = overall_stats(ctx.db)
    db_path = ctx.config.paths.database_path
    db_size = db_path.stat().st_size if db_path.exists() else 0
    wal_path = Path(str(db_path) + "-wal")
    wal_size = wal_path.stat().st_size if wal_path.exists() else 0
    backups = list_backups(ctx.config.paths.backups_dir)
    try:
        # Wall-clock elapsed time so it matches the displayed started_at even
        # across OS sleep/suspend (time.monotonic() on macOS pauses in sleep).
        uptime = max((utc_now() - parse_iso(started_at_iso)).total_seconds(), 0.0)
    except (AttributeError, TypeError, ValueError):
        uptime = 0.0
    return {
        "version": __version__,
        "server_version": SERVER_VERSION,
        "protocol_version": PROTOCOL_VERSION,
        "database_size_bytes": db_size + wal_size,
        "database_file_size_bytes": db_size,
        "database_wal_size_bytes": wal_size,
        "collections_count": stats["collections_count"],
        "records_count": stats["records_count"],
        "tombstones_count": stats["tombstones_count"],
        "clients_count": stats["clients_count"],
        "clients_total": stats["clients_total"],
        "head": stats["head"],
        "tombstone_watermark": stats["tombstone_watermark"],
        "backups_count": len(backups),
        "latest_backup": backups[0].to_dict() if backups else None,
        "uptime_seconds": int(uptime),
        "started_at": started_at_iso,
        "initialized_at": stats["initialized_at"],
        "instance_id": stats["instance_id"],
    }


async def overview(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    data = await run_in_threadpool(
        _overview_sync,
        ctx,
        getattr(request.app.state, "started_at_iso", ""),
    )
    return json_response(data)


async def get_settings(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    return json_response({"settings": public_config(ctx.config)})


# ---------------------------------------------------------------------------
# hosted apps
# ---------------------------------------------------------------------------


async def admin_list_hosted_apps(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    apps = await run_in_threadpool(list_hosted_apps, ctx.config.paths.apps_dir)
    return json_response(
        {"apps": apps, "apps_origin": resolve_apps_origin(request)}
    )


async def admin_create_hosted_app(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    name = request.query_params.get("name")
    filename = request.query_params.get("filename")
    if name is None:
        raise bad_request("缺少 name 查询参数", field="name")
    if filename is None:
        raise bad_request("缺少 filename 查询参数", field="filename")
    data = await read_raw_body(request, max_bytes=ctx.config.limits.max_app_upload_bytes)
    app = await run_in_threadpool(
        create_hosted_app,
        ctx.config.paths.apps_dir,
        name,
        filename,
        data,
    )
    return json_response({"app": app}, status_code=201)


async def admin_update_hosted_app(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    filename = request.query_params.get("filename")
    if filename is None:
        raise bad_request("缺少 filename 查询参数", field="filename")
    overwrite_raw = request.query_params.get("overwrite_metadata")
    if overwrite_raw is None or overwrite_raw == "":
        overwrite_metadata = False
    else:
        lowered = overwrite_raw.strip().lower()
        if lowered in ("1", "true", "yes"):
            overwrite_metadata = True
        elif lowered in ("0", "false", "no"):
            overwrite_metadata = False
        else:
            raise bad_request(
                "overwrite_metadata 必须是 true 或 false", field="overwrite_metadata"
            )
    data = await read_raw_body(request, max_bytes=ctx.config.limits.max_app_upload_bytes)
    app = await run_in_threadpool(
        update_hosted_app,
        ctx.config.paths.apps_dir,
        request.path_params["name"],
        filename,
        data,
        overwrite_metadata=overwrite_metadata,
    )
    return json_response({"app": app})


async def admin_save_app_metadata(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    app = await run_in_threadpool(
        save_hosted_app_metadata,
        ctx.config.paths.apps_dir,
        request.path_params["name"],
        body,
    )
    return json_response({"app": app})


async def admin_delete_hosted_app(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    name = request.path_params["name"]
    await run_in_threadpool(delete_hosted_app, ctx.config.paths.apps_dir, name)
    return json_response({"ok": True, "name": name})


async def admin_rename_hosted_app(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    unknown = set(body) - {"new_name"}
    if unknown:
        raise bad_request(f"未知字段: {', '.join(sorted(unknown))}")
    if "new_name" not in body:
        raise bad_request("缺少 new_name 字段", field="new_name")
    app = await run_in_threadpool(
        rename_hosted_app,
        ctx.config.paths.apps_dir,
        request.path_params["name"],
        body["new_name"],
    )
    return json_response({"app": app})


# ---------------------------------------------------------------------------
# collections
# ---------------------------------------------------------------------------


async def admin_list_collections(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    with ctx.db.read() as conn:
        items = list_collections_with_stats(conn)
    return json_response({"collections": items})


async def admin_create_collection(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    if "name" not in body:
        raise bad_request("缺少 name 字段", field="name")
    if "mode" not in body:
        raise bad_request("缺少 mode 字段", field="mode")
    schema_version = body.get("schema_version", 1)
    collection, _created = await run_in_threadpool(
        create_collection,
        ctx.db,
        body["name"],
        body["mode"],
        schema_version,
        fail_if_exists=True,
    )
    return json_response({"collection": collection.to_dict()}, status_code=201)


async def admin_patch_collection(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    name = request.path_params["name"]
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    if "mode" in body:
        raise bad_request("集合模式创建后不可修改", field="mode")
    unknown = set(body) - {"schema_version"}
    if unknown:
        raise bad_request(f"不允许修改的字段: {', '.join(sorted(unknown))}")
    if "schema_version" not in body:
        raise bad_request("缺少 schema_version 字段", field="schema_version")
    collection = await run_in_threadpool(
        update_schema_version, ctx.db, name, body["schema_version"]
    )
    return json_response({"collection": collection.to_dict()})


async def admin_delete_collection(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    name = request.path_params["name"]
    deleted = await run_in_threadpool(delete_collection, ctx.db, name)
    return json_response({"ok": True, "collection": name, "deleted": deleted})


async def admin_export_collection(request: Request) -> Response:
    ctx = _ctx(request)
    await require_admin(request)
    name = request.path_params["name"]
    export_format = (request.query_params.get("format") or "json").strip().lower()
    data = await run_in_threadpool(
        export_collection, ctx.db, name, format=export_format
    )
    compact = "".join(ch for ch in data["exported_at"] if ch.isalnum())
    filename = f"dataroost-{name}-{compact}.{data['format']}"
    media_type = (
        "application/json; charset=utf-8"
        if data["format"] == "json"
        else "application/x-ndjson; charset=utf-8"
    )
    return Response(
        data["content"],
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


def _parse_bool_query(request: Request, name: str, *, default: bool) -> bool:
    raw = request.query_params.get(name)
    if raw is None or raw == "":
        return default
    lowered = raw.strip().lower()
    if lowered in ("1", "true", "yes"):
        return True
    if lowered in ("0", "false", "no"):
        return False
    raise bad_request(f"{name} 必须是 true 或 false", field=name)


async def admin_import_collection(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    name = request.path_params["name"]
    import_format = (request.query_params.get("format") or "json").strip().lower()
    create = _parse_bool_query(request, "create", default=False)
    data = await read_raw_body(
        request,
        max_bytes=ctx.config.limits.max_import_bytes,
        limit_name="max_import_bytes",
    )
    result = await run_in_threadpool(
        import_collection,
        ctx.db,
        ctx.config.limits,
        name,
        data,
        format=import_format,
        create=create,
    )
    return json_response(result)


async def admin_audit_log(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    limit = parse_int_query(
        request,
        "limit",
        default=min(ctx.config.limits.admin_page_size, 100),
        minimum=1,
        maximum=ctx.config.limits.admin_page_size_max,
    )
    before_seq = parse_int_query(request, "before_seq", default=None, minimum=0)
    collection = request.query_params.get("collection") or None
    op = request.query_params.get("op") or None
    actor = request.query_params.get("actor") or None
    assert limit is not None
    data = await run_in_threadpool(
        list_audit_entries,
        ctx.db,
        limit=limit,
        before_seq=before_seq,
        collection=collection,
        op=op,
        actor=actor,
    )
    return json_response(data)


# ---------------------------------------------------------------------------
# records / versions
# ---------------------------------------------------------------------------


async def admin_list_records(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    name = request.path_params["name"]
    limits = ctx.config.limits
    offset = parse_int_query(request, "offset", default=0, minimum=0)
    limit = parse_int_query(
        request,
        "limit",
        default=limits.admin_page_size,
        minimum=1,
        maximum=limits.admin_page_size_max,
    )
    q = request.query_params.get("q")
    if q == "":
        q = None
    deleted = request.query_params.get("deleted", "exclude") or "exclude"
    assert offset is not None and limit is not None
    data = await run_in_threadpool(
        list_admin_records,
        ctx.db,
        name,
        q=q,
        deleted=deleted,
        offset=offset,
        limit=limit,
    )
    return json_response(data)


async def admin_get_record(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    record = await run_in_threadpool(
        get_admin_record, ctx.db, request.path_params["name"], request.path_params["record_id"]
    )
    return json_response({"record": record})


def _require_field(body: dict[str, Any], field: str) -> Any:
    if field not in body:
        raise bad_request(f"缺少 {field} 字段", field=field)
    return body[field]


async def admin_put_record_endpoint(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    base_rev = _require_field(body, "base_rev")
    payload = _require_field(body, "payload")
    mutation_id = _require_field(body, "mutation_id")
    result = await run_in_threadpool(
        admin_put_record,
        ctx.db,
        ctx.config.limits,
        request.path_params["name"],
        request.path_params["record_id"],
        base_rev=base_rev,
        payload=payload,
        mutation_id=mutation_id,
        actor=ADMIN_ACTOR,
    )
    return json_response(result)


async def admin_delete_record_endpoint(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    base_rev = _require_field(body, "base_rev")
    mutation_id = _require_field(body, "mutation_id")
    result = await run_in_threadpool(
        admin_delete_record,
        ctx.db,
        request.path_params["name"],
        request.path_params["record_id"],
        base_rev=base_rev,
        mutation_id=mutation_id,
        actor=ADMIN_ACTOR,
    )
    return json_response(result)


async def admin_list_versions(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    limits = ctx.config.limits
    before_rev = parse_int_query(request, "before_rev", default=None, minimum=0)
    limit = parse_int_query(
        request,
        "limit",
        default=limits.admin_page_size,
        minimum=1,
        maximum=limits.admin_page_size_max,
    )
    assert limit is not None
    data = await run_in_threadpool(
        list_record_versions,
        ctx.db,
        request.path_params["name"],
        request.path_params["record_id"],
        before_rev=before_rev,
        limit=limit,
    )
    return json_response(data)


def _parse_rev_path(raw: str) -> int:
    if not _DIGITS_RE.match(raw):
        raise bad_request("版本号必须是非负整数", field="rev")
    return int(raw)


async def admin_get_version(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    rev = _parse_rev_path(request.path_params["rev"])
    version = await run_in_threadpool(
        get_record_version,
        ctx.db,
        request.path_params["name"],
        request.path_params["record_id"],
        rev,
    )
    return json_response({"version": version})


async def admin_restore(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    version_rev = _require_field(body, "version_rev")
    base_rev = _require_field(body, "base_rev")
    mutation_id = _require_field(body, "mutation_id")
    result = await run_in_threadpool(
        admin_restore_version,
        ctx.db,
        request.path_params["name"],
        request.path_params["record_id"],
        version_rev=version_rev,
        base_rev=base_rev,
        mutation_id=mutation_id,
        actor=ADMIN_ACTOR,
    )
    return json_response(result)


# ---------------------------------------------------------------------------
# clients
# ---------------------------------------------------------------------------


async def admin_list_clients(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    clients = await run_in_threadpool(list_clients, ctx.db)
    return json_response({"clients": [client.to_dict() for client in clients]})


async def admin_create_client(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    client, token = await run_in_threadpool(
        create_client,
        ctx.db,
        name=body.get("name"),
        kind=body.get("kind"),
        collections=body.get("collections"),
        expires_at=body.get("expires_at"),
    )
    return json_response({"client": client.to_dict(), "token": token}, status_code=201)


async def admin_revoke_client(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    client = await run_in_threadpool(revoke_client, ctx.db, request.path_params["client_id"])
    return json_response({"client": client.to_dict()})


async def admin_rotate_client(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    client, token = await run_in_threadpool(
        rotate_client, ctx.db, request.path_params["client_id"]
    )
    return json_response({"client": client.to_dict(), "token": token})


async def admin_update_client_expiry(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict) or "expires_at" not in body:
        raise bad_request("缺少 expires_at 字段", field="expires_at")
    client = await run_in_threadpool(
        update_client_expiry,
        ctx.db,
        request.path_params["client_id"],
        body.get("expires_at"),
    )
    return json_response({"client": client.to_dict()})


async def admin_delete_client(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    client_id = request.path_params["client_id"]
    await run_in_threadpool(delete_client, ctx.db, client_id)
    return json_response({"ok": True, "client_id": client_id})


# ---------------------------------------------------------------------------
# backups
# ---------------------------------------------------------------------------


async def admin_list_backups(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    items = [info.to_dict() for info in list_backups(ctx.config.paths.backups_dir)]
    return json_response({"backups": items})


async def admin_create_backup(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    backup_path = await run_in_threadpool(create_backup_and_record, ctx.config)
    info = backup_file_info(ctx.config.paths.backups_dir, backup_path.name)
    if info is None:  # pragma: no cover - defensive
        raise DomainError("internal_error", "备份已创建但无法读取其元数据", status=500)
    return json_response({"backup": info.to_dict()}, status_code=201)


async def admin_download_backup(request: Request) -> JSONResponse | FileResponse:
    ctx = _ctx(request)
    await require_admin(request)
    filename = request.path_params["filename"]
    if not is_valid_backup_name(filename) or "/" in filename or "\\" in filename:
        raise not_found("备份文件不存在")
    info = backup_file_info(ctx.config.paths.backups_dir, filename)
    if info is None:
        raise not_found("备份文件不存在")
    path = ctx.config.paths.backups_dir / filename
    return FileResponse(
        path,
        media_type="application/octet-stream",
        filename=filename,
        headers={"Cache-Control": "no-store"},
    )


def admin_routes() -> list[Route]:
    return [
        Route("/api/admin/login", login, methods=["POST"]),
        Route("/api/admin/password", change_password, methods=["POST"]),
        Route("/api/admin/session", session_info, methods=["GET"]),
        Route("/api/admin/logout", logout, methods=["POST"]),
        Route("/api/admin/overview", overview, methods=["GET"]),
        Route("/api/admin/settings", get_settings, methods=["GET"]),
        Route("/api/admin/apps", admin_list_hosted_apps, methods=["GET"]),
        Route("/api/admin/apps", admin_create_hosted_app, methods=["POST"]),
        Route("/api/admin/apps/{name}", admin_update_hosted_app, methods=["PUT"]),
        Route("/api/admin/apps/{name}", admin_delete_hosted_app, methods=["DELETE"]),
        Route("/api/admin/apps/{name}/rename", admin_rename_hosted_app, methods=["POST"]),
        Route("/api/admin/apps/{name}/metadata", admin_save_app_metadata, methods=["PUT"]),
        Route("/api/admin/audit", admin_audit_log, methods=["GET"]),
        Route("/api/admin/collections", admin_list_collections, methods=["GET"]),
        Route("/api/admin/collections", admin_create_collection, methods=["POST"]),
        Route("/api/admin/collections/{name}", admin_patch_collection, methods=["PATCH"]),
        Route("/api/admin/collections/{name}", admin_delete_collection, methods=["DELETE"]),
        Route(
            "/api/admin/collections/{name}/export",
            admin_export_collection,
            methods=["GET"],
        ),
        Route(
            "/api/admin/collections/{name}/import",
            admin_import_collection,
            methods=["POST"],
        ),
        Route("/api/admin/collections/{name}/records", admin_list_records, methods=["GET"]),
        Route(
            "/api/admin/collections/{name}/records/{record_id}",
            admin_get_record,
            methods=["GET"],
        ),
        Route(
            "/api/admin/collections/{name}/records/{record_id}",
            admin_put_record_endpoint,
            methods=["PUT"],
        ),
        Route(
            "/api/admin/collections/{name}/records/{record_id}/delete",
            admin_delete_record_endpoint,
            methods=["POST"],
        ),
        Route(
            "/api/admin/collections/{name}/records/{record_id}/versions",
            admin_list_versions,
            methods=["GET"],
        ),
        Route(
            "/api/admin/collections/{name}/records/{record_id}/versions/{rev}",
            admin_get_version,
            methods=["GET"],
        ),
        Route(
            "/api/admin/collections/{name}/records/{record_id}/restore",
            admin_restore,
            methods=["POST"],
        ),
        Route("/api/admin/clients", admin_list_clients, methods=["GET"]),
        Route("/api/admin/clients", admin_create_client, methods=["POST"]),
        Route("/api/admin/clients/{client_id}", admin_delete_client, methods=["DELETE"]),
        Route("/api/admin/clients/{client_id}/revoke", admin_revoke_client, methods=["POST"]),
        Route("/api/admin/clients/{client_id}/rotate", admin_rotate_client, methods=["POST"]),
        Route(
            "/api/admin/clients/{client_id}/expiry",
            admin_update_client_expiry,
            methods=["PATCH"],
        ),
        Route("/api/admin/backups", admin_list_backups, methods=["GET"]),
        Route("/api/admin/backups", admin_create_backup, methods=["POST"]),
        Route("/api/admin/backups/{filename}", admin_download_backup, methods=["GET"]),
    ]
