from __future__ import annotations

import io
import json
import os
import sqlite3
import stat
import time
import zipfile

from starlette.testclient import TestClient

from conftest import ADMIN_PASSWORD, BASE_URL, mutation


def test_admin_api_returns_not_initialized_before_init(make_env):
    env = make_env(init_admin=False)
    for method, path, body in [
        ("GET", "/api/admin/session", None),
        ("POST", "/api/admin/login", {"password": "whatever"}),
        ("POST", "/api/admin/password", {"current_password": "a", "new_password": "b"}),
        ("GET", "/api/admin/overview", None),
        ("GET", "/api/admin/collections", None),
        ("GET", "/api/admin/settings", None),
        ("GET", "/api/admin/apps", None),
        ("POST", "/api/admin/apps", None),
        ("GET", "/api/admin/unknown", None),
    ]:
        response = env.client.request(method, path, json=body)
        assert response.status_code == 503, (path, response.text)
        payload = response.json()
        assert payload["error"]["code"] == "not_initialized"
        assert "dataroost init" in payload["error"]["message"]

    assert env.client.get("/api/v1/health").status_code == 200
    branding = env.client.get("/api/branding")
    assert branding.status_code == 200
    assert branding.json() == {"name": "DataRoost", "description": "本地数据中枢"}
    assert env.client.get("/admin/").status_code in (200, 503)


def test_login_session_csrf_and_logout(env):
    assert env.client.get("/api/admin/session").status_code == 401

    wrong = env.client.post("/api/admin/login", json={"password": "wrong-password"})
    assert wrong.status_code == 401
    assert wrong.json()["error"]["code"] == "unauthorized"

    login = env.client.post("/api/admin/login", json={"password": ADMIN_PASSWORD})
    assert login.status_code == 200
    data = login.json()
    assert data["authenticated"] is True
    assert data["csrf_token"]
    assert data["expires_at"].endswith("Z")
    set_cookie = login.headers["set-cookie"]
    assert "dataroost_session=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=strict" in set_cookie
    assert "Path=/" in set_cookie
    assert "Secure" not in set_cookie

    session = env.client.get("/api/admin/session")
    assert session.status_code == 200
    assert session.json()["csrf_token"] == data["csrf_token"]

    # Write without CSRF header is rejected.
    no_csrf = env.client.post(
        "/api/admin/collections", json={"name": "todo.tasks", "mode": "doc"}
    )
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "forbidden"
    wrong_csrf = env.client.post(
        "/api/admin/collections",
        json={"name": "todo.tasks", "mode": "doc"},
        headers={"X-CSRF-Token": "nope"},
    )
    assert wrong_csrf.status_code == 403
    ok = env.client.post(
        "/api/admin/collections",
        json={"name": "todo.tasks", "mode": "doc"},
        headers={"X-CSRF-Token": data["csrf_token"]},
    )
    assert ok.status_code == 201

    logout = env.client.post("/api/admin/logout", headers={"X-CSRF-Token": data["csrf_token"]})
    assert logout.status_code == 200
    assert logout.headers["set-cookie"].startswith("dataroost_session=")
    assert env.client.get("/api/admin/session").status_code == 401


def test_secure_cookie_when_tls_enabled(make_env):
    env = make_env(server={"tls_certfile": "/tmp/cert.pem", "tls_keyfile": "/tmp/key.pem"})
    login = env.client.post("/api/admin/login", json={"password": ADMIN_PASSWORD})
    assert login.status_code == 200
    assert "Secure" in login.headers["set-cookie"]


def test_expired_session_rejected(env):
    login = env.client.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).json()
    with env.db.write() as conn:
        conn.execute("UPDATE admin_sessions SET expires_at = '2000-01-01T00:00:00.000Z'")
    assert env.client.get("/api/admin/session").status_code == 401
    assert env.client.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).status_code == 200
    assert login["csrf_token"]


def test_password_reset_invalidates_sessions(env):
    env.login()
    assert env.client.get("/api/admin/session").status_code == 200
    from dataroost.domain.admin import set_admin_password

    set_admin_password(env.db, "a-brand-new-password")
    assert env.client.get("/api/admin/session").status_code == 401
    assert env.client.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).status_code == 401
    assert env.client.post("/api/admin/login", json={"password": "a-brand-new-password"}).status_code == 200


def test_change_password_keeps_current_session_and_invalidates_others(env):
    headers = env.admin_client()
    assert env.client.post("/api/admin/password", json={}).status_code == 403
    with TestClient(env.app, base_url=BASE_URL) as other:
        login = other.post("/api/admin/login", json={"password": ADMIN_PASSWORD})
        assert login.status_code == 200
        assert other.get("/api/admin/session").status_code == 200

        wrong = env.client.post(
            "/api/admin/password",
            json={"current_password": "wrong-password", "new_password": "new-password-456"},
            headers=headers,
        )
        assert wrong.status_code == 400
        assert wrong.json()["error"]["message"] == "当前密码不正确"
        assert env.client.get("/api/admin/session").status_code == 200
        assert other.get("/api/admin/session").status_code == 200

        too_short = env.client.post(
            "/api/admin/password",
            json={"current_password": ADMIN_PASSWORD, "new_password": "short"},
            headers=headers,
        )
        assert too_short.status_code == 400
        assert "至少" in too_short.json()["error"]["message"]
        unchanged = env.client.post(
            "/api/admin/password",
            json={"current_password": ADMIN_PASSWORD, "new_password": ADMIN_PASSWORD},
            headers=headers,
        )
        assert unchanged.status_code == 400
        assert "不能与当前密码相同" in unchanged.json()["error"]["message"]
        missing = env.client.post(
            "/api/admin/password",
            json={"current_password": ADMIN_PASSWORD},
            headers=headers,
        )
        assert missing.status_code == 400

        changed = env.client.post(
            "/api/admin/password",
            json={"current_password": ADMIN_PASSWORD, "new_password": "new-password-456"},
            headers=headers,
        )
        assert changed.status_code == 200, changed.text
        assert changed.json() == {"ok": True}
        # The calling session stays valid; other sessions do not.
        assert env.client.get("/api/admin/session").status_code == 200
        assert other.get("/api/admin/session").status_code == 401

    fresh = TestClient(env.app, base_url=BASE_URL)
    try:
        old_login = fresh.post("/api/admin/login", json={"password": ADMIN_PASSWORD})
        assert old_login.status_code == 401
        new_login = fresh.post("/api/admin/login", json={"password": "new-password-456"})
        assert new_login.status_code == 200
    finally:
        fresh.close()


def test_login_throttle_backoff_and_reset(env):
    for _ in range(4):
        assert env.client.post("/api/admin/login", json={"password": "wrong"}).status_code == 401
    assert env.client.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).status_code == 200

    # A success cleared the failure counter, so five fresh failures are needed.
    for _ in range(4):
        assert env.client.post("/api/admin/login", json={"password": "wrong"}).status_code == 401
    assert env.client.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).status_code == 200

    for _ in range(5):
        assert env.client.post("/api/admin/login", json={"password": "wrong"}).status_code == 401
    locked = env.client.post("/api/admin/login", json={"password": ADMIN_PASSWORD})
    assert locked.status_code == 429
    assert locked.json()["error"]["code"] == "rate_limited"
    assert int(locked.headers["Retry-After"]) >= 29

    throttle = env.app.state.ctx.throttle
    throttle._clock = lambda: time.monotonic() + 31  # type: ignore[method-assign]
    assert env.client.post("/api/admin/login", json={"password": ADMIN_PASSWORD}).status_code == 200


def test_overview_and_settings(env):
    env.create_collection("todo.tasks", "doc")
    env.create_client()
    headers = env.admin_client()
    overview = env.client.get("/api/admin/overview", headers=headers)
    assert overview.status_code == 200
    data = overview.json()
    assert data["version"] == "0.5.0"
    assert data["protocol_version"] == 1
    assert data["collections_count"] == 1
    assert data["clients_count"] == 1 and data["clients_total"] == 1
    assert data["database_size_bytes"] > 0
    assert data["uptime_seconds"] >= 0
    assert data["head"] == 0
    assert data["backups_count"] == 0 and data["latest_backup"] is None

    # Uptime is wall-clock time since started_at, so it stays consistent with
    # the displayed start time even across OS sleep/suspend.
    from datetime import timedelta

    from dataroost.domain.timeutil import format_iso, utc_now

    old_start = format_iso(utc_now() - timedelta(hours=5, minutes=10))
    env.app.state.started_at_iso = old_start
    shifted = env.client.get("/api/admin/overview", headers=headers)
    assert shifted.status_code == 200
    shifted_data = shifted.json()
    assert shifted_data["started_at"] == old_start
    assert shifted_data["uptime_seconds"] >= 5 * 3600 + 600
    assert shifted_data["uptime_seconds"] < 5 * 3600 + 660

    settings = env.client.get("/api/admin/settings", headers=headers)
    assert settings.status_code == 200
    settings_data = settings.json()["settings"]
    assert settings_data["limits"]["max_payload_bytes"] == 524288
    assert settings_data["limits"]["max_request_bytes"] == 4194304
    assert settings_data["limits"]["max_app_upload_bytes"] == 52428800
    assert settings_data["retention"]["backup_keep"] == 14
    assert settings_data["server"]["host"] == "127.0.0.1"
    assert "password" not in str(settings_data).lower()
    assert "token" not in str(settings_data).lower()


def test_hosted_apps_listing_filters_and_metadata(env, tmp_path):
    assert env.client.get("/api/admin/apps").status_code == 401
    headers = env.admin_client()

    apps_dir = env.config.paths.apps_dir
    todo = apps_dir / "todo"
    todo.mkdir()
    index = todo / "index.html"
    index.write_text(
        '<!doctype html><html><head>'
        "<title>  HTML Title  </title>"
        '<meta content="HTML Description" name="Description">'
        "</head><body>todo</body></html>",
        encoding="utf-8",
    )
    os.utime(index, (1_700_000_000, 1_700_000_000))
    metadata = todo / "app.json"
    metadata.write_text(
        json.dumps(
            {
                "title": "  待办 清单  ",
                "description": "自定义 <b>描述</b>",
                "category": " 效率 ",
                "tags": ["待办", " 离线 ", "待办", ""],
                "icon": "✅",
                "accent": "#2F5BEA",
                "badge": "NEW",
                "featured": True,
                "order": 10,
                "unknown_future_field": {"ignored": True},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    os.utime(metadata, (1_700_000_100, 1_700_000_100))

    plain = apps_dir / "plain.app"
    plain.mkdir()
    plain_index = plain / "index.html"
    plain_index.write_text("<html><body>no head</body></html>", encoding="utf-8")
    os.utime(plain_index, (1_700_000_000, 1_700_000_000))

    broken = apps_dir / "broken.app"
    broken.mkdir()
    (broken / "index.html").write_text(
        "<html><head><title>Broken Fallback</title>"
        '<meta name="description" content="HTML Fallback"></head></html>',
        encoding="utf-8",
    )
    (broken / "app.json").write_text("{not-json", encoding="utf-8")

    partial = apps_dir / "partial.app"
    partial.mkdir()
    (partial / "index.html").write_text("<title>Partial HTML</title>", encoding="utf-8")
    (partial / "app.json").write_text(
        json.dumps(
            {
                "title": "Partial Meta",
                "category": 123,
                "tags": "oops",
                "accent": "red",
                "featured": "yes",
                "order": True,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    (apps_dir / "no-index").mkdir()
    (apps_dir / "no-index" / "app.js").write_text("console.log(1)", encoding="utf-8")
    bad = apps_dir / "BadName"
    bad.mkdir()
    (bad / "index.html").write_text("<title>bad</title>", encoding="utf-8")
    hidden = apps_dir / ".hidden"
    hidden.mkdir()
    (hidden / "index.html").write_text("<title>hidden</title>", encoding="utf-8")
    (apps_dir / "notdir").write_text("file", encoding="utf-8")

    outside = tmp_path / "outside-app"
    outside.mkdir()
    (outside / "index.html").write_text("<title>outside</title>", encoding="utf-8")
    try:
        (apps_dir / "escape").symlink_to(outside, target_is_directory=True)
    except OSError:
        pass

    response = env.client.get("/api/admin/apps", headers=headers)
    assert response.status_code == 200
    assert response.json()["apps_origin"] == "http://127.0.0.1:8655"
    apps = response.json()["apps"]
    assert [app["name"] for app in apps] == ["todo", "broken.app", "partial.app", "plain.app"]
    by_name = {app["name"]: app for app in apps}
    assert by_name["todo"] == {
        "name": "todo",
        "title": "待办 清单",
        "description": "自定义 <b>描述</b>",
        "category": "效率",
        "tags": ["待办", "离线"],
        "icon": "✅",
        "accent": "#2f5bea",
        "badge": "NEW",
        "featured": True,
        "order": 10,
        "url": "/apps/todo/",
        "updated_at": "2023-11-14T22:15:00.000Z",
        "metadata_error": None,
    }
    assert by_name["plain.app"]["title"] == "plain.app"
    assert by_name["plain.app"]["description"] == ""
    assert by_name["plain.app"]["category"] == ""
    assert by_name["plain.app"]["tags"] == []
    assert by_name["plain.app"]["order"] == 1000
    assert by_name["plain.app"]["featured"] is False
    assert by_name["plain.app"]["metadata_error"] is None
    assert by_name["plain.app"]["updated_at"] == "2023-11-14T22:13:20.000Z"

    # Invalid app.json falls back to HTML metadata and reports a warning.
    assert by_name["broken.app"]["title"] == "Broken Fallback"
    assert by_name["broken.app"]["description"] == "HTML Fallback"
    assert "app.json" in by_name["broken.app"]["metadata_error"]

    # Valid fields from a partially invalid app.json are still applied.
    assert by_name["partial.app"]["title"] == "Partial Meta"
    assert by_name["partial.app"]["category"] == ""
    assert by_name["partial.app"]["tags"] == []
    assert by_name["partial.app"]["accent"] == ""
    assert by_name["partial.app"]["featured"] is False
    assert by_name["partial.app"]["order"] == 1000
    error = by_name["partial.app"]["metadata_error"]
    for field in ("category", "tags", "accent", "featured", "order"):
        assert field in error
    assert str(apps_dir) not in response.text


def test_branding_endpoint_and_settings(make_env):
    env = make_env(branding={"name": "Acme Data", "description": "团队数据中枢"})
    response = env.client.get("/api/branding")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"name": "Acme Data", "description": "团队数据中枢"}

    headers = env.admin_client()
    settings = env.client.get("/api/admin/settings", headers=headers).json()["settings"]
    assert settings["branding"] == {"name": "Acme Data", "description": "团队数据中枢"}


def test_hosted_app_metadata_update(env):
    headers = env.admin_client()
    apps_dir = env.config.paths.apps_dir
    app_dir = apps_dir / "todo"
    app_dir.mkdir()
    (app_dir / "index.html").write_text(
        "<html><head><title>Fallback Title</title></head><body>todo</body></html>",
        encoding="utf-8",
    )

    payload = {
        "title": "Todo 应用",
        "description": "带描述",
        "category": "工具",
        "tags": ["待办", "离线"],
        "icon": "✅",
        "accent": "#2F5BEA",
        "badge": "NEW",
        "featured": True,
        "order": 5,
        "unknown_ignored": "x",
    }
    response = env.client.put("/api/admin/apps/todo/metadata", json=payload, headers=headers)
    assert response.status_code == 200, response.text
    app = response.json()["app"]
    assert app["name"] == "todo"
    assert app["title"] == "Todo 应用"
    assert app["description"] == "带描述"
    assert app["category"] == "工具"
    assert app["tags"] == ["待办", "离线"]
    assert app["icon"] == "✅"
    assert app["accent"] == "#2f5bea"
    assert app["badge"] == "NEW"
    assert app["featured"] is True
    assert app["order"] == 5
    assert app["metadata_error"] is None
    on_disk = json.loads((app_dir / "app.json").read_text(encoding="utf-8"))
    assert on_disk == {
        "title": "Todo 应用",
        "description": "带描述",
        "category": "工具",
        "tags": ["待办", "离线"],
        "icon": "✅",
        "accent": "#2f5bea",
        "badge": "NEW",
        "featured": True,
        "order": 5,
    }

    # Existing unknown fields are preserved when known fields are modified/cleared.
    on_disk["future_field"] = {"keep": True}
    (app_dir / "app.json").write_text(json.dumps(on_disk, ensure_ascii=False), encoding="utf-8")
    updated = env.client.put(
        "/api/admin/apps/todo/metadata",
        json={"title": "新的标题", "featured": False, "order": 1000},
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["app"]["title"] == "新的标题"
    assert updated.json()["app"]["category"] == ""
    assert updated.json()["app"]["tags"] == []
    assert updated.json()["app"]["featured"] is False
    assert updated.json()["app"]["order"] == 1000
    saved = json.loads((app_dir / "app.json").read_text(encoding="utf-8"))
    assert saved == {"title": "新的标题", "future_field": {"keep": True}}

    # Invalid fields are rejected without modifying the file.
    invalid = env.client.put(
        "/api/admin/apps/todo/metadata",
        json={"accent": "red", "tags": "oops"},
        headers=headers,
    )
    assert invalid.status_code == 400
    assert "accent" in invalid.json()["error"]["message"]
    assert json.loads((app_dir / "app.json").read_text(encoding="utf-8")) == saved

    assert (
        env.client.put(
            "/api/admin/apps/todo/metadata",
            json={"title": "x"},
            headers={"X-CSRF-Token": "wrong"},
        ).status_code
        == 403
    )
    assert env.client.put("/api/admin/apps/missing/metadata", json={}, headers=headers).status_code == 404
    assert env.client.put("/api/admin/apps/BadName/metadata", json={}, headers=headers).status_code == 404
    assert env.client.put("/api/admin/apps/todo/metadata", json=[], headers=headers).status_code == 400


def test_collections_admin_create_patch_and_stats(env):
    headers = env.admin_client()
    created = env.client.post(
        "/api/admin/collections",
        json={"name": "todo.tasks", "mode": "doc", "schema_version": 2},
        headers=headers,
    )
    assert created.status_code == 201
    assert created.json()["collection"]["schema_version"] == 2

    duplicate = env.client.post(
        "/api/admin/collections",
        json={"name": "todo.tasks", "mode": "doc"},
        headers=headers,
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "collection_exists"

    invalid = env.client.post(
        "/api/admin/collections",
        json={"name": "Bad Name", "mode": "doc"},
        headers=headers,
    )
    assert invalid.status_code == 400

    patched = env.client.patch(
        "/api/admin/collections/todo.tasks", json={"schema_version": 3}, headers=headers
    )
    assert patched.status_code == 200
    assert patched.json()["collection"]["schema_version"] == 3

    mode_change = env.client.patch(
        "/api/admin/collections/todo.tasks", json={"mode": "kv"}, headers=headers
    )
    assert mode_change.status_code == 400

    unknown = env.client.patch(
        "/api/admin/collections/todo.tasks", json={"schema_version": 4, "x": 1}, headers=headers
    )
    assert unknown.status_code == 400

    missing = env.client.patch(
        "/api/admin/collections/nope", json={"schema_version": 1}, headers=headers
    )
    assert missing.status_code == 404

    _, token = env.create_client()
    env.batch(
        token,
        [
            {
                "mutation_id": "m-00000001",
                "collection": "todo.tasks",
                "id": "a",
                "op": "put",
                "base_rev": 0,
                "payload": 1,
            },
            {
                "mutation_id": "m-00000002",
                "collection": "todo.tasks",
                "id": "b",
                "op": "put",
                "base_rev": 0,
                "payload": 2,
            },
        ],
    )
    env.batch(
        token,
        [
            {
                "mutation_id": "m-00000003",
                "collection": "todo.tasks",
                "id": "b",
                "op": "delete",
                "base_rev": 1,
            }
        ],
    )
    listed = env.client.get("/api/admin/collections", headers=headers).json()["collections"]
    assert len(listed) == 1
    item = listed[0]
    assert item["name"] == "todo.tasks"
    assert item["record_count"] == 1
    assert item["tombstone_count"] == 1
    assert item["last_change_at"]


def test_admin_collection_delete_cascades_and_invalidates_clients(env):
    headers = env.admin_client()
    env.create_collection("del.notes", "doc")
    env.create_collection("keep.notes", "doc")
    scoped_client, scoped_token = env.create_client(
        name="scoped", collections=["del.notes", "keep.notes"]
    )
    all_client, all_token = env.create_client(name="all", collections=None)
    env.batch(
        scoped_token,
        [
            mutation("m-del-0001", collection="del.notes", record_id="a", base_rev=0, payload={"v": 1}),
            mutation("m-del-0002", collection="del.notes", record_id="b", base_rev=0, payload={"v": 2}),
            mutation("m-keep-0001", collection="keep.notes", record_id="k", base_rev=0, payload={"v": 9}),
        ],
    )
    env.batch(
        scoped_token,
        [mutation("m-del-0003", collection="del.notes", record_id="a", base_rev=1, op="delete")],
    )
    with env.db.read() as conn:
        old_head = int(conn.execute("SELECT value FROM meta WHERE key = 'last_seq'").fetchone()[0])

    no_csrf = env.client.delete("/api/admin/collections/del.notes")
    assert no_csrf.status_code == 403
    deleted = env.client.delete("/api/admin/collections/del.notes", headers=headers)
    assert deleted.status_code == 200, deleted.text
    payload = deleted.json()
    assert payload["ok"] is True
    assert payload["collection"] == "del.notes"
    assert payload["deleted"] == {
        "records": 2,
        "versions": 3,
        "change_log": 3,
        "mutations": 3,
        "clients_updated": 1,
    }

    remaining = env.client.get("/api/admin/collections", headers=headers).json()["collections"]
    assert [item["name"] for item in remaining] == ["keep.notes"]
    assert env.client.get("/api/admin/collections/del.notes/records", headers=headers).status_code == 404
    assert env.client.delete("/api/admin/collections/del.notes", headers=headers).status_code == 404
    with env.db.read() as conn:
        for table in ("records", "record_versions", "change_log"):
            count = conn.execute(
                f"SELECT COUNT(*) FROM {table} WHERE collection = ?", ("del.notes",)  # noqa: S608
            ).fetchone()[0]
            assert count == 0
        assert conn.execute("SELECT COUNT(*) FROM records WHERE collection = 'keep.notes'").fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM mutations WHERE result_json LIKE '%del.notes%'"
        ).fetchone()[0] == 0
        new_head = int(conn.execute("SELECT value FROM meta WHERE key = 'last_seq'").fetchone()[0])
        watermark = int(
            conn.execute("SELECT value FROM meta WHERE key = 'tombstone_watermark'").fetchone()[0]
        )
        scoped_row = conn.execute(
            "SELECT collections_json FROM clients WHERE id = ?", (scoped_client["id"],)
        ).fetchone()
        all_row = conn.execute(
            "SELECT collections_json FROM clients WHERE id = ?", (all_client["id"],)
        ).fetchone()
    assert new_head == old_head + 1
    assert watermark >= new_head
    assert json.loads(scoped_row[0]) == ["keep.notes"]
    assert json.loads(all_row[0]) is None

    # The scoped token lost access to the deleted collection and is told to resync.
    forbidden = env.client.get(
        "/api/v1/collections/del.notes/changes", headers=env.auth(scoped_token)
    )
    assert forbidden.status_code == 403
    resync = env.changes(scoped_token, "keep.notes", since=old_head)
    assert resync["resync_required"] is True
    # Unscoped clients still see the surviving collection.
    assert [c["name"] for c in env.client.get("/api/v1/collections", headers=env.auth(all_token)).json()["collections"]] == ["keep.notes"]


def test_collection_size_bytes_counts_live_payloads_and_versions(env):
    headers = env.admin_client()
    env.create_collection("size.notes", "doc")
    empty = env.client.get("/api/admin/collections", headers=headers).json()["collections"][0]
    assert empty["data_bytes"] == 0
    assert empty["history_bytes"] == 0
    assert empty["size_bytes"] == 0

    first = {"text": "你好"}
    second = {"text": "世界!"}
    put1 = env.client.put(
        "/api/admin/collections/size.notes/records/r1",
        json={"base_rev": 0, "payload": first, "mutation_id": "size-0000-0001"},
        headers=headers,
    )
    assert put1.status_code == 200
    put2 = env.client.put(
        "/api/admin/collections/size.notes/records/r1",
        json={"base_rev": 1, "payload": second, "mutation_id": "size-0000-0002"},
        headers=headers,
    )
    assert put2.status_code == 200

    def canonical(value: object) -> bytes:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")

    item = env.client.get("/api/admin/collections", headers=headers).json()["collections"][0]
    assert item["data_bytes"] == len(canonical(second))
    assert item["history_bytes"] == len(canonical(first)) + len(canonical(second))
    assert item["size_bytes"] == item["data_bytes"] + item["history_bytes"]


def _make_zip(files: dict[str, bytes | str], *, symlinks: dict[str, str] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in files.items():
            data = value.encode("utf-8") if isinstance(value, str) else value
            archive.writestr(name, data)
        for name, target in (symlinks or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, target)
    return buffer.getvalue()


def _upload_app(env, name: str, filename: str, data: bytes, *, headers: dict[str, str] | None = None):
    return env.client.post(
        f"/api/admin/apps?name={name}&filename={filename}",
        content=data,
        headers=headers if headers is not None else env.admin_client(),
    )


def _update_app(
    env,
    name: str,
    filename: str,
    data: bytes,
    *,
    overwrite_metadata: bool | None = None,
    headers: dict[str, str] | None = None,
):
    params = {"filename": filename}
    if overwrite_metadata is not None:
        params["overwrite_metadata"] = "true" if overwrite_metadata else "false"
    return env.client.put(
        f"/api/admin/apps/{name}",
        params=params,
        content=data,
        headers=headers if headers is not None else env.admin_client(),
    )


def test_create_hosted_app_from_single_html(env):
    headers = env.admin_client()
    html = (
        "<!doctype html><html><head><title>上传的单页应用</title>"
        '<meta name="description" content="来自 HTML 上传"></head><body>hello upload</body></html>'
    )
    no_csrf = env.client.post(
        "/api/admin/apps?name=uploaded.html&filename=page.html", content=html.encode()
    )
    assert no_csrf.status_code == 403

    created = _upload_app(env, "uploaded.html", "page.html", html.encode())
    assert created.status_code == 201, created.text
    app = created.json()["app"]
    assert app["name"] == "uploaded.html"
    assert app["title"] == "上传的单页应用"
    assert app["description"] == "来自 HTML 上传"
    assert app["url"] == "/apps/uploaded.html/"
    assert app["metadata_error"] is None
    assert (env.config.paths.apps_dir / "uploaded.html" / "index.html").read_text(encoding="utf-8") == html
    page = env.apps_client.get("/apps/uploaded.html/")
    assert page.status_code == 200 and "hello upload" in page.text

    duplicate = _upload_app(env, "uploaded.html", "page.html", html.encode())
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "app_exists"

    assert _upload_app(env, "Bad Name", "page.html", html.encode()).status_code == 400
    assert _upload_app(env, "bad.ext", "page.exe", html.encode()).status_code == 400
    assert _upload_app(env, "bad.empty", "page.html", b"").status_code == 400
    assert _upload_app(env, "bad.utf8", "page.html", b"\xff\xfe\x00").status_code == 400
    assert _upload_app(env, "bad.blank", "page.html", b"   \n").status_code == 400
    name_only = env.client.post("/api/admin/apps?name=onlyname", content=b"<html></html>", headers=headers)
    assert name_only.status_code == 400
    assert env.client.post("/api/admin/apps", content=b"x", headers=headers).status_code == 400


def test_create_hosted_app_from_zip_and_top_level_folder(env):
    zip_data = _make_zip(
        {
            "index.html": "<title>ZIP 首页</title><body>zip root</body>",
            "assets/app.js": "console.log('zip')",
            "assets/icon.png": b"\x89PNG\r\n\x1a\nfake",
            "app.json": json.dumps(
                {
                    "title": "ZIP 应用",
                    "description": "来自 ZIP",
                    "category": "工具",
                    "tags": ["zip", "测试"],
                },
                ensure_ascii=False,
            ),
            "__MACOSX/._index.html": b"junk",
            ".DS_Store": b"junk",
        }
    )
    created = _upload_app(env, "zipapp", "bundle.zip", zip_data)
    assert created.status_code == 201, created.text
    app = created.json()["app"]
    assert app["name"] == "zipapp"
    assert app["title"] == "ZIP 应用"
    assert app["description"] == "来自 ZIP"
    assert app["tags"] == ["zip", "测试"]
    root = env.config.paths.apps_dir / "zipapp"
    assert (root / "index.html").is_file()
    assert (root / "assets" / "app.js").read_text(encoding="utf-8") == "console.log('zip')"
    assert not (root / "__MACOSX").exists()
    assert not (root / ".DS_Store").exists()
    assert env.apps_client.get("/apps/zipapp/").status_code == 200
    assert env.apps_client.get("/apps/zipapp/assets/app.js").status_code == 200

    folder_zip = _make_zip(
        {
            "my-bundle/index.html": "<title>目录包</title>",
            "my-bundle/css/style.css": "body{color:red}",
        }
    )
    folder_created = _upload_app(env, "folderapp", "folder.zip", folder_zip)
    assert folder_created.status_code == 201, folder_created.text
    assert folder_created.json()["app"]["title"] == "目录包"
    assert (env.config.paths.apps_dir / "folderapp" / "index.html").is_file()
    assert (env.config.paths.apps_dir / "folderapp" / "css" / "style.css").is_file()


def test_update_hosted_app_preserves_or_overwrites_metadata(env):
    headers = env.admin_client()
    old_metadata = json.dumps(
        {
            "title": "旧标题",
            "description": "旧描述",
            "category": "旧分类",
            "tags": ["旧标签"],
            "unknown_field": "keep-me",
        },
        ensure_ascii=False,
    )
    created = _upload_app(
        env,
        "update.app",
        "v1.zip",
        _make_zip(
            {
                "index.html": "<title>v1 页面</title><body>v1</body>",
                "old.js": "old",
                "app.json": old_metadata,
            }
        ),
    )
    assert created.status_code == 201, created.text
    root = env.config.paths.apps_dir / "update.app"
    assert (root / "old.js").read_text(encoding="utf-8") == "old"

    v2_zip = _make_zip(
        {
            "index.html": "<title>v2 页面</title><body>v2</body>",
            "new.js": "new",
            "app.json": json.dumps(
                {"title": "新包标题", "category": "新分类", "tags": ["新标签"]},
                ensure_ascii=False,
            ),
        }
    )
    preserved = _update_app(env, "update.app", "v2.zip", v2_zip, overwrite_metadata=False)
    assert preserved.status_code == 200, preserved.text
    app = preserved.json()["app"]
    assert app["title"] == "旧标题"
    assert app["description"] == "旧描述"
    assert app["category"] == "旧分类"
    assert app["tags"] == ["旧标签"]
    assert app["metadata_error"] is None
    assert "v2" in (root / "index.html").read_text(encoding="utf-8")
    assert (root / "new.js").read_text(encoding="utf-8") == "new"
    assert not (root / "old.js").exists()
    raw_preserved = json.loads((root / "app.json").read_text(encoding="utf-8"))
    assert raw_preserved["title"] == "旧标题"
    assert raw_preserved["unknown_field"] == "keep-me"
    assert "v2" in env.apps_client.get("/apps/update.app/").text

    overwritten = _update_app(
        env,
        "update.app",
        "v3.zip",
        _make_zip(
            {
                "index.html": "<title>v3 页面</title><body>v3</body>",
                "app.json": json.dumps(
                    {
                        "title": "覆盖后的标题",
                        "description": "覆盖后的描述",
                        "category": "覆盖分类",
                        "tags": ["新标签"],
                    },
                    ensure_ascii=False,
                ),
            }
        ),
        overwrite_metadata=True,
    )
    assert overwritten.status_code == 200, overwritten.text
    app = overwritten.json()["app"]
    assert app["title"] == "覆盖后的标题"
    assert app["description"] == "覆盖后的描述"
    assert app["category"] == "覆盖分类"
    assert app["tags"] == ["新标签"]
    assert not (root / "new.js").exists()
    overwritten_meta = json.loads((root / "app.json").read_text(encoding="utf-8"))
    assert "unknown_field" not in overwritten_meta

    html_v4 = (
        "<!doctype html><html><head><title>HTML 页面标题</title>"
        '<meta name="description" content="HTML 页面描述"></head>'
        "<body>html v4</body></html>"
    )
    preserved_html = _update_app(
        env, "update.app", "v4.html", html_v4.encode(), overwrite_metadata=False
    )
    assert preserved_html.status_code == 200, preserved_html.text
    app = preserved_html.json()["app"]
    assert app["title"] == "覆盖后的标题"
    assert app["description"] == "覆盖后的描述"
    assert (root / "app.json").is_file()
    assert "html v4" in (root / "index.html").read_text(encoding="utf-8")

    html_v5 = (
        "<!doctype html><html><head><title>HTML 覆盖标题</title>"
        '<meta name="description" content="HTML 覆盖描述"></head>'
        "<body>html v5</body></html>"
    )
    overwritten_html = _update_app(
        env, "update.app", "v5.html", html_v5.encode(), overwrite_metadata=True
    )
    assert overwritten_html.status_code == 200, overwritten_html.text
    app = overwritten_html.json()["app"]
    assert app["title"] == "HTML 覆盖标题"
    assert app["description"] == "HTML 覆盖描述"
    assert app["category"] == ""
    assert app["tags"] == []
    assert app["metadata_error"] is None
    assert not (root / "app.json").exists()
    assert "html v5" in (root / "index.html").read_text(encoding="utf-8")

    # Omitting overwrite_metadata defaults to preserving existing metadata.
    env.client.put(
        "/api/admin/apps/update.app/metadata",
        json={"title": "默认保留标题"},
        headers=headers,
    )
    default_preserved = _update_app(env, "update.app", "v6.html", b"<title>v6</title>")
    assert default_preserved.status_code == 200, default_preserved.text
    assert default_preserved.json()["app"]["title"] == "默认保留标题"

    # If the existing app has no app.json, a package-provided app.json still applies.
    fresh = _upload_app(
        env, "fresh.app", "v1.html", b"<html><head><title>Fresh v1</title></head></html>"
    )
    assert fresh.status_code == 201, fresh.text
    fresh_zip = _make_zip(
        {
            "index.html": "<title>Fresh v2</title>",
            "app.json": json.dumps({"title": "包内元数据"}, ensure_ascii=False),
        }
    )
    fresh_updated = _update_app(
        env, "fresh.app", "v2.zip", fresh_zip, overwrite_metadata=False
    )
    assert fresh_updated.status_code == 200, fresh_updated.text
    assert fresh_updated.json()["app"]["title"] == "包内元数据"


def test_update_hosted_app_rejects_invalid_and_keeps_existing(env):
    headers = env.admin_client()
    original_html = "<!doctype html><html><head><title>旧应用</title></head><body>v1</body></html>"
    created = _upload_app(env, "stable.app", "v1.html", original_html.encode())
    assert created.status_code == 201, created.text
    meta = env.client.put(
        "/api/admin/apps/stable.app/metadata",
        json={"title": "稳定元数据", "tags": ["稳定"]},
        headers=headers,
    )
    assert meta.status_code == 200, meta.text
    root = env.config.paths.apps_dir / "stable.app"
    original_index = (root / "index.html").read_text(encoding="utf-8")
    original_meta = (root / "app.json").read_text(encoding="utf-8")

    cases: list[tuple[str, bytes]] = [
        ("bad.zip", b"not a zip"),
        ("missing.zip", _make_zip({"other.txt": "hello"})),
        (
            "badjson.zip",
            _make_zip({"index.html": "<title>x</title>", "app.json": "{not-json"}),
        ),
        ("page.exe", b"x"),
        ("page.html", b""),
    ]
    for filename, data in cases:
        response = _update_app(env, "stable.app", filename, data, overwrite_metadata=True)
        assert response.status_code == 400, (filename, response.text)
        assert (root / "index.html").read_text(encoding="utf-8") == original_index
        assert (root / "app.json").read_text(encoding="utf-8") == original_meta
        leftovers = [
            item
            for item in env.config.paths.apps_dir.iterdir()
            if item.name.startswith((".upload-", ".replace-"))
        ]
        assert leftovers == [], filename

    no_csrf = env.client.put(
        "/api/admin/apps/stable.app?filename=x.html", content=b"<html></html>"
    )
    assert no_csrf.status_code == 403
    missing = _update_app(
        env, "missing.app", "new.html", b"<html></html>", overwrite_metadata=False
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    invalid_flag = env.client.put(
        "/api/admin/apps/stable.app?filename=p.html&overwrite_metadata=maybe",
        content=b"<html></html>",
        headers=headers,
    )
    assert invalid_flag.status_code == 400
    assert invalid_flag.json()["error"]["details"]["field"] == "overwrite_metadata"
    missing_filename = env.client.put(
        "/api/admin/apps/stable.app",
        content=b"<html></html>",
        headers=headers,
    )
    assert missing_filename.status_code == 400
    assert "v1" in env.apps_client.get("/apps/stable.app/").text


def test_create_hosted_app_rejects_noncompliant_uploads(env, monkeypatch):
    import dataroost.domain.hosted_apps as hosted_apps

    cases: list[tuple[str, bytes]] = [
        ("broken.zip", b"not a zip"),
        ("missing-index.zip", _make_zip({"other.txt": "hello"})),
        ("nested-missing.zip", _make_zip({"bundle/readme.txt": "hello"})),
        (
            "traversal.zip",
            _make_zip({"index.html": "<title>x</title>", "../evil.txt": "bad"}),
        ),
        (
            "absolute.zip",
            _make_zip({"index.html": "<title>x</title>", "/evil.txt": "bad"}),
        ),
        (
            "backslash.zip",
            _make_zip({"index.html": "<title>x</title>", "assets\\app.js": "bad"}),
        ),
        (
            "hidden.zip",
            _make_zip({"index.html": "<title>x</title>", ".env": "SECRET=1"}),
        ),
        (
            "bad-ext.zip",
            _make_zip({"index.html": "<title>x</title>", "run.wasm": b"\x00asm"}),
        ),
        (
            "symlink.zip",
            _make_zip({"index.html": "<title>x</title>"}, symlinks={"link.html": "/etc/passwd"}),
        ),
        (
            "duplicate.zip",
            _make_zip({"index.html": "<title>x</title>", "Index.html": "<title>dup</title>"}),
        ),
        (
            "two-roots.zip",
            _make_zip({"a/index.html": "<title>a</title>", "b/index.html": "<title>b</title>"}),
        ),
        (
            "bad-json.zip",
            _make_zip({"index.html": "<title>x</title>", "app.json": "{not-json"}),
        ),
        (
            "bad-index.zip",
            _make_zip({"index.html": b"\xff\xfe\x00"}),
        ),
    ]
    for filename, data in cases:
        response = _upload_app(env, "rejected", filename, data)
        assert response.status_code == 400, (filename, response.text)
        assert not (env.config.paths.apps_dir / "rejected").exists()
        leftovers = [p for p in env.config.paths.apps_dir.iterdir() if p.name.startswith(".upload-")]
        assert leftovers == [], filename

    monkeypatch.setattr(hosted_apps, "_MAX_APP_FILES", 2)
    too_many = _make_zip({"index.html": "<title>x</title>", "a.js": "1", "b.js": "2"})
    response = _upload_app(env, "toomany", "many.zip", too_many)
    assert response.status_code == 400
    assert "最多包含 2 个文件" in response.json()["error"]["message"]
    monkeypatch.setattr(hosted_apps, "_MAX_APP_TOTAL_BYTES", 100)
    too_large = _make_zip({"index.html": "<title>x</title>" + ("a" * 200)})
    response = _upload_app(env, "toolarge", "large.zip", too_large)
    assert response.status_code == 400
    assert "总大小" in response.json()["error"]["message"]
    assert not (env.config.paths.apps_dir / "toomany").exists()
    assert not (env.config.paths.apps_dir / "toolarge").exists()


def test_cleanup_stale_upload_temp_dirs(tmp_path):
    import dataroost.domain.hosted_apps as hosted_apps

    apps_dir = tmp_path / "apps"
    apps_dir.mkdir()
    stale = apps_dir / ".upload-stale"
    stale.mkdir()
    (stale / "index.html").write_text("partial", encoding="utf-8")
    real = apps_dir / "realapp"
    real.mkdir()
    (real / "index.html").write_text("keep", encoding="utf-8")
    symlink = apps_dir / ".upload-link"
    symlink.symlink_to(real, target_is_directory=True)
    file_entry = apps_dir / ".upload-file"
    file_entry.write_text("keep file", encoding="utf-8")

    assert hosted_apps.cleanup_stale_upload_dirs(apps_dir) == 1
    assert not stale.exists()
    assert real.exists()
    assert symlink.is_symlink()
    assert file_entry.exists()

    restore_backup = apps_dir / ".replace-0123456789ab-ghostapp"
    restore_backup.mkdir()
    (restore_backup / "index.html").write_text("ghost", encoding="utf-8")
    duplicate_backup = apps_dir / ".replace-0123456789ac-realapp"
    duplicate_backup.mkdir()
    (duplicate_backup / "index.html").write_text("stale backup", encoding="utf-8")
    assert hosted_apps.cleanup_stale_upload_dirs(apps_dir) == 2
    assert not restore_backup.exists()
    assert (apps_dir / "ghostapp" / "index.html").read_text(encoding="utf-8") == "ghost"
    assert not duplicate_backup.exists()
    assert (apps_dir / "realapp" / "index.html").read_text(encoding="utf-8") == "keep"
    assert hosted_apps.cleanup_stale_upload_dirs(tmp_path / "missing") == 0


def test_create_hosted_app_enforces_request_body_limit(make_env):
    env = make_env(
        limits={"max_request_bytes": 4096, "max_app_upload_bytes": 4096, "max_payload_bytes": 4000}
    )
    headers = env.admin_client()
    response = _upload_app(env, "bigpage", "big.html", b"<html>" + (b"x" * 5000), headers=headers)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"
    assert not (env.config.paths.apps_dir / "bigpage").exists()


def test_app_upload_uses_separate_limit_above_max_request_bytes(env):
    payload = b"<!doctype html><title>large app</title>" + (b"x" * (5 * 1024 * 1024))
    assert env.config.limits.max_request_bytes == 4 * 1024 * 1024
    response = _upload_app(env, "large.app", "large.html", payload)
    assert response.status_code == 201, response.text
    target = env.config.paths.apps_dir / "large.app" / "index.html"
    assert target.stat().st_size == len(payload)

    updated = _update_app(env, "large.app", "large-v2.html", payload, overwrite_metadata=True)
    assert updated.status_code == 200, updated.text
    assert target.stat().st_size == len(payload)


def test_admin_record_put_strict_optimistic_locking_and_replay(env):
    env.create_collection("kv.items", "kv")
    env.create_collection("doc.notes", "doc")
    headers = env.admin_client()

    created = env.client.put(
        "/api/admin/collections/doc.notes/records/n1",
        json={"base_rev": 0, "payload": {"title": "one"}, "mutation_id": "11111111-1111-1111-1111-111111111111"},
        headers=headers,
    )
    assert created.status_code == 200
    body = created.json()
    assert body["status"] == "applied" and body["replayed"] is False
    assert body["record"]["rev"] == 1 and body["record"]["payload"] == {"title": "one"}

    replay = env.client.put(
        "/api/admin/collections/doc.notes/records/n1",
        json={"base_rev": 0, "payload": {"title": "changed"}, "mutation_id": "11111111-1111-1111-1111-111111111111"},
        headers=headers,
    )
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert replay.json()["record"] == body["record"]

    updated = env.client.put(
        "/api/admin/collections/doc.notes/records/n1",
        json={"base_rev": 1, "payload": {"title": "two"}, "mutation_id": "22222222-2222-2222-2222-222222222222"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["record"]["rev"] == 2

    stale = env.client.put(
        "/api/admin/collections/doc.notes/records/n1",
        json={"base_rev": 1, "payload": {"title": "stale"}, "mutation_id": "33333333-3333-3333-3333-333333333333"},
        headers=headers,
    )
    assert stale.status_code == 409
    stale_body = stale.json()
    assert stale_body["error"]["code"] == "rev_mismatch"
    assert stale_body["current"]["rev"] == 2
    assert stale_body["current"]["payload"] == {"title": "two"}

    # Admin edits are strict even for kv collections (no LWW fallback).
    kv_create = env.client.put(
        "/api/admin/collections/kv.items/records/k1",
        json={"base_rev": 0, "payload": "v1", "mutation_id": "44444444-4444-4444-4444-444444444444"},
        headers=headers,
    )
    assert kv_create.status_code == 200
    env.client.put(
        "/api/admin/collections/kv.items/records/k1",
        json={"base_rev": 1, "payload": "v2", "mutation_id": "55555555-5555-5555-5555-555555555555"},
        headers=headers,
    )
    kv_stale = env.client.put(
        "/api/admin/collections/kv.items/records/k1",
        json={"base_rev": 1, "payload": "v3", "mutation_id": "66666666-6666-6666-6666-666666666666"},
        headers=headers,
    )
    assert kv_stale.status_code == 409
    assert kv_stale.json()["current"]["payload"] == "v2"

    # Missing collection / record.
    missing_coll = env.client.put(
        "/api/admin/collections/nope/records/x",
        json={"base_rev": 0, "payload": 1, "mutation_id": "77777777-7777-7777-7777-777777777777"},
        headers=headers,
    )
    assert missing_coll.status_code == 404
    missing_record = env.client.get("/api/admin/collections/doc.notes/records/missing", headers=headers)
    assert missing_record.status_code == 404

    # Validation failures.
    bad_rev = env.client.put(
        "/api/admin/collections/doc.notes/records/x",
        json={"base_rev": True, "payload": 1, "mutation_id": "88888888-8888-8888-8888-888888888888"},
        headers=headers,
    )
    assert bad_rev.status_code == 400
    bad_payload = env.client.put(
        "/api/admin/collections/doc.notes/records/x",
        content='{"base_rev": 0, "payload": {"a": NaN}, "mutation_id": "99999999-9999-9999-9999-999999999999"}',
        headers={**headers, "Content-Type": "application/json"},
    )
    assert bad_payload.status_code == 400
    missing_payload = env.client.put(
        "/api/admin/collections/doc.notes/records/x",
        json={"base_rev": 0, "mutation_id": "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"},
        headers=headers,
    )
    assert missing_payload.status_code == 400


def test_admin_record_list_filters_and_pagination(env):
    env.create_collection("todo.tasks", "doc")
    headers = env.admin_client()
    for index in range(1, 6):
        response = env.client.put(
            f"/api/admin/collections/todo.tasks/records/task-{index}",
            json={
                "base_rev": 0,
                "payload": {"index": index},
                "mutation_id": f"put-0000-{index:04d}",
            },
            headers=headers,
        )
        assert response.status_code == 200
    deleted = env.client.post(
        "/api/admin/collections/todo.tasks/records/task-2/delete",
        json={"base_rev": 1, "mutation_id": "delete-0000-0001"},
        headers=headers,
    )
    assert deleted.status_code == 200 and deleted.json()["record"]["deleted"] is True

    default = env.client.get("/api/admin/collections/todo.tasks/records", headers=headers).json()
    assert default["total"] == 4
    # Records are ordered by most recently updated first (seq breaks timestamp ties).
    assert [item["id"] for item in default["items"]] == ["task-5", "task-4", "task-3", "task-1"]
    assert "payload" not in default["items"][0]
    assert default["items"][0]["rev"] == 1

    include = env.client.get(
        "/api/admin/collections/todo.tasks/records?deleted=include", headers=headers
    ).json()
    assert include["total"] == 5
    only = env.client.get(
        "/api/admin/collections/todo.tasks/records?deleted=only", headers=headers
    ).json()
    assert [item["id"] for item in only["items"]] == ["task-2"]
    assert only["items"][0]["deleted"] is True

    prefix = env.client.get(
        "/api/admin/collections/todo.tasks/records?q=task-&offset=1&limit=2", headers=headers
    ).json()
    assert prefix["total"] == 4
    assert prefix["offset"] == 1 and prefix["limit"] == 2
    assert [item["id"] for item in prefix["items"]] == ["task-4", "task-3"]

    # Updating an older record moves it to the front of the list.
    updated = env.client.put(
        "/api/admin/collections/todo.tasks/records/task-1",
        json={"base_rev": 1, "payload": {"index": 10}, "mutation_id": "update-0000-0001"},
        headers=headers,
    )
    assert updated.status_code == 200
    reordered = env.client.get(
        "/api/admin/collections/todo.tasks/records?limit=2", headers=headers
    ).json()
    assert [item["id"] for item in reordered["items"]] == ["task-1", "task-5"]

    assert env.client.get(
        "/api/admin/collections/todo.tasks/records?q=Task", headers=headers
    ).json()["total"] == 0  # case-sensitive prefix
    assert env.client.get(
        "/api/admin/collections/todo.tasks/records?deleted=bogus", headers=headers
    ).status_code == 400
    assert env.client.get(
        "/api/admin/collections/todo.tasks/records?limit=9999", headers=headers
    ).status_code == 400
    assert env.client.get("/api/admin/collections/nope/records", headers=headers).status_code == 404

    detail = env.client.get("/api/admin/collections/todo.tasks/records/task-2", headers=headers)
    assert detail.status_code == 200
    record = detail.json()["record"]
    assert record["deleted"] is True and record["payload"] is None and record["rev"] == 2


def test_admin_delete_and_resurrect_record(env):
    env.create_collection("todo.tasks", "doc")
    headers = env.admin_client()
    env.client.put(
        "/api/admin/collections/todo.tasks/records/r1",
        json={"base_rev": 0, "payload": {"a": 1}, "mutation_id": "put-0000-0001"},
        headers=headers,
    )
    stale = env.client.post(
        "/api/admin/collections/todo.tasks/records/r1/delete",
        json={"base_rev": 5, "mutation_id": "delete-0000-0001"},
        headers=headers,
    )
    assert stale.status_code == 409
    assert stale.json()["current"]["rev"] == 1

    deleted = env.client.post(
        "/api/admin/collections/todo.tasks/records/r1/delete",
        json={"base_rev": 1, "mutation_id": "delete-0000-0002"},
        headers=headers,
    )
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "applied"
    assert deleted.json()["record"]["deleted"] is True
    assert deleted.json()["record"]["rev"] == 2

    repeat = env.client.post(
        "/api/admin/collections/todo.tasks/records/r1/delete",
        json={"base_rev": 2, "mutation_id": "delete-0000-0003"},
        headers=headers,
    )
    assert repeat.status_code == 200
    assert repeat.json()["status"] == "noop"
    assert repeat.json()["record"]["rev"] == 2

    missing = env.client.post(
        "/api/admin/collections/todo.tasks/records/none/delete",
        json={"base_rev": 0, "mutation_id": "delete-0000-0004"},
        headers=headers,
    )
    assert missing.status_code == 200
    assert missing.json()["status"] == "noop" and missing.json()["record"] is None

    resurrect = env.client.put(
        "/api/admin/collections/todo.tasks/records/r1",
        json={"base_rev": 2, "payload": {"restored": True}, "mutation_id": "put-0000-0002"},
        headers=headers,
    )
    assert resurrect.status_code == 200
    assert resurrect.json()["record"]["rev"] == 3
    assert resurrect.json()["record"]["deleted"] is False
    assert resurrect.json()["record"]["payload"] == {"restored": True}


def test_versions_list_detail_and_restore(env):
    env.create_collection("todo.tasks", "doc")
    headers = env.admin_client()
    for index, payload in enumerate(["v1", "v2", "v3"], start=1):
        response = env.client.put(
            "/api/admin/collections/todo.tasks/records/r1",
            json={
                "base_rev": index - 1,
                "payload": payload,
                "mutation_id": f"put-0000-000{index}",
            },
            headers=headers,
        )
        assert response.status_code == 200
    env.client.post(
        "/api/admin/collections/todo.tasks/records/r1/delete",
        json={"base_rev": 3, "mutation_id": "delete-0000-0001"},
        headers=headers,
    )

    versions = env.client.get(
        "/api/admin/collections/todo.tasks/records/r1/versions", headers=headers
    ).json()
    assert [item["rev"] for item in versions["items"]] == [4, 3, 2, 1]
    assert versions["items"][0]["deleted"] is True and versions["items"][0]["op"] == "delete"
    assert versions["items"][1]["payload_bytes"] == len(b'"v3"')
    assert "payload" not in versions["items"][1]
    assert versions["has_more"] is False

    page = env.client.get(
        "/api/admin/collections/todo.tasks/records/r1/versions?limit=2", headers=headers
    ).json()
    assert [item["rev"] for item in page["items"]] == [4, 3]
    assert page["has_more"] is True
    page2 = env.client.get(
        "/api/admin/collections/todo.tasks/records/r1/versions?before_rev=3&limit=2",
        headers=headers,
    ).json()
    assert [item["rev"] for item in page2["items"]] == [2, 1]

    detail = env.client.get(
        "/api/admin/collections/todo.tasks/records/r1/versions/1", headers=headers
    ).json()["version"]
    assert detail["payload"] == "v1" and detail["deleted"] is False and detail["op"] == "put"
    tombstone = env.client.get(
        "/api/admin/collections/todo.tasks/records/r1/versions/4", headers=headers
    ).json()["version"]
    assert tombstone["deleted"] is True and tombstone["payload"] is None
    assert env.client.get(
        "/api/admin/collections/todo.tasks/records/r1/versions/99", headers=headers
    ).status_code == 404
    assert env.client.get(
        "/api/admin/collections/todo.tasks/records/r1/versions/abc", headers=headers
    ).status_code == 400

    # Stale base_rev conflicts and returns current record.
    stale = env.client.post(
        "/api/admin/collections/todo.tasks/records/r1/restore",
        json={"version_rev": 1, "base_rev": 3, "mutation_id": "restore-0000-0001"},
        headers=headers,
    )
    assert stale.status_code == 409
    assert stale.json()["current"]["rev"] == 4

    # Restoring a tombstone version is rejected.
    deleted_version = env.client.post(
        "/api/admin/collections/todo.tasks/records/r1/restore",
        json={"version_rev": 4, "base_rev": 4, "mutation_id": "restore-0000-0002"},
        headers=headers,
    )
    assert deleted_version.status_code == 400

    missing_version = env.client.post(
        "/api/admin/collections/todo.tasks/records/r1/restore",
        json={"version_rev": 99, "base_rev": 4, "mutation_id": "restore-0000-0003"},
        headers=headers,
    )
    assert missing_version.status_code == 404

    restored = env.client.post(
        "/api/admin/collections/todo.tasks/records/r1/restore",
        json={"version_rev": 1, "base_rev": 4, "mutation_id": "restore-0000-0004"},
        headers=headers,
    )
    assert restored.status_code == 200
    body = restored.json()
    assert body["record"]["rev"] == 5
    assert body["record"]["deleted"] is False
    assert body["record"]["payload"] == "v1"
    assert body["status"] == "applied"

    replay = env.client.post(
        "/api/admin/collections/todo.tasks/records/r1/restore",
        json={"version_rev": 1, "base_rev": 4, "mutation_id": "restore-0000-0004"},
        headers=headers,
    )
    assert replay.status_code == 200 and replay.json()["replayed"] is True

    # History is append-only: the restore added rev 5 with op=restore; old rows unchanged.
    all_versions = env.client.get(
        "/api/admin/collections/todo.tasks/records/r1/versions", headers=headers
    ).json()["items"]
    assert [item["rev"] for item in all_versions] == [5, 4, 3, 2, 1]
    assert all_versions[0]["op"] == "restore"

    # Admin edits propagate to sync clients via seq/rev.
    _, token = env.create_client()
    changes = env.changes(token, "todo.tasks", since=0)
    assert changes["records"][0]["rev"] == 5
    assert changes["records"][0]["payload"] == "v1"
    assert changes["records"][0]["updated_by"] == "admin"


def test_client_management(env):
    headers = env.admin_client()
    env.create_collection("todo.tasks", "doc")
    created = env.client.post(
        "/api/admin/clients",
        json={"name": "页面滚动按钮扩展", "kind": "extension", "collections": ["todo.tasks", "todo.tasks"]},
        headers=headers,
    )
    assert created.status_code == 201
    data = created.json()
    client = data["client"]
    token = data["token"]
    assert token.startswith("dr_") and len(token) > 30
    assert client["id"].startswith("cl_")
    assert client["collections"] == ["todo.tasks"]
    assert client["token_hint"] == token[:10]
    assert client["revoked_at"] is None
    assert client["expires_at"] is None

    # Token is hashed in the database, never stored in plaintext.
    with env.db.read() as conn:
        row = conn.execute("SELECT token_hash FROM clients WHERE id = ?", (client["id"],)).fetchone()
    assert row["token_hash"] != token
    assert token not in row["token_hash"]
    assert len(row["token_hash"]) == 64
    assert token not in str(env.client.get("/api/admin/clients", headers=headers).json())
    assert "token_hash" not in str(env.client.get("/api/admin/clients", headers=headers).json())

    # Restrictive whitelist actually limits sync API access.
    assert env.client.get("/api/v1/meta", headers=env.auth(token)).status_code == 200
    assert env.put_collection(token, "other.coll", "kv").status_code == 403
    assert len(env.changes(token, "todo.tasks")["records"]) == 0

    # last_seen_at is updated lazily after authenticated requests.
    listed = env.client.get("/api/admin/clients", headers=headers).json()["clients"]
    assert listed[0]["last_seen_at"] is not None

    invalid_kind = env.client.post(
        "/api/admin/clients",
        json={"name": "x", "kind": "browser", "collections": None},
        headers=headers,
    )
    assert invalid_kind.status_code == 400
    invalid_collection = env.client.post(
        "/api/admin/clients",
        json={"name": "x", "kind": "app", "collections": ["Bad Name"]},
        headers=headers,
    )
    assert invalid_collection.status_code == 400
    empty_name = env.client.post(
        "/api/admin/clients",
        json={"name": "  ", "kind": "app", "collections": None},
        headers=headers,
    )
    assert empty_name.status_code == 400

    rotated = env.client.post(
        f"/api/admin/clients/{client['id']}/rotate", headers=headers
    )
    assert rotated.status_code == 200
    new_token = rotated.json()["token"]
    assert new_token != token
    assert env.client.get("/api/v1/meta", headers=env.auth(token)).status_code == 401
    assert env.client.get("/api/v1/meta", headers=env.auth(new_token)).status_code == 200

    revoked = env.client.post(
        f"/api/admin/clients/{client['id']}/revoke", headers=headers
    )
    assert revoked.status_code == 200
    assert revoked.json()["client"]["revoked_at"] is not None
    assert env.client.get("/api/v1/meta", headers=env.auth(new_token)).status_code == 401

    rotate_revoked = env.client.post(
        f"/api/admin/clients/{client['id']}/rotate", headers=headers
    )
    assert rotate_revoked.status_code == 409
    assert rotate_revoked.json()["error"]["code"] == "client_revoked"

    assert env.client.post("/api/admin/clients/cl_missing/revoke", headers=headers).status_code == 404
    assert env.client.post("/api/admin/clients/cl_missing/rotate", headers=headers).status_code == 404


def test_client_expiry_update_and_delete_revoked(env):
    headers = env.admin_client()
    created = env.client.post(
        "/api/admin/clients",
        json={
            "name": "临时客户端",
            "kind": "app",
            "collections": None,
            "expires_at": "2099-01-01T00:00:00Z",
        },
        headers=headers,
    )
    assert created.status_code == 201, created.text
    data = created.json()
    client = data["client"]
    token = data["token"]
    assert client["expires_at"] == "2099-01-01T00:00:00.000Z"
    assert env.client.get("/api/v1/meta", headers=env.auth(token)).status_code == 200

    for bad in ("not-a-date", "2000-01-01T00:00:00Z", "", 123):
        invalid = env.client.post(
            "/api/admin/clients",
            json={"name": "bad", "kind": "app", "collections": None, "expires_at": bad},
            headers=headers,
        )
        assert invalid.status_code == 400, bad

    patched = env.client.patch(
        f"/api/admin/clients/{client['id']}/expiry",
        json={"expires_at": "2099-05-06T07:08:09Z"},
        headers=headers,
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["client"]["expires_at"] == "2099-05-06T07:08:09.000Z"
    missing_field = env.client.patch(
        f"/api/admin/clients/{client['id']}/expiry", json={}, headers=headers
    )
    assert missing_field.status_code == 400
    past_update = env.client.patch(
        f"/api/admin/clients/{client['id']}/expiry",
        json={"expires_at": "2000-01-01T00:00:00Z"},
        headers=headers,
    )
    assert past_update.status_code == 400

    # Force the token into the past to verify auth rejection and status reporting.
    with env.db.write() as conn:
        conn.execute(
            "UPDATE clients SET expires_at = '2000-01-01T00:00:00.000Z' WHERE id = ?",
            (client["id"],),
        )
    expired_auth = env.client.get("/api/v1/meta", headers=env.auth(token))
    assert expired_auth.status_code == 401
    assert "过期" in expired_auth.json()["error"]["message"]
    overview = env.client.get("/api/admin/overview", headers=headers).json()
    assert overview["clients_count"] == 0
    assert overview["clients_total"] == 1
    rotate_expired = env.client.post(
        f"/api/admin/clients/{client['id']}/rotate", headers=headers
    )
    assert rotate_expired.status_code == 409
    assert rotate_expired.json()["error"]["code"] == "client_expired"

    # Extending the expiry makes the existing token usable again.
    extended = env.client.patch(
        f"/api/admin/clients/{client['id']}/expiry",
        json={"expires_at": "2099-01-01T00:00:00Z"},
        headers=headers,
    )
    assert extended.status_code == 200
    assert env.client.get("/api/v1/meta", headers=env.auth(token)).status_code == 200
    cleared = env.client.patch(
        f"/api/admin/clients/{client['id']}/expiry",
        json={"expires_at": None},
        headers=headers,
    )
    assert cleared.status_code == 200
    assert cleared.json()["client"]["expires_at"] is None

    # Active clients cannot be deleted; revoked clients can.
    delete_active = env.client.delete(
        f"/api/admin/clients/{client['id']}", headers=headers
    )
    assert delete_active.status_code == 409
    assert delete_active.json()["error"]["code"] == "client_not_revoked"
    assert (
        env.client.post(f"/api/admin/clients/{client['id']}/revoke", headers=headers).status_code
        == 200
    )
    patch_revoked = env.client.patch(
        f"/api/admin/clients/{client['id']}/expiry",
        json={"expires_at": None},
        headers=headers,
    )
    assert patch_revoked.status_code == 409
    assert patch_revoked.json()["error"]["code"] == "client_revoked"
    wrong_csrf = env.client.delete(
        f"/api/admin/clients/{client['id']}",
        headers={"X-CSRF-Token": "wrong"},
    )
    assert wrong_csrf.status_code == 403
    deleted = env.client.delete(
        f"/api/admin/clients/{client['id']}", headers=headers
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True, "client_id": client["id"]}
    listed_ids = [
        item["id"]
        for item in env.client.get("/api/admin/clients", headers=headers).json()["clients"]
    ]
    assert client["id"] not in listed_ids
    assert (
        env.client.delete(f"/api/admin/clients/{client['id']}", headers=headers).status_code
        == 404
    )
    assert (
        env.client.delete("/api/admin/clients/cl_missing", headers=headers).status_code
        == 404
    )


def test_backups_api_create_list_download_and_validation(env):
    headers = env.admin_client()
    env.create_collection("todo.tasks", "doc")

    no_csrf = env.client.post("/api/admin/backups")
    assert no_csrf.status_code == 403

    created = env.client.post("/api/admin/backups", headers=headers)
    assert created.status_code == 201
    backup = created.json()["backup"]
    assert backup["filename"].startswith("dataroost-") and backup["filename"].endswith("Z.db")
    assert backup["kind"] == "dataroost"
    assert backup["size"] > 0
    assert backup["created_at"].endswith("Z")
    backup_path = env.config.paths.backups_dir / backup["filename"]
    assert backup_path.is_file()
    assert (backup_path.stat().st_mode & 0o777) == 0o600

    listed = env.client.get("/api/admin/backups", headers=headers).json()["backups"]
    assert [item["filename"] for item in listed] == [backup["filename"]]

    download = env.client.get(f"/api/admin/backups/{backup['filename']}", headers=headers)
    assert download.status_code == 200
    assert download.content.startswith(b"SQLite format 3\x00")
    assert "attachment" in download.headers["content-disposition"]
    assert download.headers["cache-control"] == "no-store"

    # Downloaded backup is a valid intact SQLite database with the collection row.
    copy_path = env.config.paths.data_dir / "downloaded.db"
    copy_path.write_bytes(download.content)
    conn = sqlite3.connect(copy_path)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        names = [row[0] for row in conn.execute("SELECT name FROM collections")]
        assert names == ["todo.tasks"]
    finally:
        conn.close()

    for bad_name in ("evil.db", "..%2F..%2Fdataroost.db", "dataroost-20260101T000000Z.db.bak", "dataroost-2026.db"):
        response = env.client.get(f"/api/admin/backups/{bad_name}", headers=headers)
        assert response.status_code == 404, bad_name

    # Symlinks with valid-looking names are never listed or served.
    outside = env.config.paths.data_dir / "outside.db"
    outside.write_bytes(download.content)
    symlink = env.config.paths.backups_dir / "dataroost-20990101T000000Z.db"
    symlink.symlink_to(outside)
    listed = env.client.get("/api/admin/backups", headers=headers).json()["backups"]
    assert symlink.name not in [item["filename"] for item in listed]
    assert env.client.get(f"/api/admin/backups/{symlink.name}", headers=headers).status_code == 404

    overview = env.client.get("/api/admin/overview", headers=headers).json()
    assert overview["backups_count"] >= 1
    assert overview["latest_backup"]["filename"] == backup["filename"]
