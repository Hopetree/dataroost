"""Admin AI assistant API (``/api/admin/ai/*``)."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route

from ..domain.ai import (
    batch_delete_conversations,
    create_ai_prompt,
    delete_ai_prompt,
    delete_conversation,
    get_conversation,
    get_public_ai_settings,
    list_ai_prompts,
    query_conversations,
    resolve_action,
    run_chat_turn,
    save_ai_settings,
    update_ai_prompt,
    validate_chat_request,
)
from ..domain.errors import DomainError, bad_request
from ..domain.timeutil import now_iso
from ..logging_setup import format_log_value
from .common import json_response, parse_int_query, read_json_body, require_admin

STREAM_HEARTBEAT_SECONDS = 10.0


def _ctx(request: Request) -> Any:
    return request.app.state.ctx


def _ndjson_event(payload: dict[str, Any]) -> bytes:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (text + "\n").encode("utf-8")


def _ai_tls_info(config: Any) -> dict[str, Any]:
    return {
        "verify": config.ai.ssl_verify_enabled,
        "tls_verify": config.ai.tls_verify,
        "ca_file": config.ai.ca_file,
    }


async def ai_get_settings(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    settings = await run_in_threadpool(get_public_ai_settings, ctx.db)
    return json_response({"settings": settings, "tls": _ai_tls_info(ctx.config)})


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
    return json_response({"settings": settings, "tls": _ai_tls_info(ctx.config)})


async def ai_list_conversations(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    page = parse_int_query(request, "page", default=1, minimum=1) or 1
    page_size = parse_int_query(request, "page_size", default=20, minimum=1, maximum=100) or 20
    date_field = request.query_params.get("date_field") or "updated"
    pending_raw = request.query_params.get("pending")
    pending_only = False
    if pending_raw is not None and pending_raw != "":
        lowered = pending_raw.strip().lower()
        if lowered in ("1", "true", "yes"):
            pending_only = True
        elif lowered in ("0", "false", "no"):
            pending_only = False
        else:
            raise bad_request("pending 必须是 true 或 false", field="pending")
    data = await run_in_threadpool(
        query_conversations,
        ctx.db,
        q=request.query_params.get("q") or None,
        model=request.query_params.get("model") or None,
        date_field=date_field,
        date_from=request.query_params.get("date_from") or None,
        date_to=request.query_params.get("date_to") or None,
        pending_only=pending_only,
        page=page,
        page_size=page_size,
    )
    return json_response(data)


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


async def ai_batch_delete_conversations(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    result = await run_in_threadpool(batch_delete_conversations, ctx.db, body.get("ids"))
    return json_response({"ok": True, "deleted": result["deleted"]})


async def ai_list_prompts(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request)
    raw_enabled = request.query_params.get("enabled")
    enabled: bool | None = None
    if raw_enabled is not None and raw_enabled != "":
        lowered = raw_enabled.strip().lower()
        if lowered in ("1", "true", "yes"):
            enabled = True
        elif lowered in ("0", "false", "no"):
            enabled = False
        else:
            raise bad_request("enabled 必须是 true 或 false", field="enabled")
    prompts = await run_in_threadpool(list_ai_prompts, ctx.db, enabled=enabled)
    return json_response({"prompts": prompts})


async def ai_create_prompt(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    unknown = set(body) - {"title", "content", "enabled"}
    if unknown:
        raise bad_request(f"未知字段: {', '.join(sorted(unknown))}")
    if "title" not in body:
        raise bad_request("缺少 title 字段", field="title")
    if "content" not in body:
        raise bad_request("缺少 content 字段", field="content")
    prompt = await run_in_threadpool(
        create_ai_prompt,
        ctx.db,
        title=body["title"],
        content=body["content"],
        enabled=body.get("enabled", True),
    )
    return json_response({"prompt": prompt}, status_code=201)


async def ai_update_prompt(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    unknown = set(body) - {"title", "content", "enabled"}
    if unknown:
        raise bad_request(f"未知字段: {', '.join(sorted(unknown))}")
    if not body:
        raise bad_request("至少需要提供一个可更新字段: title、content 或 enabled")
    prompt = await run_in_threadpool(
        update_ai_prompt,
        ctx.db,
        request.path_params["prompt_id"],
        **body,
    )
    return json_response({"prompt": prompt})


async def ai_delete_prompt(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    prompt_id = request.path_params["prompt_id"]
    await run_in_threadpool(delete_ai_prompt, ctx.db, prompt_id)
    return json_response({"ok": True, "prompt_id": prompt_id})


async def _read_chat_body(request: Request, ctx: Any) -> tuple[Any, Any, Any]:
    body = await read_json_body(
        request,
        max_bytes=ctx.config.limits.max_request_bytes,
        max_depth=ctx.config.limits.json_max_depth + 16,
    )
    if not isinstance(body, dict):
        raise bad_request("请求体必须是 JSON 对象")
    if "message" not in body:
        raise bad_request("缺少 message 字段", field="message")
    return body.get("message"), body.get("conversation_id"), body.get("model")


async def ai_chat(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    message, conversation_id, model = await _read_chat_body(request, ctx)
    result = await run_in_threadpool(
        run_chat_turn,
        ctx.db,
        ctx.config,
        message=message,
        conversation_id=conversation_id,
        model=model,
        request_id=request.state.request_id,
    )
    return json_response(result)


async def ai_chat_stream(request: Request) -> StreamingResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    request_id = request.state.request_id
    request_state = request.state
    message, conversation_id, model = await _read_chat_body(request, ctx)
    # Validate before opening the stream so configuration/model/conversation
    # errors keep their regular HTTP 4xx JSON responses.
    validated = await run_in_threadpool(
        validate_chat_request,
        ctx.db,
        message=message,
        conversation_id=conversation_id,
        model=model,
    )
    resolved_model = validated["model"]

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
    stream_closed = threading.Event()
    stream_context: dict[str, Any] = {"conversation_id": conversation_id}

    def enqueue(event: dict[str, Any] | None) -> None:
        if event is not None and event.get("type") == "started":
            stream_context["conversation_id"] = event.get("conversation_id")
        if stream_closed.is_set():
            return
        try:
            loop.call_soon_threadsafe(queue.put_nowait, event)
        except RuntimeError:
            # Event loop already stopped during shutdown; the persisted turn is
            # still completed by the worker thread.
            pass

    def worker() -> None:
        try:
            result = run_chat_turn(
                ctx.db,
                ctx.config,
                message=message,
                conversation_id=conversation_id,
                model=model,
                on_event=enqueue,
                request_id=request_id,
            )
        except DomainError as exc:
            conversation_for_log = stream_context.get("conversation_id") or "-"
            log = ctx.logger.error if exc.status >= 500 else ctx.logger.warning
            log(
                "AI chat stream failed request_id=%s conversation_id=%s model=%s status=%d "
                "code=%s message=%s details=%s",
                request_id,
                conversation_for_log,
                resolved_model,
                exc.status,
                exc.code,
                exc.message,
                format_log_value(exc.details),
            )
            enqueue(
                {
                    "type": "error",
                    "error": {
                        "code": exc.code,
                        "message": exc.message,
                        "details": exc.details,
                        "status": exc.status,
                    },
                }
            )
        except Exception:
            ctx.logger.exception(
                "AI chat stream failed request_id=%s conversation_id=%s model=%s",
                request_id,
                stream_context.get("conversation_id") or "-",
                resolved_model,
            )
            enqueue(
                {
                    "type": "error",
                    "error": {
                        "code": "internal_error",
                        "message": "服务器内部错误",
                        "details": {},
                        "status": 500,
                    },
                }
            )
        else:
            enqueue({"type": "done", "result": result})
        finally:
            enqueue(None)

    worker_thread = threading.Thread(target=worker, name="dataroost-ai-chat", daemon=True)
    worker_thread.start()

    async def generate():
        started = time.monotonic()
        try:
            while True:
                try:
                    event = await asyncio.wait_for(
                        queue.get(), timeout=STREAM_HEARTBEAT_SECONDS
                    )
                except TimeoutError:
                    yield _ndjson_event(
                        {
                            "type": "heartbeat",
                            "ts": now_iso(),
                            "elapsed_ms": max(
                                int((time.monotonic() - started) * 1000), 0
                            ),
                        }
                    )
                    continue
                if event is None:
                    break
                if event.get("type") == "error":
                    error_payload = event.get("error")
                    if isinstance(error_payload, dict):
                        code = error_payload.get("code")
                        if isinstance(code, str) and code:
                            request_state.error_code = code
                yield _ndjson_event(event)
                if event.get("type") in ("done", "error"):
                    break
        finally:
            stream_closed.set()

    return StreamingResponse(
        generate(),
        media_type="application/x-ndjson; charset=utf-8",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


async def ai_confirm_action(request: Request) -> JSONResponse:
    ctx = _ctx(request)
    await require_admin(request, csrf=True)
    result = await run_in_threadpool(
        resolve_action,
        ctx.db,
        ctx.config,
        request.path_params["action_id"],
        confirm=True,
        request_id=request.state.request_id,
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
        request_id=request.state.request_id,
    )
    return json_response(result)


def ai_routes() -> list[Route]:
    return [
        Route("/api/admin/ai/settings", ai_get_settings, methods=["GET"]),
        Route("/api/admin/ai/settings", ai_put_settings, methods=["PUT"]),
        Route("/api/admin/ai/conversations", ai_list_conversations, methods=["GET"]),
        Route(
            "/api/admin/ai/conversations/batch-delete",
            ai_batch_delete_conversations,
            methods=["POST"],
        ),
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
        Route("/api/admin/ai/prompts", ai_list_prompts, methods=["GET"]),
        Route("/api/admin/ai/prompts", ai_create_prompt, methods=["POST"]),
        Route("/api/admin/ai/prompts/{prompt_id}", ai_update_prompt, methods=["PATCH"]),
        Route("/api/admin/ai/prompts/{prompt_id}", ai_delete_prompt, methods=["DELETE"]),
        Route("/api/admin/ai/chat", ai_chat, methods=["POST"]),
        Route("/api/admin/ai/chat/stream", ai_chat_stream, methods=["POST"]),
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
