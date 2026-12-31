from __future__ import annotations

from datetime import timedelta

import pytest

from conftest import mutation
from dataroost.domain.timeutil import utc_now
from dataroost.maintenance import cleanup_database


def test_health_is_public_and_minimal(env):
    response = env.client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "0.6.0"}
    assert response.headers["content-type"] == "application/json; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-request-id"]


def test_meta_requires_auth_and_hides_internals(env):
    assert env.client.get("/api/v1/meta").status_code == 401
    _, token = env.create_client()
    response = env.client.get("/api/v1/meta", headers=env.auth(token))
    assert response.status_code == 200
    data = response.json()
    assert data["protocol_version"] == 1
    assert data["server_version"]
    assert data["head"] == 0
    assert data["limits"]["max_payload_bytes"] == 524288
    assert data["limits"]["max_request_bytes"] == 4194304
    assert "data_dir" not in str(data)
    assert token not in str(data)


@pytest.mark.parametrize(
    "header",
    [
        None,
        "",
        "Bearer",
        "Basic abc",
        "Bearer wrong-token",
        "Bearer dr_doesnotexist",
    ],
)
def test_invalid_authorization_rejected(env, header):
    headers = {} if header is None else {"Authorization": header}
    response = env.client.get("/api/v1/meta", headers=headers)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_revoked_token_cannot_access_sync_api(env):
    client, token = env.create_client()
    assert env.client.get("/api/v1/meta", headers=env.auth(token)).status_code == 200
    response = env.client.post(
        f"/api/admin/clients/{client['id']}/revoke", headers=env.admin_client()
    )
    assert response.status_code == 200
    assert env.client.get("/api/v1/meta", headers=env.auth(token)).status_code == 401


def test_put_collection_is_idempotent_and_mode_immutable(env):
    _, token = env.create_client()
    first = env.put_collection(token, "todo.tasks", "doc")
    assert first.status_code == 201
    assert first.json()["collection"]["mode"] == "doc"
    again = env.put_collection(token, "todo.tasks", "doc")
    assert again.status_code == 200
    assert again.json()["collection"]["name"] == "todo.tasks"
    mismatch = env.put_collection(token, "todo.tasks", "kv")
    assert mismatch.status_code == 409
    body = mismatch.json()
    assert body["error"]["code"] == "collection_mode_mismatch"
    assert body["error"]["details"]["existing_mode"] == "doc"

    for bad_name in ("Todo", "bad name", "_x", "a/b"):
        response = env.put_collection(token, bad_name, "doc")
        assert response.status_code in (400, 404)
    bad_mode = env.client.put(
        "/api/v1/collections/valid.name", json={"mode": "blob"}, headers=env.auth(token)
    )
    assert bad_mode.status_code == 400
    missing_mode = env.client.put(
        "/api/v1/collections/valid.name", json={}, headers=env.auth(token)
    )
    assert missing_mode.status_code == 400


def test_collection_whitelist_hides_existence(env):
    env.create_collection("todo.tasks", "doc")
    env.create_collection("other.collection", "doc")
    _, token = env.create_client(collections=["todo.tasks"])
    listed = env.client.get("/api/v1/collections", headers=env.auth(token)).json()["collections"]
    assert [item["name"] for item in listed] == ["todo.tasks"]

    assert env.put_collection(token, "new.collection", "kv").status_code == 403
    forbidden_existing = env.client.get(
        "/api/v1/collections/other.collection/changes", headers=env.auth(token)
    )
    forbidden_missing = env.client.get(
        "/api/v1/collections/missing.collection/changes", headers=env.auth(token)
    )
    assert forbidden_existing.status_code == 403
    assert forbidden_missing.status_code == 403
    assert forbidden_existing.json()["error"]["code"] == forbidden_missing.json()["error"]["code"] == "forbidden"
    assert forbidden_existing.json()["error"]["message"] == forbidden_missing.json()["error"]["message"]

    results = env.batch(
        token,
        [
            mutation("m-00000001", collection="todo.tasks", record_id="a", payload=1),
            mutation("m-00000002", collection="other.collection", record_id="b", payload=2),
        ],
    )
    assert results[0]["status"] == "applied"
    assert results[1]["status"] == "error"
    assert results[1]["error"]["code"] == "forbidden"


def test_changes_pagination_fixed_until_and_concurrent_write(env):
    env.create_collection("kv.items", "kv")
    _, token = env.create_client()
    mutations = [
        mutation(f"m-0000000{i}", collection="kv.items", record_id=f"k{i}", payload={"n": i})
        for i in range(1, 6)
    ]
    env.batch(token, mutations)

    page1 = env.changes(token, "kv.items", since=0, limit=2)
    assert page1["until"] == 5 and page1["head"] == 5
    assert page1["has_more"] is True and page1["next_since"] == 2
    assert [r["seq"] for r in page1["records"]] == [1, 2]
    assert [r["id"] for r in page1["records"]] == ["k1", "k2"]
    fixed_until = page1["until"]

    # A concurrent write lands at seq 6 while pagination holds until=5.
    env.batch(
        token,
        [mutation("m-00000009", collection="kv.items", record_id="k9", payload={"n": 9})],
    )

    page2 = env.changes(token, "kv.items", since=page1["next_since"], until=fixed_until, limit=2)
    assert [r["seq"] for r in page2["records"]] == [3, 4]
    assert page2["has_more"] is True and page2["next_since"] == 4
    page3 = env.changes(token, "kv.items", since=page2["next_since"], until=fixed_until, limit=2)
    assert [r["seq"] for r in page3["records"]] == [5]
    assert page3["has_more"] is False and page3["next_since"] == fixed_until

    incremental = env.changes(token, "kv.items", since=fixed_until)
    assert [r["seq"] for r in incremental["records"]] == [6]
    assert incremental["next_since"] == 6

    empty = env.changes(token, "kv.items", since=6)
    assert empty["records"] == [] and empty["has_more"] is False and empty["next_since"] == 6


def test_changes_includes_tombstones(env):
    env.create_collection("kv.items", "kv")
    _, token = env.create_client()
    env.batch(token, [mutation("m-00000001", collection="kv.items", record_id="k1", payload="x")])
    env.batch(
        token,
        [mutation("m-00000002", collection="kv.items", record_id="k1", op="delete", base_rev=1)],
    )
    result = env.changes(token, "kv.items", since=0)
    assert result["records"][-1]["deleted"] is True
    assert result["records"][-1]["payload"] is None
    assert result["records"][-1]["rev"] == 2


def test_changes_query_validation(env):
    env.create_collection("kv.items", "kv")
    _, token = env.create_client()
    headers = env.auth(token)
    assert env.client.get("/api/v1/collections/kv.items/changes?since=-1", headers=headers).status_code == 400
    assert env.client.get("/api/v1/collections/kv.items/changes?since=abc", headers=headers).status_code == 400
    assert env.client.get("/api/v1/collections/kv.items/changes?limit=0", headers=headers).status_code == 400
    assert env.client.get("/api/v1/collections/kv.items/changes?limit=1001", headers=headers).status_code == 400
    assert env.client.get("/api/v1/collections/kv.items/changes?since=5&until=2", headers=headers).status_code == 400
    assert env.client.get("/api/v1/collections/missing/changes", headers=headers).status_code == 404
    assert env.client.get("/api/v1/collections/missing/changes", headers=headers).json()["error"]["code"] == "not_found"


def test_resync_required_after_tombstone_cleanup(make_env):
    env = make_env()
    env.create_collection("kv.items", "kv")
    _, token = env.create_client()
    env.batch(token, [mutation("m-00000001", collection="kv.items", record_id="k1", payload="x")])
    env.batch(
        token,
        [mutation("m-00000002", collection="kv.items", record_id="k1", op="delete", base_rev=1)],
    )
    head_before = env.changes(token, "kv.items", since=0)["head"]
    assert head_before == 2

    future = utc_now() + timedelta(days=config_days(env, "tombstone_retention_days") + 1)
    report = cleanup_database(env.db, env.config, now=future)
    assert report.tombstones_deleted == 1
    assert report.tombstone_watermark == 2

    # Old cursor (0 < since < watermark) must resync.
    resync = env.changes(token, "kv.items", since=1)
    assert resync["resync_required"] is True
    assert resync["records"] == [] and resync["next_since"] == 0
    assert resync["until"] == 2

    # since=0 is always a full snapshot and never an error.
    snapshot = env.changes(token, "kv.items", since=0)
    assert snapshot["resync_required"] is False
    assert snapshot["records"] == []

    # since == watermark is fine (nothing was removed after that cursor).
    at_watermark = env.changes(token, "kv.items", since=2)
    assert at_watermark["resync_required"] is False

    # A cursor ahead of the server head (e.g. after restore) must resync too.
    ahead = env.changes(token, "kv.items", since=10)
    assert ahead["resync_required"] is True

    # New writes after the checkpoint remain available.
    env.batch(token, [mutation("m-00000003", collection="kv.items", record_id="k2", payload="y")])
    fresh = env.changes(token, "kv.items", since=2)
    assert fresh["resync_required"] is False
    assert [r["id"] for r in fresh["records"]] == ["k2"]


def config_days(env, field: str) -> int:
    return getattr(env.config.retention, field)


def test_batch_limits_and_content_type(env):
    env.create_collection("todo.tasks", "doc")
    _, token = env.create_client()
    headers = env.auth(token)

    too_many = [mutation(f"m-{i:08d}") for i in range(101)]
    response = env.client.post("/api/v1/batch", json={"mutations": too_many}, headers=headers)
    assert response.status_code == 400

    missing = env.client.post("/api/v1/batch", json={}, headers=headers)
    assert missing.status_code == 400

    wrong_ct = env.client.post(
        "/api/v1/batch",
        content='{"mutations": []}',
        headers={"Authorization": f"Bearer {token}", "Content-Type": "text/plain"},
    )
    assert wrong_ct.status_code == 415
    assert wrong_ct.json()["error"]["code"] == "invalid_request"

    malformed = env.client.post(
        "/api/v1/batch",
        content="{not json",
        headers=headers,
    )
    assert malformed.status_code == 400
    assert malformed.json()["error"]["code"] == "invalid_json"

    empty = env.client.post("/api/v1/batch", json={"mutations": []}, headers=headers)
    assert empty.status_code == 200 and empty.json() == {"results": []}


def test_request_body_size_limit_content_length_and_streaming(make_env):
    env = make_env(limits={"max_request_bytes": 4096, "max_payload_bytes": 4000})
    env.create_collection("todo.tasks", "doc")
    _, token = env.create_client()
    headers = env.auth(token)

    big_payload = {"text": "x" * 5000}
    body = {"mutations": [mutation("m-00000001", payload=big_payload)]}
    response = env.client.post("/api/v1/batch", json=body, headers=headers)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"

    # Streaming body without Content-Length is still capped while reading.
    def chunks():
        yield b'{"mutations": ['
        for _ in range(20):
            yield b'{"mutation_id": "m-00000002", "collection": "todo.tasks", '
            yield b'"id": "x", "op": "put", "base_rev": 0, "payload": "' + b"y" * 400 + b'"},'
        yield b'{}]}'

    response = env.client.post(
        "/api/v1/batch",
        content=chunks(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"


def test_cors_disabled_by_default_and_scoped_to_sync_api(make_env):
    env = make_env()
    env.create_collection("todo.tasks", "doc")
    _, token = env.create_client()
    origin = "http://app.example"
    response = env.client.get("/api/v1/meta", headers={**env.auth(token), "Origin": origin})
    assert "access-control-allow-origin" not in response.headers

    env2 = make_env(server={"cors_allowed_origins": (origin,)})
    env2.create_collection("todo.tasks", "doc")
    _, token2 = env2.create_client()
    preflight = env2.client.options(
        "/api/v1/meta",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert preflight.status_code == 204
    assert preflight.headers["access-control-allow-origin"] == origin

    response = env2.client.get("/api/v1/meta", headers={**env2.auth(token2), "Origin": origin})
    assert response.headers["access-control-allow-origin"] == origin

    denied = env2.client.get("/api/v1/meta", headers={**env2.auth(token2), "Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in denied.headers

    # Admin API is never CORS-enabled, even for an allowed origin.
    admin = env2.client.post(
        "/api/admin/login",
        json={"password": "wrong-password"},
        headers={"Origin": origin},
    )
    assert "access-control-allow-origin" not in admin.headers


def test_trusted_host_validation(env):
    bad = env.client.get("/api/v1/health", headers={"Host": "evil.example"})
    assert bad.status_code == 400
    good = env.client.get("/api/v1/health", headers={"Host": "localhost:8654"})
    assert good.status_code == 200


def test_static_root_and_sdk_routes(env):
    root = env.client.get("/", follow_redirects=False)
    assert root.status_code == 302
    assert root.headers["location"] == "/admin/"
    admin = env.client.get("/admin", follow_redirects=False)
    assert admin.status_code == 302 and admin.headers["location"] == "/admin/"

    # Admin SPA is served once the frontend has been built.
    index = env.client.get("/admin/")
    assert index.status_code == 200
    assert "text/html" in index.headers["content-type"]
    assert "default-src 'self'" in index.headers["content-security-policy"]
    assert index.headers["cache-control"] == "no-cache"

    deep_link = env.client.get("/admin/collections/todo.tasks/records")
    assert deep_link.status_code == 200
    assert deep_link.headers["content-type"].startswith("text/html")

    missing_asset = env.client.get("/admin/assets/does-not-exist.js")
    assert missing_asset.status_code == 404

    sdk = env.client.get("/sdk/dataroost-sync.iife.js")
    assert sdk.status_code == 200
    assert "javascript" in sdk.headers["content-type"]
    assert sdk.headers["access-control-allow-origin"] == "*"
    assert sdk.headers["cache-control"] == "no-cache"
    assert env.client.get("/sdk/other.js").status_code == 404


def test_apps_hosting_and_traversal(env):
    apps_dir = env.config.paths.apps_dir
    demo = apps_dir / "demo"
    demo.mkdir(parents=True)
    (demo / "index.html").write_text("<h1>demo app</h1>", encoding="utf-8")
    (demo / "app.js").write_text("console.log('hi')", encoding="utf-8")
    (apps_dir / "secret.txt").write_text("secret", encoding="utf-8")

    # Legacy main-origin URLs redirect to the dedicated apps origin.
    legacy = env.client.get("/apps/demo", follow_redirects=False)
    assert legacy.status_code == 302
    assert legacy.headers["location"] == "http://127.0.0.1:8655/apps/demo/"
    legacy_slash = env.client.get("/apps/demo/?x=1", follow_redirects=False)
    assert legacy_slash.status_code == 302
    assert legacy_slash.headers["location"] == "http://127.0.0.1:8655/apps/demo/?x=1"
    # The main origin never serves hosted app files directly.
    main_apps = env.client.get("/apps/demo/", follow_redirects=False)
    assert main_apps.status_code == 302
    assert main_apps.headers["location"] == "http://127.0.0.1:8655/apps/demo/"
    assert "demo app" not in main_apps.text

    redirect = env.apps_client.get("/apps/demo", follow_redirects=False)
    assert redirect.status_code == 302
    assert redirect.headers["location"] == "/apps/demo/"

    index = env.apps_client.get("/apps/demo/")
    assert index.status_code == 200
    assert "<h1>demo app</h1>" in index.text
    assert index.headers["cache-control"] == "no-cache"

    asset = env.apps_client.get("/apps/demo/app.js")
    assert asset.status_code == 200
    assert "javascript" in asset.headers["content-type"]

    # Apps origin exposes sync API + SDK but never admin or AI routes.
    assert env.apps_client.get("/api/v1/health").status_code == 200
    assert env.apps_client.get("/sdk/dataroost-sync.iife.js").status_code == 200
    assert env.apps_client.get("/api/admin/session").status_code == 404
    assert env.apps_client.get("/saas").status_code == 404
    assert env.apps_client.get("/admin/").status_code == 404
    admin_login = env.apps_client.post("/api/admin/login", json={"password": "x"})
    assert admin_login.status_code == 404

    assert env.apps_client.get("/apps/missing/").status_code == 404
    assert env.apps_client.get("/apps/BadName/").status_code == 404
    traversal = env.apps_client.get("/apps/demo/..%2F..%2Fsecret.txt")
    assert traversal.status_code == 404
    traversal2 = env.apps_client.get("/apps/demo/%2e%2e/%2e%2e/secret.txt")
    assert traversal2.status_code == 404
