"""AI assistant tests: model settings, tool loop, pending actions and CRUD resources."""

from __future__ import annotations

import io
import json
import ssl
import urllib.error
from dataclasses import replace

import pytest

import dataroost.domain.ai as ai
from dataroost.config import AiConfig
from dataroost.domain.errors import DomainError

BASE_URL = "http://model.local/v1"


def _save_settings(env, **overrides):
    body = {
        "base_url": BASE_URL,
        "api_key": "test-secret-key-1234",
        "models": ["model-a", "model-b"],
        "default_model": "model-a",
    }
    body.update(overrides)
    response = env.client.put("/api/admin/ai/settings", json=body, headers=env.admin_client())
    assert response.status_code == 200, response.text
    return response.json()["settings"]


def _assistant_text(content: str) -> dict:
    return {"role": "assistant", "content": content}


def _assistant_tool_calls(calls: list[tuple[str, dict]], content: str | None = None) -> dict:
    return {
        "role": "assistant",
        "content": content,
        "tool_calls": [
            {
                "id": f"call_{index}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
            }
            for index, (name, args) in enumerate(calls)
        ],
    }


class FakeModel:
    def __init__(self, responses: list[dict | Exception]) -> None:
        self.responses = list(responses)
        self.calls: list[dict] = []

    def __call__(self, settings, model, messages, tools, config=None):
        self.calls.append(
            {
                "settings": dict(settings),
                "config": config,
                "model": model,
                "messages": json.loads(json.dumps(messages)),
                "tools": tools,
            }
        )
        if not self.responses:
            raise AssertionError("unexpected extra model call")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def _patch_model(monkeypatch, *responses):
    fake = FakeModel(list(responses))
    monkeypatch.setattr(ai, "_request_chat_completion", fake)
    return fake


def _chat(env, *, message="你好", conversation_id=None, model=None):
    body = {"message": message}
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    if model is not None:
        body["model"] = model
    return env.client.post("/api/admin/ai/chat", json=body, headers=env.admin_client())


def _insert_conversation(env, conversation_id: str = "conv_test_0001") -> str:
    now = ai.now_iso()
    with env.db.write() as conn:
        conn.execute(
            "INSERT INTO ai_conversations(id, title, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (conversation_id, "测试对话", "model-a", now, now),
        )
    return conversation_id


def _confirm(env, action_id: str):
    return env.client.post(
        f"/api/admin/ai/actions/{action_id}/confirm", headers=env.admin_client()
    )


def _cancel(env, action_id: str):
    return env.client.post(
        f"/api/admin/ai/actions/{action_id}/cancel", headers=env.admin_client()
    )


def test_ai_endpoints_require_init_and_auth(make_env):
    env = make_env(init_admin=False)
    assert env.client.get("/api/admin/ai/settings").status_code == 503
    env = make_env()
    for method, path in [
        ("GET", "/api/admin/ai/settings"),
        ("GET", "/api/admin/ai/conversations"),
        ("GET", "/api/admin/ai/prompts"),
        ("POST", "/api/admin/ai/chat"),
        ("POST", "/api/admin/ai/chat/stream"),
    ]:
        response = env.client.request(method, path, json={} if method == "POST" else None)
        assert response.status_code == 401, (path, response.text)


def test_ai_settings_validation_masking_and_updates(env):
    settings = env.client.get("/api/admin/ai/settings", headers=env.admin_client())
    assert settings.status_code == 200
    data = settings.json()["settings"]
    assert data == {
        "configured": False,
        "base_url": "",
        "api_key_configured": False,
        "api_key_masked": "",
        "models": [],
        "default_model": "",
        "updated_at": None,
    }

    # CSRF is required for writes.
    no_csrf = env.client.put(
        "/api/admin/ai/settings",
        json={"base_url": BASE_URL, "models": ["m1"], "default_model": "m1"},
    )
    assert no_csrf.status_code == 403

    invalid_bodies = [
        {"base_url": "", "models": ["m1"], "default_model": "m1"},
        {"base_url": "ftp://host/v1", "models": ["m1"], "default_model": "m1"},
        {"base_url": "http://host/v1?x=1", "models": ["m1"], "default_model": "m1"},
        {"base_url": BASE_URL, "models": [], "default_model": "m1"},
        {"base_url": BASE_URL, "models": ["m1"], "default_model": "m2"},
        {"base_url": BASE_URL, "models": [""], "default_model": ""},
        {"base_url": BASE_URL, "models": "m1", "default_model": "m1"},
    ]
    for body in invalid_bodies:
        response = env.client.put("/api/admin/ai/settings", json=body, headers=env.admin_client())
        assert response.status_code == 400, (body, response.text)

    saved = _save_settings(
        env,
        base_url=BASE_URL + "/",
        models=["model-a", "model-a", "model-b"],
        default_model="model-a",
    )
    assert saved == {
        "configured": True,
        "base_url": BASE_URL,
        "api_key_configured": True,
        "api_key_masked": "••••1234",
        "models": ["model-a", "model-b"],
        "default_model": "model-a",
        "updated_at": saved["updated_at"],
    }
    raw = env.client.get("/api/admin/ai/settings", headers=env.admin_client()).text
    assert "test-secret-key-1234" not in raw

    # Omitting api_key keeps the stored key.
    kept = _save_settings(env, default_model="model-b", api_key=None)
    assert kept["api_key_configured"] is True
    assert kept["api_key_masked"] == "••••1234"
    assert kept["default_model"] == "model-b"

    # Explicit empty string clears the key.
    cleared = _save_settings(env, api_key="")
    assert cleared["api_key_configured"] is False
    assert cleared["api_key_masked"] == ""
    internal = ai.get_ai_settings(env.db)
    assert internal is not None and internal["api_key"] == ""


def test_chat_requires_configuration_and_valid_model(env):
    response = _chat(env)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "ai_not_configured"

    _save_settings(env)
    response = _chat(env, model="not-configured")
    assert response.status_code == 400
    assert response.json()["error"]["details"]["field"] == "model"

    response = env.client.post("/api/admin/ai/chat", json={"message": "  "}, headers=env.admin_client())
    assert response.status_code == 400

    # Streaming chat validates before opening the stream and requires CSRF.
    no_csrf_body = env.client.post("/api/admin/ai/chat/stream", json={"message": "hi"})
    assert no_csrf_body.status_code == 403
    invalid_model = env.client.post(
        "/api/admin/ai/chat/stream",
        json={"message": "hi", "model": "not-configured"},
        headers=env.admin_client(),
    )
    assert invalid_model.status_code == 400
    assert invalid_model.json()["error"]["details"]["field"] == "model"
    missing_conversation = env.client.post(
        "/api/admin/ai/chat/stream",
        json={"message": "hi", "conversation_id": "conv_missing"},
        headers=env.admin_client(),
    )
    assert missing_conversation.status_code == 404


def test_chat_with_read_tools_context_history_and_conversation_lifecycle(env, monkeypatch):
    _save_settings(env)
    env.create_collection("todo.tasks", "doc")
    headers = env.admin_client()
    put = env.client.put(
        "/api/admin/collections/todo.tasks/records/task-1",
        json={"base_rev": 0, "payload": {"title": "hello ai"}, "mutation_id": "put-0000-1001"},
        headers=headers,
    )
    assert put.status_code == 200

    fake = _patch_model(
        monkeypatch,
        _assistant_tool_calls(
            [
                ("list_collections", {}),
                ("get_record", {"collection": "todo.tasks", "id": "task-1"}),
            ]
        ),
        _assistant_text("记录 task-1 的标题是 hello ai"),
    )
    response = _chat(env, message="查看一下 task-1")
    assert response.status_code == 200, response.text
    data = response.json()
    conversation_id = data["conversation"]["id"]
    assert conversation_id.startswith("conv_")
    assert data["conversation"]["title"] == "查看一下 task-1"
    assert data["model"] == "model-a"
    assert data["assistant_message"]["content"] == "记录 task-1 的标题是 hello ai"
    assert data["pending_actions"] == []
    assert data["user_message"]["role"] == "user"

    assert len(fake.calls) == 2
    first = fake.calls[0]
    assert first["model"] == "model-a"
    assert first["settings"]["api_key"] == "test-secret-key-1234"
    assert first["messages"][0]["role"] == "system"
    assert first["messages"][-1] == {"role": "user", "content": "查看一下 task-1"}
    tool_names = {tool["function"]["name"] for tool in first["tools"]}
    assert {"get_record", "put_record", "list_records", "create_client"} <= tool_names

    second_messages = fake.calls[1]["messages"]
    tool_messages = [item for item in second_messages if item["role"] == "tool"]
    assert len(tool_messages) == 2
    collections_result = json.loads(tool_messages[0]["content"])
    assert collections_result["ok"] is True
    assert collections_result["result"]["collections"][0]["name"] == "todo.tasks"
    record_result = json.loads(tool_messages[1]["content"])
    assert record_result["ok"] is True
    assert record_result["result"]["record"]["payload"] == {"title": "hello ai"}

    listed = env.client.get("/api/admin/ai/conversations", headers=headers)
    assert listed.status_code == 200
    conversations = listed.json()["conversations"]
    assert conversations[0]["id"] == conversation_id
    assert conversations[0]["message_count"] == 2

    detail = env.client.get(f"/api/admin/ai/conversations/{conversation_id}", headers=headers)
    assert detail.status_code == 200
    detail_data = detail.json()
    assert [item["role"] for item in detail_data["messages"]] == ["user", "assistant"]
    assert detail_data["messages"][1]["content"] == "记录 task-1 的标题是 hello ai"
    assert detail_data["pending_actions"] == []

    # Second turn uses history and an explicitly selected model from the configured list.
    fake2 = _patch_model(monkeypatch, _assistant_text("继续回答"))
    second = _chat(env, message="继续", conversation_id=conversation_id, model="model-b")
    assert second.status_code == 200, second.text
    assert second.json()["model"] == "model-b"
    sent_messages = fake2.calls[0]["messages"]
    assert [item["role"] for item in sent_messages[:3]] == ["system", "user", "assistant"]
    assert sent_messages[1]["content"] == "查看一下 task-1"
    assert sent_messages[2]["content"] == "记录 task-1 的标题是 hello ai"
    assert sent_messages[-1] == {"role": "user", "content": "继续"}
    assert env.client.get(f"/api/admin/ai/conversations/{conversation_id}", headers=headers).json()["conversation"]["model"] == "model-b"

    # Delete conversation (needs CSRF) and cascade messages.
    assert env.client.delete(f"/api/admin/ai/conversations/{conversation_id}").status_code == 403
    deleted = env.client.delete(
        f"/api/admin/ai/conversations/{conversation_id}", headers=headers
    )
    assert deleted.status_code == 200
    assert env.client.get(f"/api/admin/ai/conversations/{conversation_id}", headers=headers).status_code == 404
    assert env.client.get("/api/admin/ai/conversations", headers=headers).json()["conversations"] == []


def test_tool_errors_are_returned_to_model_instead_of_failing_chat(env, monkeypatch):
    _save_settings(env)
    fake = _patch_model(
        monkeypatch,
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "bad1", "type": "function", "function": {"name": "unknown_tool", "arguments": "{}"}},
                {"id": "bad2", "type": "function", "function": {"name": "get_record", "arguments": "{not-json"}},
                {
                    "id": "bad3",
                    "type": "function",
                    "function": {
                        "name": "get_record",
                        "arguments": json.dumps({"collection": "missing", "id": "x"}),
                    },
                },
            ],
        },
        _assistant_text("工具调用有误，已反馈"),
    )
    response = _chat(env, message="测试错误")
    assert response.status_code == 200, response.text
    assert response.json()["assistant_message"]["content"] == "工具调用有误，已反馈"
    tool_messages = [item for item in fake.calls[1]["messages"] if item["role"] == "tool"]
    assert len(tool_messages) == 3
    assert json.loads(tool_messages[0]["content"])["error"]["code"] == "unknown_tool"
    assert json.loads(tool_messages[1]["content"])["error"]["code"] == "invalid_tool_arguments"
    assert json.loads(tool_messages[2]["content"])["error"]["code"] == "not_found"


def test_pending_write_action_confirm_cancel_and_optimistic_lock(env, monkeypatch):
    _save_settings(env)
    env.create_collection("todo.tasks", "doc")
    headers = env.admin_client()

    fake = _patch_model(
        monkeypatch,
        _assistant_tool_calls(
            [
                (
                    "put_record",
                    {
                        "collection": "todo.tasks",
                        "id": "task-2",
                        "base_rev": 0,
                        "payload": {"title": "created via ai"},
                    },
                )
            ]
        ),
        _assistant_text("已生成创建记录 task-2 的待确认操作，请确认。"),
    )
    response = _chat(env, message="创建 task-2")
    assert response.status_code == 200, response.text
    data = response.json()
    conversation_id = data["conversation"]["id"]
    assert len(data["pending_actions"]) == 1
    action = data["pending_actions"][0]
    assert action["status"] == "pending"
    assert action["tool_name"] == "put_record"
    assert action["summary"].startswith("写入记录 todo.tasks/task-2")

    # The model saw only a pending confirmation result; nothing was written yet.
    tool_message = [m for m in fake.calls[1]["messages"] if m["role"] == "tool"][0]
    tool_payload = json.loads(tool_message["content"])
    assert tool_payload["status"] == "pending_confirmation"
    assert tool_payload["action_id"] == action["id"]
    assert env.record("todo.tasks", "task-2") is None

    detail = env.client.get(f"/api/admin/ai/conversations/{conversation_id}", headers=headers).json()
    assert detail["pending_actions"][0]["status"] == "pending"

    # Confirm requires CSRF and executes exactly once.
    assert env.client.post(f"/api/admin/ai/actions/{action['id']}/confirm").status_code == 403
    confirmed = _confirm(env, action["id"])
    assert confirmed.status_code == 200, confirmed.text
    confirmed_data = confirmed.json()
    assert confirmed_data["action"]["status"] == "executed"
    assert confirmed_data["result"]["status"] == "applied"
    record = env.record("todo.tasks", "task-2")
    assert record is not None and record["payload"] == {"title": "created via ai"}
    assert record["updated_by"] == "ai"
    assert record["rev"] == 1

    again = _confirm(env, action["id"])
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "ai_action_not_pending"

    # Cancel path leaves record untouched.
    _patch_model(
        monkeypatch,
        _assistant_tool_calls(
            [("delete_record", {"collection": "todo.tasks", "id": "task-2", "base_rev": 1})]
        ),
        _assistant_text("已生成删除记录的待确认操作。"),
    )
    cancelled_chat = _chat(env, message="删除 task-2", conversation_id=conversation_id)
    assert cancelled_chat.status_code == 200
    cancel_action = cancelled_chat.json()["pending_actions"][0]
    assert _cancel(env, cancel_action["id"]).json()["action"]["status"] == "cancelled"
    assert _confirm(env, cancel_action["id"]).status_code == 409
    assert env.record("todo.tasks", "task-2")["deleted"] is False

    # Stale base_rev: confirmation fails with 409 rev_mismatch and marks action failed.
    _patch_model(
        monkeypatch,
        _assistant_tool_calls(
            [
                (
                    "put_record",
                    {
                        "collection": "todo.tasks",
                        "id": "task-2",
                        "base_rev": 0,
                        "payload": {"title": "stale"},
                    },
                )
            ]
        ),
        _assistant_text("已生成更新操作。"),
    )
    stale_chat = _chat(env, message="更新 task-2", conversation_id=conversation_id)
    stale_action = stale_chat.json()["pending_actions"][0]
    failed = _confirm(env, stale_action["id"])
    assert failed.status_code == 409
    assert failed.json()["error"]["code"] == "rev_mismatch"
    assert failed.json()["current"]["rev"] == 1
    assert env.record("todo.tasks", "task-2")["payload"] == {"title": "created via ai"}
    detail = env.client.get(f"/api/admin/ai/conversations/{conversation_id}", headers=headers).json()
    by_id = {item["id"]: item for item in detail["pending_actions"]}
    assert by_id[stale_action["id"]]["status"] == "failed"
    assert by_id[stale_action["id"]]["error"]["code"] == "rev_mismatch"


def test_ai_crud_actions_for_resources(env):
    env.create_collection("todo.tasks", "doc")
    conv_id = _insert_conversation(env)

    # Collections: create and update schema_version through pending actions.
    created = ai.propose_action(
        env.db, conv_id, "create_collection", {"name": "notes.docs", "mode": "kv", "schema_version": 1}
    )
    assert _confirm(env, created["id"]).status_code == 200
    updated = ai.propose_action(
        env.db, conv_id, "update_collection", {"name": "notes.docs", "schema_version": 3}
    )
    updated_response = _confirm(env, updated["id"])
    assert updated_response.status_code == 200
    assert updated_response.json()["result"]["collection"]["schema_version"] == 3
    assert ai._execute_read_tool(env.db, env.config, "get_collection", {"name": "notes.docs"})["collection"]["schema_version"] == 3
    assert ai._execute_read_tool(env.db, env.config, "list_collections", {})["collections"]

    temp_created = ai.propose_action(
        env.db, conv_id, "create_collection", {"name": "notes.temp", "mode": "kv"}
    )
    assert _confirm(env, temp_created["id"]).status_code == 200
    temp_deleted = ai.propose_action(
        env.db, conv_id, "delete_collection", {"name": "notes.temp"}
    )
    temp_deleted_response = _confirm(env, temp_deleted["id"])
    assert temp_deleted_response.status_code == 200
    assert temp_deleted_response.json()["result"]["ok"] is True
    assert "notes.temp" not in [
        item["name"]
        for item in ai._execute_read_tool(env.db, env.config, "list_collections", {})["collections"]
    ]

    # Records: create/update/versions/restore/delete.
    put1 = ai.propose_action(
        env.db,
        conv_id,
        "put_record",
        {"collection": "notes.docs", "id": "n1", "base_rev": 0, "payload": {"v": 1}},
    )
    assert _confirm(env, put1["id"]).status_code == 200
    put2 = ai.propose_action(
        env.db,
        conv_id,
        "put_record",
        {"collection": "notes.docs", "id": "n1", "base_rev": 1, "payload": {"v": 2}},
    )
    assert _confirm(env, put2["id"]).status_code == 200
    versions = ai._execute_read_tool(
        env.db, env.config, "list_record_versions", {"collection": "notes.docs", "id": "n1"}
    )
    assert [item["rev"] for item in versions["items"]] == [2, 1]
    version = ai._execute_read_tool(
        env.db, env.config, "get_record_version", {"collection": "notes.docs", "id": "n1", "rev": 1}
    )
    assert version["version"]["payload"] == {"v": 1}
    restore = ai.propose_action(
        env.db,
        conv_id,
        "restore_record_version",
        {"collection": "notes.docs", "id": "n1", "version_rev": 1, "base_rev": 2},
    )
    restore_response = _confirm(env, restore["id"])
    assert restore_response.status_code == 200
    assert restore_response.json()["result"]["record"]["payload"] == {"v": 1}
    assert restore_response.json()["result"]["rev"] == 3

    listed = ai._execute_read_tool(
        env.db, env.config, "list_records", {"collection": "notes.docs", "q": "n", "limit": 10}
    )
    assert listed["total"] == 1
    fetched = ai._execute_read_tool(
        env.db, env.config, "get_record", {"collection": "notes.docs", "id": "n1"}
    )
    assert fetched["record"]["rev"] == 3

    delete = ai.propose_action(
        env.db, conv_id, "delete_record", {"collection": "notes.docs", "id": "n1", "base_rev": 3}
    )
    assert _confirm(env, delete["id"]).status_code == 200
    tombstoned = ai._execute_read_tool(
        env.db, env.config, "list_records", {"collection": "notes.docs", "deleted": "only"}
    )
    assert tombstoned["total"] == 1

    # Hosted apps: read + update metadata.
    app_dir = env.config.paths.apps_dir / "todo"
    app_dir.mkdir(parents=True)
    (app_dir / "index.html").write_text("<html><head><title>Todo</title></head></html>", encoding="utf-8")
    apps = ai._execute_read_tool(env.db, env.config, "list_hosted_apps", {})
    assert apps["apps"][0]["name"] == "todo"
    assert ai._execute_read_tool(env.db, env.config, "get_hosted_app", {"name": "todo"})["app"]["name"] == "todo"
    meta_action = ai.propose_action(
        env.db,
        conv_id,
        "update_hosted_app_metadata",
        {"name": "todo", "metadata": {"title": "AI Todo", "category": "效率", "tags": ["ai"]}},
    )
    meta_response = _confirm(env, meta_action["id"])
    assert meta_response.status_code == 200, meta_response.text
    assert meta_response.json()["result"]["app"]["title"] == "AI Todo"
    stored = json.loads((app_dir / "app.json").read_text(encoding="utf-8"))
    assert stored["title"] == "AI Todo" and stored["category"] == "效率"

    # Clients: list/create/expiry/rotate/revoke/delete; one-time token only in confirm response.
    assert ai._execute_read_tool(env.db, env.config, "list_clients", {})["clients"] == []
    create_client_action = ai.propose_action(
        env.db,
        conv_id,
        "create_client",
        {
            "name": "AI 客户端",
            "kind": "extension",
            "collections": ["notes.docs"],
            "expires_at": None,
        },
    )
    created_client = _confirm(env, create_client_action["id"])
    assert created_client.status_code == 200, created_client.text
    client_data = created_client.json()
    token1 = client_data["token"]
    assert token1.startswith("dr_")
    client_id = client_data["result"]["client"]["id"]
    assert "token" not in client_data["action"]["result"]
    with env.db.read() as conn:
        raw_action = conn.execute(
            "SELECT result_json FROM ai_pending_actions WHERE id = ?", (create_client_action["id"],)
        ).fetchone()["result_json"]
    assert token1 not in raw_action
    clients = ai._execute_read_tool(env.db, env.config, "list_clients", {})["clients"]
    assert len(clients) == 1 and clients[0]["id"] == client_id

    expire_at = "2099-01-01T00:00:00.000Z"
    expiry_action = ai.propose_action(
        env.db,
        conv_id,
        "update_client_expiry",
        {"client_id": client_id, "expires_at": expire_at},
    )
    expiry_response = _confirm(env, expiry_action["id"])
    assert expiry_response.status_code == 200
    assert expiry_response.json()["result"]["client"]["expires_at"] == expire_at

    rotate_action = ai.propose_action(env.db, conv_id, "rotate_client", {"client_id": client_id})
    rotated = _confirm(env, rotate_action["id"])
    assert rotated.status_code == 200
    assert rotated.json()["token"].startswith("dr_")
    assert rotated.json()["token"] != token1
    assert "token" not in rotated.json()["action"]["result"]

    # Deleting a non-revoked client fails and marks the action failed.
    delete_unrevoked = ai.propose_action(env.db, conv_id, "delete_client", {"client_id": client_id})
    failed_delete = _confirm(env, delete_unrevoked["id"])
    assert failed_delete.status_code == 409
    assert failed_delete.json()["error"]["code"] == "client_not_revoked"

    revoke_action = ai.propose_action(env.db, conv_id, "revoke_client", {"client_id": client_id})
    revoked = _confirm(env, revoke_action["id"])
    assert revoked.status_code == 200
    assert revoked.json()["result"]["client"]["revoked_at"] is not None

    delete_revoked = ai.propose_action(env.db, conv_id, "delete_client", {"client_id": client_id})
    deleted_client = _confirm(env, delete_revoked["id"])
    assert deleted_client.status_code == 200
    assert deleted_client.json()["result"] == {"ok": True, "client_id": client_id}
    assert ai._execute_read_tool(env.db, env.config, "list_clients", {})["clients"] == []

    # Backup: list + create.
    assert ai._execute_read_tool(env.db, env.config, "list_backups", {})["backups"] == []
    backup_action = ai.propose_action(env.db, conv_id, "create_backup", {})
    backup_response = _confirm(env, backup_action["id"])
    assert backup_response.status_code == 200
    backup = backup_response.json()["result"]["backup"]
    assert (env.config.paths.backups_dir / backup["filename"]).is_file()
    assert len(ai._execute_read_tool(env.db, env.config, "list_backups", {})["backups"]) == 1

    # Reusable prompts: list, get, create, update (including enabled toggle) and delete.
    assert ai._execute_read_tool(env.db, env.config, "list_prompts", {})["prompts"] == []
    create_prompt_action = ai.propose_action(
        env.db,
        conv_id,
        "create_prompt",
        {"title": "数据汇总", "content": "请汇总平台当前数据", "enabled": True},
    )
    assert create_prompt_action["summary"] == "创建常用提示词「数据汇总」"
    prompt_response = _confirm(env, create_prompt_action["id"])
    assert prompt_response.status_code == 200, prompt_response.text
    prompt = prompt_response.json()["result"]["prompt"]
    prompt_id = prompt["id"]
    assert prompt_id.startswith("prm_")
    listed_prompts = ai._execute_read_tool(
        env.db, env.config, "list_prompts", {"enabled": True}
    )["prompts"]
    assert [item["id"] for item in listed_prompts] == [prompt_id]
    assert (
        ai._execute_read_tool(env.db, env.config, "get_prompt", {"id": prompt_id})["prompt"][
            "content"
        ]
        == "请汇总平台当前数据"
    )
    update_prompt_action = ai.propose_action(
        env.db,
        conv_id,
        "update_prompt",
        {"id": prompt_id, "title": "汇总", "enabled": False},
    )
    updated_prompt = _confirm(env, update_prompt_action["id"])
    assert updated_prompt.status_code == 200
    assert updated_prompt.json()["result"]["prompt"]["title"] == "汇总"
    assert updated_prompt.json()["result"]["prompt"]["enabled"] is False
    assert ai._execute_read_tool(env.db, env.config, "list_prompts", {"enabled": True})["prompts"] == []
    assert [
        item["id"]
        for item in ai._execute_read_tool(env.db, env.config, "list_prompts", {"enabled": False})[
            "prompts"
        ]
    ] == [prompt_id]
    delete_prompt_action = ai.propose_action(
        env.db, conv_id, "delete_prompt", {"id": prompt_id}
    )
    deleted_prompt = _confirm(env, delete_prompt_action["id"])
    assert deleted_prompt.status_code == 200
    assert deleted_prompt.json()["result"] == {"ok": True, "prompt_id": prompt_id}
    assert ai._execute_read_tool(env.db, env.config, "list_prompts", {})["prompts"] == []

    # Overview and read-only settings.
    overview = ai._execute_read_tool(env.db, env.config, "get_overview", {})
    assert overview["collections_count"] == 2
    assert ai._execute_read_tool(env.db, env.config, "get_settings", {})["server"]["host"] == "127.0.0.1"


def _stream_events(
    env,
    *,
    message="你好",
    conversation_id=None,
    model=None,
):
    body = {"message": message}
    if conversation_id is not None:
        body["conversation_id"] = conversation_id
    if model is not None:
        body["model"] = model
    events = []
    with env.client.stream(
        "POST",
        "/api/admin/ai/chat/stream",
        json=body,
        headers=env.admin_client(),
    ) as response:
        status = response.status_code
        content_type = response.headers.get("content-type", "")
        if status == 200:
            for line in response.iter_lines():
                if line.strip():
                    events.append(json.loads(line))
        else:
            raw = response.read().decode("utf-8")
            if raw:
                events.append(json.loads(raw))
    return status, content_type, events


def test_chat_stream_emits_progress_and_persists_tool_steps(env, monkeypatch):
    _save_settings(env)
    fake = _patch_model(
        monkeypatch,
        _assistant_tool_calls(
            [
                ("search_platform_docs", {"query": "数据库文件很大 VACUUM 压缩", "limit": 1}),
                ("list_collections", {}),
            ]
        ),
        _assistant_text("数据库文件偏大时可以停服执行 vacuum。参考：RUNBOOK · 6.3"),
    )
    status, content_type, events = _stream_events(env, message="为什么数据库文件这么大？")
    assert status == 200
    assert content_type.startswith("application/x-ndjson")
    assert len(fake.calls) == 2
    assert events[0]["type"] == "started"
    assert events[0]["conversation_id"].startswith("conv_")
    assert events[0]["user_message"]["content"] == "为什么数据库文件这么大？"
    assert events[-1]["type"] == "done"
    types = [event["type"] for event in events]
    assert types.count("model_start") == 2
    assert types.count("model_end") == 2
    assert types.count("tool_start") == 2
    assert types.count("tool_end") == 2

    model_ends = [event for event in events if event["type"] == "model_end"]
    assert [event["round"] for event in model_ends] == [1, 2]
    assert model_ends[0]["tool_call_count"] == 2
    assert model_ends[1]["tool_call_count"] == 0
    assert all(event["duration_ms"] >= 0 for event in model_ends)

    starts = [event for event in events if event["type"] == "tool_start"]
    ends = [event for event in events if event["type"] == "tool_end"]
    assert len({event["id"] for event in starts}) == 2
    assert [event["id"] for event in starts] == [event["id"] for event in ends]
    assert starts[0]["summary"].startswith("检索平台文档：")
    assert starts[1]["summary"] == "列出全部集合"
    assert "VACUUM" in starts[0]["arguments_preview"]
    assert ends[0]["status"] == "success"
    assert "RUNBOOK" in ends[0]["result_preview"]
    assert ends[0]["duration_ms"] >= 0
    assert ends[1]["summary"] == "列出全部集合"
    assert ends[1]["status"] == "success"

    done = events[-1]["result"]
    conversation_id = done["conversation"]["id"]
    assert conversation_id == events[0]["conversation_id"]
    assert "参考：RUNBOOK" in done["assistant_message"]["content"]
    assert done["pending_actions"] == []
    meta = done["assistant_message"]["meta"]
    assert meta["duration_ms"] >= 0
    assert len(meta["tool_steps"]) == 2
    assert [step["status"] for step in meta["tool_steps"]] == ["success", "success"]
    assert meta["tool_steps"][0]["tool_name"] == "search_platform_docs"
    assert meta["tool_steps"][1]["tool_name"] == "list_collections"

    detail = env.client.get(
        f"/api/admin/ai/conversations/{conversation_id}", headers=env.admin_client()
    )
    assert detail.status_code == 200
    messages = detail.json()["messages"]
    assert [item["role"] for item in messages] == ["user", "assistant"]
    persisted_meta = messages[1]["meta"]
    assert len(persisted_meta["tool_steps"]) == 2
    assert persisted_meta["tool_steps"][0]["summary"].startswith("检索平台文档：")
    assert persisted_meta["duration_ms"] >= 0

    # Progress metadata must not require any database migration.
    with env.db.read() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 4


def test_chat_stream_reports_tool_errors_and_pending_actions(env, monkeypatch):
    _save_settings(env)
    env.create_collection("todo.tasks", "doc")
    _patch_model(
        monkeypatch,
        _assistant_tool_calls(
            [
                ("unknown_tool", {}),
                ("get_record", {"collection": "todo.tasks", "id": "missing"}),
                (
                    "put_record",
                    {
                        "collection": "todo.tasks",
                        "id": "task-9",
                        "base_rev": 0,
                        "payload": {"title": "via stream"},
                    },
                ),
            ]
        ),
        _assistant_text("已生成创建记录 task-9 的待确认操作，请确认。"),
    )
    status, _content_type, events = _stream_events(env, message="测试工具失败与待确认")
    assert status == 200
    ends = [event for event in events if event["type"] == "tool_end"]
    assert [event["status"] for event in ends] == ["error", "error", "pending_confirmation"]
    assert ends[0]["error"]["code"] == "unknown_tool"
    assert ends[0]["result_preview"] is None
    assert ends[1]["error"]["code"] == "not_found"
    assert ends[2]["error"] is None
    assert "已创建待确认操作" in ends[2]["result_preview"]
    assert "via stream" in ends[2]["arguments_preview"]

    done = events[-1]["result"]
    assert len(done["pending_actions"]) == 1
    assert done["pending_actions"][0]["status"] == "pending"
    assert env.record("todo.tasks", "task-9") is None
    meta = done["assistant_message"]["meta"]
    assert meta["pending_action_ids"] == [done["pending_actions"][0]["id"]]
    assert [step["status"] for step in meta["tool_steps"]] == [
        "error",
        "error",
        "pending_confirmation",
    ]
    assert meta["tool_steps"][1]["error"]["message"]


def test_chat_stream_upstream_error_emits_error_event(env, monkeypatch):
    _save_settings(env)
    _patch_model(
        monkeypatch,
        DomainError(
            "ai_upstream_error",
            "模型接口请求失败",
            status=502,
            details={"reason": "timeout"},
        ),
    )
    status, _content_type, events = _stream_events(env, message="会失败的请求")
    assert status == 200
    assert [event["type"] for event in events] == ["started", "model_start", "error"]
    error = events[-1]["error"]
    assert error["code"] == "ai_upstream_error"
    assert error["message"] == "模型接口请求失败"
    assert error["status"] == 502
    assert error["details"] == {"reason": "timeout"}
    conversation_id = events[0]["conversation_id"]
    detail = env.client.get(
        f"/api/admin/ai/conversations/{conversation_id}", headers=env.admin_client()
    )
    assert detail.status_code == 200
    assert [item["role"] for item in detail.json()["messages"]] == ["user"]


def test_chat_platform_knowledge_search_tool(env, monkeypatch):
    _save_settings(env)
    fake = _patch_model(
        monkeypatch,
        _assistant_tool_calls(
            [("search_platform_docs", {"query": "数据库文件很大 空闲页 VACUUM 压缩", "limit": 2})]
        ),
        _assistant_text("数据库文件偏大通常是因为删除后留下空闲页，可以停服执行 vacuum。参考：RUNBOOK · 6.3"),
    )
    response = _chat(env, message="为什么数据库文件这么大？")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["pending_actions"] == []
    assert "参考" in data["assistant_message"]["content"]

    tool_names = {tool["function"]["name"] for tool in fake.calls[0]["tools"]}
    assert "search_platform_docs" in tool_names
    assert "search_platform_docs" not in ai.CONFIRM_REQUIRED_TOOLS
    assert "search_platform_docs" in ai.READ_ONLY_TOOLS

    tool_message = next(item for item in fake.calls[1]["messages"] if item["role"] == "tool")
    payload = json.loads(tool_message["content"])
    assert payload["ok"] is True
    results = payload["result"]["results"]
    assert results and results[0]["source"] == "RUNBOOK"
    assert "6.3" in results[0]["section"]
    assert "VACUUM" in results[0]["content"]
    assert len(results) <= 2

    # Invalid tool arguments are returned to the model instead of executing a read.
    with pytest.raises(DomainError):
        ai.validate_tool_arguments("search_platform_docs", {"query": "x", "limit": 99})
    with pytest.raises(DomainError):
        ai._execute_read_tool(env.db, env.config, "search_platform_docs", {"query": "  "})


def test_chat_max_tool_rounds_fallback(env, monkeypatch):
    _save_settings(env)
    responses = [_assistant_tool_calls([("list_collections", {})]) for _ in range(ai.MAX_TOOL_ROUNDS)]
    _patch_model(monkeypatch, *responses)
    response = _chat(env, message="循环调用工具")
    assert response.status_code == 200, response.text
    assert "工具调用上限" in response.json()["assistant_message"]["content"]


def test_upstream_request_payload_ssl_and_error_handling(env, monkeypatch):
    captured: dict = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self):
            return json.dumps(
                {"choices": [{"message": {"role": "assistant", "content": "HTTP 模型回复"}}]}
            ).encode()

    def fake_urlopen(request, timeout=None, context=None):
        captured["url"] = request.full_url
        captured["headers"] = {key.lower(): value for key, value in request.header_items()}
        captured["body"] = json.loads(request.data.decode())
        captured["timeout"] = timeout
        captured["context"] = context
        return FakeResponse()

    monkeypatch.setattr(ai.urllib.request, "urlopen", fake_urlopen)
    message = ai._request_chat_completion(
        {"base_url": "https://model.local/v1/", "api_key": "secret"},
        "model-a",
        [{"role": "user", "content": "hi"}],
        ai.TOOLS,
        config=env.config,
    )
    assert message["content"] == "HTTP 模型回复"
    assert captured["url"] == "https://model.local/v1/chat/completions"
    assert captured["headers"]["authorization"] == "Bearer secret"
    assert captured["body"]["model"] == "model-a"
    assert captured["body"]["tools"] and captured["body"]["stream"] is False
    assert captured["timeout"] == ai.HTTP_TIMEOUT_SECONDS
    context = captured["context"]
    assert context.verify_mode == ssl.CERT_NONE
    assert context.check_hostname is False

    # Full endpoint URLs are accepted without appending a duplicate path.
    assert ai._chat_completions_url("http://host/v1/chat/completions/") == "http://host/v1/chat/completions"

    def http_error(request, timeout=None, context=None):
        raise urllib.error.HTTPError(
            request.full_url,
            401,
            "Unauthorized",
            {},
            io.BytesIO(b'{"error":{"message":"invalid api key"}}'),
        )

    monkeypatch.setattr(ai.urllib.request, "urlopen", http_error)
    with pytest.raises(DomainError) as exc_info:
        ai._request_chat_completion(
            {"base_url": BASE_URL, "api_key": ""},
            "model-a",
            [{"role": "user", "content": "hi"}],
            ai.TOOLS,
        )
    assert exc_info.value.code == "ai_upstream_error"
    assert exc_info.value.status == 502
    assert "invalid api key" in exc_info.value.message

    def url_error(request, timeout=None, context=None):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(ai.urllib.request, "urlopen", url_error)
    with pytest.raises(DomainError) as exc_info:
        ai._request_chat_completion(
            {"base_url": BASE_URL, "api_key": ""},
            "model-a",
            [{"role": "user", "content": "hi"}],
            ai.TOOLS,
        )
    assert exc_info.value.code == "ai_upstream_error"
    assert "无法连接模型接口" in exc_info.value.message


def test_ai_tls_configuration_modes_and_settings_exposure(env, make_env, monkeypatch, tmp_path):
    default_response = env.client.get("/api/admin/ai/settings", headers=env.admin_client())
    assert default_response.status_code == 200
    assert default_response.json()["tls"] == {
        "verify": False,
        "tls_verify": False,
        "ca_file": None,
    }

    strict = replace(env.config, ai=AiConfig(tls_verify=True))
    strict_ctx = ai._ai_ssl_context(strict)
    assert strict_ctx.verify_mode == ssl.CERT_REQUIRED
    assert strict_ctx.check_hostname is True

    captured: dict[str, object] = {}
    original_create = ai.ssl.create_default_context

    def fake_create(*args, **kwargs):
        captured.update(kwargs)
        return original_create()

    monkeypatch.setattr(ai.ssl, "create_default_context", fake_create)
    ca_config = replace(env.config, ai=AiConfig(tls_verify=False, ca_file="~/private-ca.pem"))
    ca_ctx = ai._ai_ssl_context(ca_config)
    assert ca_ctx.verify_mode == ssl.CERT_REQUIRED
    assert str(captured["cafile"]).endswith("/private-ca.pem")
    monkeypatch.setattr(ai.ssl, "create_default_context", original_create)

    missing = replace(env.config, ai=AiConfig(tls_verify=True, ca_file=str(tmp_path / "missing.pem")))
    with pytest.raises(DomainError) as exc_info:
        ai._ai_ssl_context(missing)
    assert exc_info.value.code == "ai_tls_config_error"

    # `/api/admin/ai/settings` reports the effective config for the settings page.
    strict_env = make_env(ai={"tls_verify": True, "ca_file": "~/private-ca.pem"})
    response = strict_env.client.get(
        "/api/admin/ai/settings", headers=strict_env.admin_client()
    )
    assert response.status_code == 200
    assert response.json()["tls"] == {
        "verify": True,
        "tls_verify": True,
        "ca_file": "~/private-ca.pem",
    }


def test_chat_upstream_failure_returns_502_and_keeps_user_message(env, monkeypatch):
    _save_settings(env)
    _patch_model(monkeypatch, DomainError("ai_upstream_error", "模型挂了", status=502))
    response = _chat(env, message="你好")
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "ai_upstream_error"
    conversations = env.client.get(
        "/api/admin/ai/conversations", headers=env.admin_client()
    ).json()["conversations"]
    assert len(conversations) == 1
    detail = env.client.get(
        f"/api/admin/ai/conversations/{conversations[0]['id']}", headers=env.admin_client()
    ).json()
    assert [item["role"] for item in detail["messages"]] == ["user"]


def _seed_conversation(
    env,
    conversation_id: str,
    title: str,
    model: str,
    created_at: str,
    updated_at: str,
    *,
    pending: bool = False,
) -> None:
    with env.db.write() as conn:
        conn.execute(
            "INSERT INTO ai_conversations(id, title, model, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (conversation_id, title, model, created_at, updated_at),
        )
        conn.execute(
            "INSERT INTO ai_messages(id, conversation_id, role, content, model, created_at) "
            "VALUES (?, ?, 'user', '测试消息', ?, ?)",
            (f"msg_{conversation_id}", conversation_id, model, created_at),
        )
        if pending:
            conn.execute(
                "INSERT INTO ai_pending_actions(id, conversation_id, tool_name, arguments_json, summary, status, created_at) "
                "VALUES (?, ?, 'create_backup', '{}', '创建备份', 'pending', ?)",
                (f"act_{conversation_id}", conversation_id, created_at),
            )


def test_conversation_list_filters_pagination_and_batch_delete(env):
    headers = env.admin_client()
    _seed_conversation(
        env,
        "conv_a1",
        "Alpha 发布计划",
        "model-a",
        "2026-12-01T10:00:00.000Z",
        "2026-12-20T10:00:00.000Z",
        pending=True,
    )
    _seed_conversation(
        env,
        "conv_b1",
        "Beta 记录整理",
        "model-b",
        "2026-12-10T10:00:00.000Z",
        "2026-12-10T10:00:00.000Z",
    )
    _seed_conversation(
        env,
        "conv_a2",
        "alpha 小写",
        "model-a",
        "2026-12-25T10:00:00.000Z",
        "2026-12-25T10:00:00.000Z",
    )
    _seed_conversation(
        env,
        "conv_b2",
        "含 100%_测试",
        "model-b",
        "2026-12-09T10:00:00.000Z",
        "2026-12-09T10:00:00.000Z",
        pending=True,
    )

    def get(**params):
        response = env.client.get(
            "/api/admin/ai/conversations", params=params, headers=headers
        )
        return response

    all_data = get().json()
    assert all_data["total"] == 4
    assert all_data["page"] == 1 and all_data["page_size"] == 20 and all_data["pages"] == 1
    assert [item["id"] for item in all_data["conversations"]] == [
        "conv_a2",
        "conv_a1",
        "conv_b1",
        "conv_b2",
    ]
    assert all_data["models"] == ["model-a", "model-b"]
    first = all_data["conversations"][0]
    assert first["message_count"] == 1 and first["pending_count"] == 0
    by_id = {item["id"]: item for item in all_data["conversations"]}
    assert by_id["conv_a1"]["pending_count"] == 1
    assert by_id["conv_b2"]["pending_count"] == 1

    paged = get(page=2, page_size=2).json()
    assert paged["total"] == 4 and paged["pages"] == 2
    assert [item["id"] for item in paged["conversations"]] == ["conv_b1", "conv_b2"]

    assert [item["id"] for item in get(q="alpha").json()["conversations"]] == [
        "conv_a2",
        "conv_a1",
    ]
    assert [item["id"] for item in get(q="100%_").json()["conversations"]] == ["conv_b2"]
    assert [item["id"] for item in get(q="%").json()["conversations"]] == ["conv_b2"]
    assert [item["id"] for item in get(model="model-b").json()["conversations"]] == [
        "conv_b1",
        "conv_b2",
    ]
    assert [
        item["id"]
        for item in get(
            date_field="created", date_from="2026-12-09", date_to="2026-12-10"
        ).json()["conversations"]
    ] == ["conv_b1", "conv_b2"]
    assert [
        item["id"]
        for item in get(
            date_field="updated",
            date_from="2026-12-20T00:00:00.000Z",
            date_to="2026-12-25T23:59:59.999Z",
        ).json()["conversations"]
    ] == ["conv_a2", "conv_a1"]
    assert [item["id"] for item in get(pending="true").json()["conversations"]] == [
        "conv_a1",
        "conv_b2",
    ]
    assert len(get(pending="false").json()["conversations"]) == 4
    assert len(get(q="不存在的标题").json()["conversations"]) == 0

    for invalid in (
        {"date_field": "invalid"},
        {"date_from": "not-a-date"},
        {"date_to": "2026-13-40"},
        {"date_from": "2026-12-20", "date_to": "2026-12-01"},
        {"page": 0},
        {"page_size": 101},
        {"pending": "maybe"},
    ):
        response = get(**invalid)
        assert response.status_code == 400, (invalid, response.text)

    # Batch delete requires CSRF, validates ids and cascades messages/actions.
    assert env.client.post(
        "/api/admin/ai/conversations/batch-delete", json={"ids": ["missing"]}, headers=headers
    ).json() == {"ok": True, "deleted": 0}
    assert env.client.post(
        "/api/admin/ai/conversations/batch-delete", json={"ids": []}
    ).status_code == 403
    for body in ({"ids": []}, {"ids": "conv_a1"}, {"ids": [""]}, {"ids": [1]}, {"ids": None}):
        response = env.client.post(
            "/api/admin/ai/conversations/batch-delete", json=body, headers=headers
        )
        assert response.status_code == 400, (body, response.text)
    assert env.client.post(
        "/api/admin/ai/conversations/batch-delete",
        json={"ids": ["conv_a1", "conv_b2", "conv_b2", "missing"]},
        headers=headers,
    ).json() == {"ok": True, "deleted": 2}
    assert env.client.get("/api/admin/ai/conversations/conv_a1", headers=headers).status_code == 404
    assert env.client.get("/api/admin/ai/conversations/conv_b2", headers=headers).status_code == 404
    remaining = get().json()
    assert remaining["total"] == 2
    assert [item["id"] for item in remaining["conversations"]] == ["conv_a2", "conv_b1"]
    with env.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) AS c FROM ai_messages WHERE conversation_id IN ('conv_a1','conv_b2')").fetchone()["c"] == 0
        assert conn.execute("SELECT COUNT(*) AS c FROM ai_pending_actions WHERE conversation_id IN ('conv_a1','conv_b2')").fetchone()["c"] == 0


def test_ai_prompt_crud_validation_and_enabled_filter(env):
    headers = env.admin_client()
    assert env.client.get("/api/admin/ai/prompts", headers=headers).json() == {"prompts": []}

    no_csrf = env.client.post(
        "/api/admin/ai/prompts", json={"title": "标题", "content": "内容"}
    )
    assert no_csrf.status_code == 403

    invalid_bodies = [
        {"content": "内容"},
        {"title": "标题"},
        {"title": "", "content": "内容"},
        {"title": "   ", "content": "内容"},
        {"title": "标题", "content": "   "},
        {"title": "标题", "content": 123},
        {"title": 123, "content": "内容"},
        {"title": "标题", "content": "内容", "enabled": "yes"},
        {"title": "x" * 81, "content": "内容"},
        {"title": "标题", "content": "x" * 32001},
        {"title": "标题", "content": "内容", "extra": 1},
    ]
    for body in invalid_bodies:
        response = env.client.post("/api/admin/ai/prompts", json=body, headers=headers)
        assert response.status_code == 400, (body, response.text)

    first = env.client.post(
        "/api/admin/ai/prompts",
        json={"title": "  汇总数据  ", "content": "  请汇总平台当前数据  "},
        headers=headers,
    )
    assert first.status_code == 201, first.text
    p1 = first.json()["prompt"]
    assert p1["id"].startswith("prm_")
    assert p1["title"] == "汇总数据"
    assert p1["content"] == "请汇总平台当前数据"
    assert p1["enabled"] is True
    assert p1["created_at"].endswith("Z") and p1["updated_at"].endswith("Z")

    second = env.client.post(
        "/api/admin/ai/prompts",
        json={"title": "检查备份", "content": "查看最新备份并汇总", "enabled": False},
        headers=headers,
    )
    assert second.status_code == 201
    p2 = second.json()["prompt"]
    assert p2["enabled"] is False

    all_prompts = env.client.get("/api/admin/ai/prompts", headers=headers).json()["prompts"]
    assert [item["id"] for item in all_prompts] == [p1["id"], p2["id"]]
    enabled = env.client.get(
        "/api/admin/ai/prompts", params={"enabled": "true"}, headers=headers
    ).json()["prompts"]
    assert [item["id"] for item in enabled] == [p1["id"]]
    disabled = env.client.get(
        "/api/admin/ai/prompts", params={"enabled": "false"}, headers=headers
    ).json()["prompts"]
    assert [item["id"] for item in disabled] == [p2["id"]]
    assert env.client.get(
        "/api/admin/ai/prompts", params={"enabled": "maybe"}, headers=headers
    ).status_code == 400

    patched = env.client.patch(
        f"/api/admin/ai/prompts/{p2['id']}", json={"enabled": True}, headers=headers
    )
    assert patched.status_code == 200
    assert patched.json()["prompt"]["enabled"] is True
    assert patched.json()["prompt"]["title"] == "检查备份"

    patched2 = env.client.patch(
        f"/api/admin/ai/prompts/{p1['id']}",
        json={"title": "新标题", "content": "新的提示词内容"},
        headers=headers,
    )
    assert patched2.status_code == 200
    assert patched2.json()["prompt"]["title"] == "新标题"
    assert patched2.json()["prompt"]["content"] == "新的提示词内容"
    assert patched2.json()["prompt"]["enabled"] is True

    for prompt_id, body in [
        (p1["id"], {}),
        (p1["id"], {"unknown": 1}),
        (p1["id"], {"title": ""}),
        (p1["id"], {"enabled": "no"}),
    ]:
        response = env.client.patch(
            f"/api/admin/ai/prompts/{prompt_id}", json=body, headers=headers
        )
        assert response.status_code == 400, (body, response.text)
    missing = env.client.patch(
        "/api/admin/ai/prompts/missing", json={"enabled": False}, headers=headers
    )
    assert missing.status_code == 404

    assert env.client.delete(f"/api/admin/ai/prompts/{p1['id']}").status_code == 403
    deleted = env.client.delete(f"/api/admin/ai/prompts/{p1['id']}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True, "prompt_id": p1["id"]}
    assert env.client.delete(f"/api/admin/ai/prompts/{p1['id']}", headers=headers).status_code == 404
    remaining = env.client.get("/api/admin/ai/prompts", headers=headers).json()["prompts"]
    assert [item["id"] for item in remaining] == [p2["id"]]


def test_tool_argument_validation_helpers():
    with pytest.raises(DomainError) as exc_info:
        ai.validate_tool_arguments("put_record", {"collection": "c", "id": "r"})
    assert exc_info.value.code == "invalid_request"
    with pytest.raises(DomainError):
        ai.validate_tool_arguments("list_records", {"collection": "c", "limit": 101})
    with pytest.raises(DomainError):
        ai.validate_tool_arguments("list_records", {"collection": "c", "extra": 1})
    with pytest.raises(DomainError):
        ai.validate_tool_arguments("unknown_tool", {})
    assert ai.validate_tool_arguments("put_record", {"collection": "c", "id": "r", "base_rev": 0, "payload": None})
    assert ai.validate_tool_arguments("create_client", {"name": "x", "kind": "app", "collections": None})
    assert ai.validate_tool_arguments("create_prompt", {"title": "标题", "content": "内容"})
    with pytest.raises(DomainError):
        ai.validate_tool_arguments("create_prompt", {"title": "标题"})
    with pytest.raises(DomainError):
        ai.validate_tool_arguments("update_prompt", {"id": "prm_x"})
    with pytest.raises(DomainError):
        ai.validate_tool_arguments("list_prompts", {"enabled": "yes"})
    assert ai._new_mutation_id().startswith("ai-")
    assert ai.now_iso().endswith("Z")
