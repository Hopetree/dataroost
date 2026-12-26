"""Admin AI assistant API (``/api/admin/ai/*``)."""

from __future__ import annotations

from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from ..domain.ai import (
    delete_conversation,
    get_conversation,
    get_public_ai_settings,
    list_conversations,
    resolve_action,
    run_chat_turn,
    save_ai_settings,
)
from ..domain.errors import bad_request
from .common import json_response, read_json_body, require_admin


def _ctx(request: Request) -> Any:
    return request.app.state.ctx


async def ai_get_settings(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    settings = await run_in_threadpool(get_public_ai_settings, ctx.db)
    return json_response({"settings": settings})


async def ai_put_settings(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    for field in ("base_url", "models", "default_model"):
        if field not in body:
            raise bad_request(f"缺少 {field} 字段", field=field)
    settings = await run_in_threadpool(
        save_ai_settings,
        ctx.db,
        base_url=body["base_url"],
        models=body["models"],
        default_model=body["default_model"],
        api_key=body["api_key"] if "api_key" in body else None,
    )
    return json_response({"settings": settings})


async def ai_list_conversations(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    conversations = await run_in_threadpool(list_conversations, ctx.db)
    return json_response({"conversations": conversations})


async def ai_get_conversation(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    detail = await run_in_threadpool(get_conversation, ctx.db, request.path_params["conversation_id"])
    return json_response(detail)


async def ai_delete_conversation(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    conversation_id = request.path_params["conversation_id"]
    await run_in_threadpool(delete_conversation, ctx.db, conversation_id)
    return json_response({"ok": True, "conversation_id": conversation_id})


async def ai_chat(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    if "message" not in body:
        raise bad_request("缺少 message 字段", field="message")
    result = await run_in_threadpool(
        run_chat_turn,
        ctx.db,
        ctx.config,
        message=body.get("message"),
        conversation_id=body.get("conversation_id"),
        model=body.get("model"),
    )
    return json_response(result)


async def ai_confirm_action(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    result = await run_in_threadpool(
        resolve_action,
        ctx.db,
        ctx.config,
        request.path_params["action_id"],
        confirm=True,
    )
    return json_response(result)


async def ai_cancel_action(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    result = await run_in_threadpool(
        resolve_action,
        ctx.db,
        ctx.config,
        request.path_params["action_id"],
        confirm=False,
    )
    return json_response(result)


def ai_routes() -> list[Route]:
    return [
        Route("/api/admin/ai/settings", ai_get_settings, methods=["GET"]),
        Route("/api/admin/ai/settings", ai_put_settings, methods=["PUT"]),
        Route("/api/admin/ai/conversations", ai_list_conversations, methods=["GET"]),
        Route(
            "/api/admin/ai/conversations/{conversation_id}",
            ai_get_conversation,
            methods=["GET"],
        ),
        Route(
            "/api/admin/ai/conversations/{conversation_id}",
            ai_delete_conversation,
            methods=["DELETE"],
        ),
        Route("/api/admin/ai/chat", ai_chat, methods=["POST"]),
        Route(
            "/api/admin/ai/actions/{action_id}/confirm",
            ai_confirm_action,
            methods=["POST"],
        ),
        Route(
            "/api/admin/ai/actions/{action_id}/cancel",
            ai_cancel_action,
            methods=["POST"],
        ),
    ]
