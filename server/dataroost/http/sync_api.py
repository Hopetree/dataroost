"""Synchronization API (``/api/v1/*``)."""

from __future__ import annotations

from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .. import PROTOCOL_VERSION, SERVER_VERSION, __version__
from ..domain.collections import create_collection, list_collections, validate_collection_name
from ..domain.errors import DomainError, bad_request, forbidden
from ..domain.records import process_batch, pull_changes
from ..domain.tokens import can_access_collection
from ..storage.db import get_head, get_tombstone_watermark
from .common import json_response, parse_int_query, read_json_body, require_client


async def health(_: Request) -> JSONResponse:
    return json_response({"status": "ok", "version": __version__})


async def branding(request: Request) -> JSONResponse:
    brand = request.app.state.ctx.config.branding
    return json_response({"name": brand.name, "description": brand.description})


def _server_meta(db: Any) -> tuple[int, int]:
    with db.read() as conn:
        return get_head(conn), get_tombstone_watermark(conn)


async def meta(request: Request) -> JSONResponse:
    ctx = request.app.state.ctx
    await require_client(request)
    head, watermark = await run_in_threadpool(_server_meta, ctx.db)
    limits = ctx.config.limits
    return json_response(
        {
            "protocol_version": PROTOCOL_VERSION,
            "server_version": SERVER_VERSION,
            "head": head,
            "tombstone_watermark": watermark,
            "limits": {
                "max_payload_bytes": limits.max_payload_bytes,
                "max_request_bytes": limits.max_request_bytes,
                "max_batch_items": limits.max_batch_items,
                "pull_page_size": limits.pull_page_size,
                "pull_page_size_max": limits.pull_page_size_max,
                "json_max_depth": limits.json_max_depth,
            },
        }
    )


def _list_accessible_collections(db: Any, allowed: list[str] | None) -> list[dict[str, Any]]:
    with db.read() as conn:
        collections = list_collections(conn)
    return [
        collection.to_dict()
        for collection in collections
        if allowed is None or collection.name in allowed
    ]


async def list_accessible_collections(request: Request) -> JSONResponse:
    ctx = request.app.state.ctx
    client = await require_client(request)
    items = await run_in_threadpool(_list_accessible_collections, ctx.db, client.collections)
    return json_response({"collections": items})


async def put_collection(request: Request) -> JSONResponse:
    ctx = request.app.state.ctx
    client = await require_client(request)
    name = request.path_params["name"]
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    validate_collection_name(name)
    if not can_access_collection(client, name):
        raise forbidden("当前 Token 无权访问该集合", details={"collection": name})
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    if "mode" not in body:
        raise bad_request("缺少 mode 字段", field="mode")
    mode = body["mode"]
    schema_version = body.get("schema_version", 1)
    collection, created = await run_in_threadpool(
        create_collection, ctx.db, name, mode, schema_version
    )
    return json_response(
        {"collection": collection.to_dict()}, status_code=201 if created else 200
    )


async def get_changes(request: Request) -> JSONResponse:
    ctx = request.app.state.ctx
    client = await require_client(request)
    name = request.path_params["name"]
    validate_collection_name(name)
    if not can_access_collection(client, name):
        raise forbidden("当前 Token 无权访问该集合", details={"collection": name})
    limits = ctx.config.limits
    since = parse_int_query(request, "since", default=0, minimum=0)
    until = parse_int_query(request, "until", default=None, minimum=0)
    limit = parse_int_query(
        request, "limit", default=limits.pull_page_size, minimum=1, maximum=limits.pull_page_size_max
    )
    assert since is not None and limit is not None
    result = await run_in_threadpool(
        pull_changes, ctx.db, name, since=since, until=until, limit=limit
    )
    return json_response(result)


async def post_batch(request: Request) -> JSONResponse:
    ctx = request.app.state.ctx
    client = await require_client(request)
    limits = ctx.config.limits
    body = await read_json_body(
        request,
        max_bytes=limits.max_request_bytes,
        max_depth=limits.json_max_depth + 16,
    )
    if not isinstance(body, dict) or not isinstance(body.get("mutations"), list):
        raise bad_request("请求体必须形如 {\"mutations\": [...]}", field="mutations")
    mutations = body["mutations"]
    if len(mutations) > limits.max_batch_items:
        raise DomainError(
            "invalid_request",
            f"单批最多 {limits.max_batch_items} 条 mutation",
            status=400,
            details={"max_batch_items": limits.max_batch_items, "received": len(mutations)},
        )
    results = await run_in_threadpool(
        process_batch,
        ctx.db,
        limits,
        client_id=client.id,
        allowed_collections=client.collections,
        mutations=mutations,
        request_id=request.state.request_id,
    )
    return json_response({"results": results})


def sync_routes() -> list[Route]:
    return [
        Route("/api/branding", branding, methods=["GET"]),
        Route("/api/v1/health", health, methods=["GET"]),
        Route("/api/v1/meta", meta, methods=["GET"]),
        Route("/api/v1/collections", list_accessible_collections, methods=["GET"]),
        Route("/api/v1/collections/{name}", put_collection, methods=["PUT"]),
        Route("/api/v1/collections/{name}/changes", get_changes, methods=["GET"]),
        Route("/api/v1/batch", post_batch, methods=["POST"]),
    ]
