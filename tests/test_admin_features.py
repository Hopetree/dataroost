from __future__ import annotations

import json
import secrets

from starlette.testclient import TestClient

from conftest import BASE_URL, mutation


def _write_record(env, collection: str, record_id: str, payload, *, base_rev: int = 0):
    return env.client.put(
        f"/api/admin/collections/{collection}/records/{record_id}",
        json={
            "base_rev": base_rev,
            "payload": payload,
            "mutation_id": f"put-{secrets.token_hex(12)}",
        },
        headers=env.admin_client(),
    )


def _export_document(collection: str = "todo.tasks", records=None):
    if records is None:
        records = [{"id": "r1", "payload": {"title": "一"}}]
    return {
        "format": "dataroost.collection.v1",
        "exported_at": "2026-12-31T00:00:00.000Z",
        "collection": {
            "name": collection,
            "mode": "doc",
            "schema_version": 2,
        },
        "record_count": len(records),
        "records": records,
    }


def _export_ndjson(collection: str = "todo.tasks", records=None):
    if records is None:
        records = [
            {"id": "r1", "payload": {"title": "一"}},
            {"id": "r2", "payload": {"title": "二"}},
        ]
    lines = [
        json.dumps(
            {
                "type": "collection",
                "format": "dataroost.collection.v1",
                "exported_at": "2026-12-31T12:00:00.000Z",
                "name": collection,
                "mode": "doc",
                "schema_version": 2,
                "record_count": len(records),
            },
            ensure_ascii=False,
        )
    ]
    lines.extend(
        json.dumps({"type": "record", **record}, ensure_ascii=False)
        for record in records
    )
    return ("\n".join(lines) + "\n").encode("utf-8")


def test_collection_export_import_json_ndjson_merge_and_validation(env):
    env.create_collection("todo.tasks", "doc", schema_version=2)
    headers = env.admin_client()
    assert _write_record(env, "todo.tasks", "r2", {"title": "二", "中文": True}).status_code == 200
    assert _write_record(env, "todo.tasks", "r1", ["a", 1, None]).status_code == 200
    assert _write_record(env, "todo.tasks", "r3", "gone").status_code == 200
    deleted = env.client.post(
        "/api/admin/collections/todo.tasks/records/r3/delete",
        json={"base_rev": 1, "mutation_id": "delete-0000-0001"},
        headers=headers,
    )
    assert deleted.status_code == 200

    # Auth and format validation.
    with TestClient(env.app, base_url=BASE_URL) as anon:
        assert anon.get("/api/admin/collections/todo.tasks/export").status_code == 401
    assert (
        env.client.get(
            "/api/admin/collections/todo.tasks/export?format=xml", headers=headers
        ).status_code
        == 400
    )
    assert (
        env.client.get("/api/admin/collections/missing/export", headers=headers).status_code
        == 404
    )

    exported = env.client.get(
        "/api/admin/collections/todo.tasks/export?format=json", headers=headers
    )
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("application/json")
    assert "attachment" in exported.headers["content-disposition"]
    document = exported.json()
    assert document["format"] == "dataroost.collection.v1"
    assert document["collection"] == {"name": "todo.tasks", "mode": "doc", "schema_version": 2}
    assert document["record_count"] == 2
    assert [item["id"] for item in document["records"]] == ["r1", "r2"]
    assert document["records"][0]["payload"] == ["a", 1, None]

    ndjson_export = env.client.get(
        "/api/admin/collections/todo.tasks/export?format=ndjson", headers=headers
    )
    assert ndjson_export.status_code == 200
    assert ndjson_export.headers["content-type"].startswith("application/x-ndjson")
    lines = [json.loads(line) for line in ndjson_export.text.splitlines() if line.strip()]
    assert lines[0]["type"] == "collection"
    assert lines[0]["name"] == "todo.tasks" and lines[0]["mode"] == "doc"
    assert lines[0]["record_count"] == 2
    assert [line["id"] for line in lines[1:]] == ["r1", "r2"]
    assert all(line["type"] == "record" for line in lines[1:])

    # Import requires CSRF and an existing collection unless create=true.
    body = json.dumps(document, ensure_ascii=False).encode("utf-8")
    assert (
        env.client.post(
            "/api/admin/collections/todo.copy/import?format=json&create=true", content=body
        ).status_code
        == 403
    )
    no_create = env.client.post(
        "/api/admin/collections/todo.copy/import?format=json&create=false",
        content=body,
        headers=headers,
    )
    assert no_create.status_code == 404
    bad_bool = env.client.post(
        "/api/admin/collections/todo.copy/import?format=json&create=maybe",
        content=body,
        headers=headers,
    )
    assert bad_bool.status_code == 400

    imported = env.client.post(
        "/api/admin/collections/todo.copy/import?format=json&create=true",
        content=body,
        headers=headers,
    )
    assert imported.status_code == 200, imported.text
    result = imported.json()
    assert result["created_collection"] is True
    assert result["total"] == 2 and result["created"] == 2
    assert result["updated"] == 0 and result["unchanged"] == 0
    assert result["collection"]["name"] == "todo.copy"
    assert result["collection"]["mode"] == "doc"
    assert result["collection"]["schema_version"] == 2
    records = env.client.get(
        "/api/admin/collections/todo.copy/records?deleted=include", headers=headers
    ).json()["items"]
    assert {item["id"] for item in records} == {"r1", "r2"}

    # Re-importing identical data is idempotent (no new revisions).
    rev_before = env.record("todo.copy", "r1")["rev"]
    again = env.client.post(
        "/api/admin/collections/todo.copy/import?format=json&create=true",
        content=body,
        headers=headers,
    )
    assert again.status_code == 200, again.text
    assert again.json()["unchanged"] == 2
    assert again.json()["created"] == 0 and again.json()["updated"] == 0
    assert env.record("todo.copy", "r1")["rev"] == rev_before
    assert env.record("todo.copy", "r1")["updated_by"] == "import"

    # Merge updates changed records, creates new ones, and revives tombstones.
    assert _write_record(env, "todo.copy", "tomb", {"old": True}).status_code == 200
    env.client.post(
        "/api/admin/collections/todo.copy/records/tomb/delete",
        json={"base_rev": 1, "mutation_id": "delete-copy-0001"},
        headers=headers,
    )
    merge_records = [
        {"id": "r1", "payload": ["changed"]},
        {"id": "r3", "payload": {"new": 3}},
        {"id": "tomb", "payload": {"revived": True}},
        {"id": "r2", "payload": {"title": "二", "中文": True}},
    ]
    merge_body = json.dumps(
        _export_document("todo.tasks", merge_records), ensure_ascii=False
    ).encode("utf-8")
    merged = env.client.post(
        "/api/admin/collections/todo.copy/import?format=json",
        content=merge_body,
        headers=headers,
    )
    assert merged.status_code == 200, merged.text
    counts = merged.json()
    assert counts["updated"] == 2 and counts["created"] == 1 and counts["unchanged"] == 1
    assert env.record("todo.copy", "r1")["payload"] == ["changed"]
    assert env.record("todo.copy", "r1")["rev"] == rev_before + 1
    assert env.record("todo.copy", "tomb")["deleted"] is False
    assert env.record("todo.copy", "tomb")["payload"] == {"revived": True}

    # NDJSON import creates a new collection too.
    ndjson_body = _export_ndjson("nd.source")
    ndjson_import = env.client.post(
        "/api/admin/collections/nd.target/import?format=ndjson&create=true",
        content=ndjson_body,
        headers=headers,
    )
    assert ndjson_import.status_code == 200, ndjson_import.text
    assert ndjson_import.json()["created_collection"] is True
    assert ndjson_import.json()["created"] == 2
    assert env.record("nd.target", "r1")["payload"] == {"title": "一"}

    # Mode mismatch is rejected without modifying target.
    env.create_collection("kv.target", "kv")
    mismatch = env.client.post(
        "/api/admin/collections/kv.target/import?format=json",
        content=body,
        headers=headers,
    )
    assert mismatch.status_code == 409
    assert mismatch.json()["error"]["code"] == "collection_mode_mismatch"
    assert env.record("kv.target", "r1") is None

    # Validation happens before writing anything.
    assert _write_record(env, "todo.copy", "stable", {"keep": True}).status_code == 200
    invalid_doc = _export_document(
        "todo.tasks",
        [
            {"id": "should-not-exist", "payload": {"ok": True}},
            {"id": "bad", "deleted": True, "payload": None},
        ],
    )
    bad = env.client.post(
        "/api/admin/collections/todo.copy/import?format=json",
        content=json.dumps(invalid_doc).encode("utf-8"),
        headers=headers,
    )
    assert bad.status_code == 400
    assert env.record("todo.copy", "should-not-exist") is None

    duplicate_doc = _export_document(
        "todo.tasks",
        [
            {"id": "dup", "payload": 1},
            {"id": "dup", "payload": 2},
        ],
    )
    duplicate = env.client.post(
        "/api/admin/collections/todo.copy/import?format=json",
        content=json.dumps(duplicate_doc).encode("utf-8"),
        headers=headers,
    )
    assert duplicate.status_code == 400
    assert "重复记录 ID" in duplicate.json()["error"]["message"]

    missing_payload_doc = _export_document(
        "todo.tasks", [{"id": "no-payload"}]
    )
    missing_payload = env.client.post(
        "/api/admin/collections/todo.copy/import?format=json",
        content=json.dumps(missing_payload_doc).encode("utf-8"),
        headers=headers,
    )
    assert missing_payload.status_code == 400

    # Invalid JSON / NDJSON structure.
    for fmt, content in [
        ("json", b"{bad"),
        ("json", b"{}"),
        ("ndjson", b"not-json\n"),
        ("ndjson", b'{"type":"record","id":"x","payload":1}\n'),
        ("ndjson", b""),
    ]:
        response = env.client.post(
            f"/api/admin/collections/todo.copy/import?format={fmt}",
            content=content,
            headers=headers,
        )
        assert response.status_code == 400, (fmt, content, response.text)


def test_collection_import_body_limit(make_env):
    env = make_env(limits={"max_import_bytes": 256, "max_request_bytes": 256, "max_payload_bytes": 200})
    env.create_collection("todo.tasks", "doc")
    headers = env.admin_client()
    big = json.dumps(_export_document("todo.tasks", [{"id": "r1", "payload": "x" * 400}])).encode()
    response = env.client.post(
        "/api/admin/collections/todo.tasks/import?format=json",
        content=big,
        headers=headers,
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "payload_too_large"
    assert response.json()["error"]["details"]["max_import_bytes"] == 256


def test_hosted_app_rename_and_delete(env):
    headers = env.admin_client()
    html = "<!doctype html><html><head><title>Old App</title></head><body>hi</body></html>"
    created = env.client.post(
        "/api/admin/apps?name=old.app&filename=old.html",
        content=html.encode("utf-8"),
        headers=headers,
    )
    assert created.status_code == 201, created.text
    second = env.client.post(
        "/api/admin/apps?name=second.app&filename=second.html",
        content=html.encode("utf-8"),
        headers=headers,
    )
    assert second.status_code == 201, second.text

    # CSRF is required for both operations.
    assert (
        env.client.post(
            "/api/admin/apps/old.app/rename", json={"new_name": "new.app"}
        ).status_code
        == 403
    )
    assert env.client.delete("/api/admin/apps/old.app").status_code == 403

    renamed = env.client.post(
        "/api/admin/apps/old.app/rename",
        json={"new_name": "new.app"},
        headers=headers,
    )
    assert renamed.status_code == 200, renamed.text
    app = renamed.json()["app"]
    assert app["name"] == "new.app"
    assert app["url"] == "/apps/new.app/"
    assert app["title"] == "Old App"
    assert not (env.config.paths.apps_dir / "old.app").exists()
    assert (env.config.paths.apps_dir / "new.app" / "index.html").is_file()
    assert env.apps_client.get("/apps/new.app/").status_code == 200
    assert env.apps_client.get("/apps/old.app/").status_code == 404
    listed = env.client.get("/api/admin/apps", headers=headers).json()["apps"]
    assert {item["name"] for item in listed} == {"new.app", "second.app"}

    # Same-name rename is a no-op; conflict and validation failures are clear.
    same = env.client.post(
        "/api/admin/apps/new.app/rename",
        json={"new_name": "new.app"},
        headers=headers,
    )
    assert same.status_code == 200 and same.json()["app"]["name"] == "new.app"
    conflict = env.client.post(
        "/api/admin/apps/new.app/rename",
        json={"new_name": "second.app"},
        headers=headers,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "app_exists"
    bad_name = env.client.post(
        "/api/admin/apps/new.app/rename",
        json={"new_name": "Bad Name"},
        headers=headers,
    )
    assert bad_name.status_code == 400
    missing = env.client.post(
        "/api/admin/apps/nope/rename",
        json={"new_name": "another.app"},
        headers=headers,
    )
    assert missing.status_code == 404
    unknown = env.client.post(
        "/api/admin/apps/new.app/rename",
        json={"new_name": "ok.app", "extra": 1},
        headers=headers,
    )
    assert unknown.status_code == 400
    missing_field = env.client.post(
        "/api/admin/apps/new.app/rename", json={}, headers=headers
    )
    assert missing_field.status_code == 400

    deleted = env.client.delete("/api/admin/apps/new.app", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True, "name": "new.app"}
    assert not (env.config.paths.apps_dir / "new.app").exists()
    assert env.apps_client.get("/apps/new.app/").status_code == 404
    assert env.client.delete("/api/admin/apps/new.app", headers=headers).status_code == 404
    assert env.client.delete("/api/admin/apps/BadName", headers=headers).status_code == 404


def test_audit_timeline_api_filters_and_pagination(env):
    env.create_collection("todo.tasks", "doc")
    env.create_collection("kv.items", "kv")
    headers = env.admin_client()
    _, token = env.create_client()
    assert _write_record(env, "todo.tasks", "r1", {"v": 1}).status_code == 200
    assert _write_record(env, "todo.tasks", "r2", {"v": 2}).status_code == 200
    env.client.post(
        "/api/admin/collections/todo.tasks/records/r1/delete",
        json={"base_rev": 1, "mutation_id": "delete-0000-0001"},
        headers=headers,
    )
    restored = env.client.post(
        "/api/admin/collections/todo.tasks/records/r1/restore",
        json={"version_rev": 1, "base_rev": 2, "mutation_id": "restore-0000-0001"},
        headers=headers,
    )
    assert restored.status_code == 200
    batch = env.batch(
        token,
        [
            mutation(
                "audit-client-0001",
                collection="kv.items",
                record_id="k1",
                payload="one",
            )
        ],
    )
    assert batch[0]["status"] == "applied"

    with TestClient(env.app, base_url=BASE_URL) as anon:
        assert anon.get("/api/admin/audit").status_code == 401
    page1 = env.client.get("/api/admin/audit?limit=2", headers=headers)
    assert page1.status_code == 200
    data = page1.json()
    assert len(data["items"]) == 2 and data["has_more"] is True
    assert data["next_before_seq"] == data["items"][-1]["seq"]
    assert data["items"][0]["seq"] > data["items"][1]["seq"]
    for item in data["items"]:
        assert set(item) == {
            "seq",
            "collection",
            "record_id",
            "rev",
            "op",
            "actor",
            "created_at",
        }
    page2 = env.client.get(
        f"/api/admin/audit?limit=10&before_seq={data['next_before_seq']}", headers=headers
    )
    assert page2.status_code == 200
    assert page2.json()["has_more"] is False
    assert page2.json()["next_before_seq"] is None
    assert all(
        item["seq"] < data["next_before_seq"] for item in page2.json()["items"]
    )

    all_items = env.client.get("/api/admin/audit?limit=50", headers=headers).json()["items"]
    assert any(item["actor"] == "admin" and item["op"] == "restore" for item in all_items)
    assert any(item["actor"].startswith("cl_") and item["collection"] == "kv.items" for item in all_items)

    by_collection = env.client.get(
        "/api/admin/audit?collection=kv.items", headers=headers
    ).json()
    assert len(by_collection["items"]) == 1
    assert by_collection["items"][0]["record_id"] == "k1"

    by_op = env.client.get("/api/admin/audit?op=delete", headers=headers).json()
    assert len(by_op["items"]) == 1
    assert by_op["items"][0]["collection"] == "todo.tasks"
    assert by_op["items"][0]["record_id"] == "r1"

    by_actor = env.client.get("/api/admin/audit?actor=admin&op=restore", headers=headers).json()
    assert len(by_actor["items"]) == 1

    assert env.client.get("/api/admin/audit?op=bogus", headers=headers).status_code == 400
    assert env.client.get("/api/admin/audit?collection=Bad", headers=headers).status_code == 400
    assert env.client.get("/api/admin/audit?limit=0", headers=headers).status_code == 400
    assert env.client.get("/api/admin/audit?limit=9999", headers=headers).status_code == 400
    assert env.client.get("/api/admin/audit?before_seq=-1", headers=headers).status_code == 400
