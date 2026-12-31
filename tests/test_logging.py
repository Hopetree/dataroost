from __future__ import annotations

import json
import logging
import logging.handlers
import re
import sqlite3
import stat
from pathlib import Path

import pytest
from starlette.routing import Route
from starlette.testclient import TestClient

from conftest import ADMIN_PASSWORD, BASE_URL, mutation
from dataroost.domain import records as records_domain
from dataroost.domain.errors import DomainError
from dataroost.domain.knowledge import search_platform_docs
from dataroost.logging_setup import (
    LOG_FILE_BACKUP_COUNT,
    LOG_FILE_MAX_BYTES,
    configure_logging,
    format_log_value,
)
from dataroost.maintenance import run_maintenance_once
from dataroost.storage.backups import BackupError

_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z INFO \[dataroost\.http\] "
)


def _remove_configured_handlers() -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_dataroost_handler", False):
            root.removeHandler(handler)
            handler.close()


@pytest.fixture(autouse=True)
def _cleanup_logging():
    root = logging.getLogger()
    previous_level = root.level
    httpx_logger = logging.getLogger("httpx")
    previous_httpx_level = httpx_logger.level
    httpx_logger.setLevel(logging.WARNING)
    yield
    _remove_configured_handlers()
    root.setLevel(previous_level)
    httpx_logger.setLevel(previous_httpx_level)


def _log_text(env) -> str:
    return (env.config.paths.logs_dir / "dataroost.log").read_text(encoding="utf-8")


def _stream_chat(env, *, message: str):
    events: list[dict] = []
    with env.client.stream(
        "POST",
        "/api/admin/ai/chat/stream",
        json={"message": message},
        headers=env.admin_client(),
    ) as response:
        request_id = response.headers.get("x-request-id", "")
        status = response.status_code
        for line in response.iter_lines():
            if line.strip():
                events.append(json.loads(line))
    return status, request_id, events


def _patch_ai_model(monkeypatch, fake):
    import dataroost.domain.ai as ai

    monkeypatch.setattr(ai, "_request_chat_completion", fake)


def _save_ai_settings(env) -> None:
    response = env.client.put(
        "/api/admin/ai/settings",
        json={
            "base_url": "http://model.local/v1",
            "api_key": "sk-logging-secret-key-9988",
            "models": ["model-a"],
            "default_model": "model-a",
        },
        headers=env.admin_client(),
    )
    assert response.status_code == 200, response.text


def test_logging_file_rotation_permissions_and_request_fields(env):
    logger = configure_logging(env.config, console=False)
    assert logger.name == "dataroost"
    handlers = [
        handler
        for handler in logging.getLogger().handlers
        if getattr(handler, "_dataroost_handler", False)
    ]
    file_handlers = [
        handler
        for handler in handlers
        if isinstance(handler, logging.handlers.RotatingFileHandler)
    ]
    assert len(file_handlers) == 1
    handler = file_handlers[0]
    assert handler.maxBytes == LOG_FILE_MAX_BYTES == 5 * 1024 * 1024
    assert handler.backupCount == LOG_FILE_BACKUP_COUNT == 5
    log_path = env.config.paths.logs_dir / "dataroost.log"
    assert handler.baseFilename == str(log_path)
    assert stat.S_IMODE(log_path.stat().st_mode) == 0o600

    response = env.client.get("/api/v1/health")
    assert response.status_code == 200
    request_id = response.headers["x-request-id"]
    text = _log_text(env)
    request_lines = [
        line for line in text.splitlines() if "GET /api/v1/health status=200" in line
    ]
    assert len(request_lines) == 1
    line = request_lines[0]
    assert _TIMESTAMP_RE.match(line)
    assert f"request_id={request_id}" in line
    assert "duration_ms=" in line
    assert "client=-" in line
    assert "remote=" in line
    assert "error_code=" not in line

    # Reconfiguring replaces managed handlers instead of duplicating log lines.
    configure_logging(env.config, console=False)
    managed = [
        item
        for item in logging.getLogger().handlers
        if getattr(item, "_dataroost_handler", False)
    ]
    assert len(managed) == 1


def test_domain_error_logging_includes_code_details_and_request_id(env, monkeypatch):
    configure_logging(env.config, console=False)
    import dataroost.http.ai_api as ai_api

    def failing_chat_turn(*_args, **_kwargs):
        raise DomainError(
            "boom_error",
            "内部处理失败",
            status=500,
            details={"phase": "test", "retryable": False},
        )

    monkeypatch.setattr(ai_api, "run_chat_turn", failing_chat_turn)
    secret_body = "TOP_SECRET_CHAT_BODY_123456"
    response = env.client.post(
        "/api/admin/ai/chat",
        json={"message": secret_body},
        headers=env.admin_client(),
    )
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "boom_error"
    request_id = response.headers["x-request-id"]

    # Expected 4xx errors set error_code in the request line without error-level noise.
    not_found = env.client.get(
        "/api/admin/ai/conversations/conv_missing",
        headers=env.admin_client(),
    )
    assert not_found.status_code == 404

    text = _log_text(env)
    error_lines = [line for line in text.splitlines() if "request domain error" in line]
    assert len(error_lines) == 1
    assert "status=500" in error_lines[0]
    assert "code=boom_error" in error_lines[0]
    assert "message=内部处理失败" in error_lines[0]
    assert 'details={"phase":"test","retryable":false}' in error_lines[0]
    assert f"request_id={request_id}" in error_lines[0]
    assert "POST /api/admin/ai/chat status=500" in text
    assert "error_code=boom_error" in text
    assert "GET /api/admin/ai/conversations/conv_missing status=404" in text
    assert "error_code=not_found" in text
    assert not any("request domain error" in line and "404" in line for line in text.splitlines())
    assert secret_body not in text


def test_unhandled_exception_logs_traceback_and_request_id(env):
    configure_logging(env.config, console=False)

    async def boom(_request):
        raise RuntimeError("boom-secret-exception")

    env.app.router.routes.append(Route("/boom", boom))
    with TestClient(env.app, base_url=BASE_URL, raise_server_exceptions=False) as client:
        response = client.get("/boom?secret=query-secret")
    assert response.status_code == 500
    request_id = response.headers["x-request-id"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.json()["error"]["code"] == "internal_error"
    text = _log_text(env)
    assert "unhandled error method=GET path=/boom" in text
    assert f"request_id={request_id}" in text
    assert "RuntimeError: boom-secret-exception" in text
    assert "GET /boom status=500" in text
    assert f"request_id={request_id}" in text
    assert "error_code=internal_error" in text
    assert "query-secret" not in text


def test_logs_do_not_contain_passwords_tokens_cookies_or_api_keys(env):
    configure_logging(env.config, console=False)
    wrong_password = "wrong-password-SECRET-111"
    wrong = env.client.post("/api/admin/login", json={"password": wrong_password})
    assert wrong.status_code == 401
    headers = env.admin_client()
    session_cookie = env.client.cookies.get("dataroost_session")
    assert session_cookie

    env.create_collection("todo.tasks", "doc")
    client, token = env.create_client(name="log-secret-client")
    meta = env.client.get("/api/v1/meta", headers=env.auth(token))
    assert meta.status_code == 200
    settings = env.client.put(
        "/api/admin/ai/settings",
        json={
            "base_url": "http://model.local/v1",
            "api_key": "sk-SECRET-API-KEY-777",
            "models": ["m1"],
            "default_model": "m1",
        },
        headers=headers,
    )
    assert settings.status_code == 200

    text = _log_text(env)
    for secret in (
        wrong_password,
        ADMIN_PASSWORD,
        session_cookie,
        token,
        "sk-SECRET-API-KEY-777",
    ):
        assert secret not in text
    assert "GET /api/v1/meta status=200" in text
    assert f"client={client['id']}" in text


def test_sync_batch_database_error_is_logged_with_request_context(env, monkeypatch, caplog):
    env.create_collection("todo.tasks", "doc")
    client, token = env.create_client()
    caplog.set_level(logging.INFO)

    def failing_apply(*_args, **_kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(records_domain, "apply_sync_mutation", failing_apply)
    response = env.client.post(
        "/api/v1/batch",
        json={
            "mutations": [
                mutation(
                    "m-log-00000001",
                    collection="todo.tasks",
                    record_id="r-log",
                    payload={"v": 1},
                )
            ]
        },
        headers=env.auth(token),
    )
    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["status"] == "error"
    assert result["error"]["code"] == "internal_error"
    assert result["error"]["retryable"] is True
    request_id = response.headers["x-request-id"]

    record = next(
        item
        for item in caplog.records
        if item.name == "dataroost.records" and "sync batch database error" in item.getMessage()
    )
    message = record.getMessage()
    assert f"request_id={request_id}" in message
    assert f"client_id={client['id']}" in message
    assert "mutation_id=m-log-00000001" in message
    assert "collection=todo.tasks" in message
    assert "record_id=r-log" in message
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None
    assert "database is locked" in str(record.exc_info[1])


def test_sync_batch_catches_non_operational_sqlite_errors_per_item(
    env, monkeypatch, caplog
):
    env.create_collection("todo.tasks", "doc")
    _, token = env.create_client()
    caplog.set_level(logging.INFO)

    def failing_apply(*_args, **_kwargs):
        raise sqlite3.IntegrityError("UNIQUE constraint failed")

    monkeypatch.setattr(records_domain, "apply_sync_mutation", failing_apply)
    response = env.client.post(
        "/api/v1/batch",
        json={
            "mutations": [
                mutation(
                    "m-log-00000002",
                    collection="todo.tasks",
                    record_id="r-log-2",
                    payload={"v": 1},
                )
            ]
        },
        headers=env.auth(token),
    )
    assert response.status_code == 200
    result = response.json()["results"][0]
    assert result["status"] == "error"
    assert result["error"]["code"] == "internal_error"
    assert result["error"]["retryable"] is False
    assert "数据库操作失败" in result["error"]["message"]
    record = next(
        item
        for item in caplog.records
        if item.name == "dataroost.records" and "sync batch database error" in item.getMessage()
    )
    assert "error_type=IntegrityError" in record.getMessage()
    assert record.exc_info is not None
    assert "UNIQUE constraint failed" in str(record.exc_info[1])


def test_ai_chat_logs_summary_tool_failures_and_upstream_errors_without_content(
    env, monkeypatch, caplog
):
    _save_ai_settings(env)
    caplog.set_level(logging.INFO)
    responses = [
        {
            "role": "assistant",
            "content": "SECRET_ASSISTANT_THINKING",
            "tool_calls": [
                {
                    "id": "call_bad",
                    "type": "function",
                    "function": {
                        "name": "unknown_tool",
                        "arguments": json.dumps(
                            {"query": "SECRET_TOOL_ARGUMENT"}, ensure_ascii=False
                        ),
                    },
                }
            ],
        },
        {"role": "assistant", "content": "SECRET_FINAL_ANSWER"},
    ]

    def fake_model(_settings, _model, _messages, _tools, config=None):
        return responses.pop(0)

    _patch_ai_model(monkeypatch, fake_model)
    secret_message = "SECRET_USER_MESSAGE_555"
    status, request_id, events = _stream_chat(env, message=secret_message)
    assert status == 200
    assert events[-1]["type"] == "done"
    conversation_id = events[0]["conversation_id"]

    ai_records = [item for item in caplog.records if item.name == "dataroost.ai"]
    tool_failure = next(
        item for item in ai_records if "AI tool call failed" in item.getMessage()
    )
    tool_message = tool_failure.getMessage()
    assert f"request_id={request_id}" in tool_message
    assert f"conversation_id={conversation_id}" in tool_message
    assert "round=1" in tool_message
    assert "tool=unknown_tool" in tool_message
    assert "code=unknown_tool" in tool_message
    assert tool_failure.levelno == logging.WARNING

    completed = next(
        item for item in ai_records if "AI chat completed" in item.getMessage()
    )
    completed_message = completed.getMessage()
    assert f"request_id={request_id}" in completed_message
    assert f"conversation_id={conversation_id}" in completed_message
    assert "model=model-a" in completed_message
    assert "rounds=2" in completed_message
    assert "tools=1" in completed_message
    assert "tool_errors=1" in completed_message
    assert "pending_actions=0" in completed_message
    assert "duration_ms=" in completed_message
    all_ai_text = "\n".join(item.getMessage() for item in ai_records)
    assert secret_message not in all_ai_text
    assert "SECRET_TOOL_ARGUMENT" not in all_ai_text
    assert "SECRET_ASSISTANT_THINKING" not in all_ai_text
    assert "SECRET_FINAL_ANSWER" not in all_ai_text
    assert "sk-logging-secret-key-9988" not in all_ai_text

    # Unexpected upstream failures in the streaming worker are logged with context and
    # reflected in the request summary line even though HTTP headers were already sent.
    def failing_model(*_args, **_kwargs):
        raise DomainError(
            "ai_upstream_error",
            "模型接口请求失败",
            status=502,
            details={"upstream_status": 500},
        )

    _patch_ai_model(monkeypatch, failing_model)
    status2, request_id2, events2 = _stream_chat(env, message="SECRET_FAILED_MESSAGE")
    assert status2 == 200
    assert events2[-1]["type"] == "error"
    stream_failure = next(
        item
        for item in caplog.records
        if item.getMessage().startswith("AI chat stream failed")
        and f"request_id={request_id2}" in item.getMessage()
    )
    failure_message = stream_failure.getMessage()
    assert f"conversation_id={events2[0]['conversation_id']}" in failure_message
    assert "model=model-a" in failure_message
    assert "status=502" in failure_message
    assert "code=ai_upstream_error" in failure_message
    assert 'details={"upstream_status":500}' in failure_message
    assert "SECRET_FAILED_MESSAGE" not in failure_message
    request_line = next(
        item
        for item in caplog.records
        if item.name == "dataroost.http"
        and "POST /api/admin/ai/chat/stream status=200" in item.getMessage()
        and f"request_id={request_id2}" in item.getMessage()
    )
    assert f"request_id={request_id2}" in request_line.getMessage()
    assert "error_code=ai_upstream_error" in request_line.getMessage()


def test_maintenance_backup_failure_and_knowledge_warning_logs(
    env, monkeypatch, caplog, tmp_path: Path
):
    caplog.set_level(logging.INFO)

    def failing_backup(*_args, **_kwargs):
        raise BackupError("disk full")

    monkeypatch.setattr(
        "dataroost.maintenance.create_backup_and_record", failing_backup
    )
    result = run_maintenance_once(env.config, logging.getLogger("dataroost.app"))
    assert result["backup"] is None
    record = next(
        item
        for item in caplog.records
        if item.name == "dataroost.app" and "自动备份失败" in item.getMessage()
    )
    assert "disk full" in record.getMessage()
    assert record.exc_info is not None
    assert "disk full" in str(record.exc_info[1])

    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "runbook.md").write_bytes(b"\xff\xfe\x00invalid-utf8")
    search_result = search_platform_docs("tls", base_dir=tmp_path)
    assert search_result["results"] == []
    knowledge_messages = [
        item.getMessage()
        for item in caplog.records
        if item.name == "dataroost.knowledge"
    ]
    assert any("跳过无法读取的平台文档" in message for message in knowledge_messages)
    assert any("source=RUNBOOK" in message for message in knowledge_messages)
    assert any("平台知识文档索引为空" in message for message in knowledge_messages)


def test_format_log_value_is_bounded():
    small = format_log_value({"b": 1, "a": "x"})
    assert small == '{"a":"x","b":1}'
    large = format_log_value({"text": "x" * 2000}, limit=80)
    assert len(large) == 81
    assert large.endswith("…")


def test_corrupted_admin_password_record_logs_exception(env, caplog):
    caplog.set_level(logging.ERROR)
    with env.db.write() as conn:
        conn.execute("UPDATE admin SET salt = 'not-hex-data' WHERE id = 1")
    response = env.client.post("/api/admin/login", json={"password": "whatever-password"})
    assert response.status_code == 401
    record = next(
        item
        for item in caplog.records
        if item.name == "dataroost.admin" and "管理员密码校验数据损坏" in item.getMessage()
    )
    assert record.exc_info is not None
    assert "whatever-password" not in record.getMessage()
