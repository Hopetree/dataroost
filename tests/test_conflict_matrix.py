"""Conflict matrix truth table (protocol section 6.6), exercised via the batch API."""

from __future__ import annotations

import pytest

from conftest import mutation


def _setup(make_env, mode: str):
    env = make_env()
    env.create_collection("todo.tasks", mode=mode)
    _, token = env.create_client()
    return env, token


def _apply(env, token, mid, *, record_id="task-1", op="put", base_rev=0, payload=...):
    results = env.batch(
        token,
        [mutation(mid, record_id=record_id, op=op, base_rev=base_rev, payload=payload)],
    )
    assert len(results) == 1
    return results[0]


@pytest.mark.parametrize("mode", ["kv", "doc"])
def test_put_on_missing_record(make_env, mode):
    env, token = _setup(make_env, mode)
    res = _apply(env, token, "m-00000001", payload={"a": 1})
    assert res["status"] == "applied"
    assert res["rev"] == 1 and res["seq"] == 1
    assert res["record"]["payload"] == {"a": 1}

    # A non-zero base_rev for a record the server does not know is a conflict.
    conflict = _apply(env, token, "m-00000002", record_id="missing-1", base_rev=3, payload={"a": 2})
    assert conflict["status"] == "conflict"
    assert conflict["record"] is None
    # No state change from the conflict.
    assert env.record("todo.tasks", "task-1")["rev"] == 1
    assert env.record("todo.tasks", "missing-1") is None


@pytest.mark.parametrize("mode", ["kv", "doc"])
def test_put_live_matching_and_ahead(make_env, mode):
    env, token = _setup(make_env, mode)
    _apply(env, token, "m-00000001")
    res = _apply(env, token, "m-00000002", base_rev=1, payload={"v": 2})
    assert res["status"] == "applied"
    assert res["rev"] == 2

    ahead = _apply(env, token, "m-00000003", base_rev=5, payload={"v": 3})
    assert ahead["status"] == "conflict"
    assert ahead["record"]["rev"] == 2
    assert ahead["record"]["payload"] == {"v": 2}
    assert env.record("todo.tasks", "task-1")["rev"] == 2


def test_put_live_stale_kv_is_superseded_and_history_kept(make_env):
    env, token = _setup(make_env, "kv")
    _apply(env, token, "m-00000001", payload="v1")
    _apply(env, token, "m-00000002", base_rev=1, payload="v2")
    stale = _apply(env, token, "m-00000003", base_rev=1, payload="v3")
    assert stale["status"] == "superseded"
    assert stale["rev"] == 3
    assert stale["record"]["payload"] == "v3"
    versions = env.versions("todo.tasks", "task-1")
    assert [(v["rev"], v["payload"], v["op"]) for v in versions] == [
        (1, "v1", "put"),
        (2, "v2", "put"),
        (3, "v3", "put"),
    ]


def test_put_live_stale_doc_conflicts_without_write(make_env):
    env, token = _setup(make_env, "doc")
    _apply(env, token, "m-00000001", payload="v1")
    _apply(env, token, "m-00000002", base_rev=1, payload="v2")
    stale = _apply(env, token, "m-00000003", base_rev=1, payload="v3")
    assert stale["status"] == "conflict"
    assert stale["record"]["payload"] == "v2"
    assert stale["record"]["rev"] == 2
    assert env.record("todo.tasks", "task-1")["payload"] == "v2"
    assert len(env.versions("todo.tasks", "task-1")) == 2


@pytest.mark.parametrize("mode", ["kv", "doc"])
def test_put_on_tombstone_restore_or_deleted_conflict(make_env, mode):
    env, token = _setup(make_env, mode)
    _apply(env, token, "m-00000001", payload="v1")
    deleted = _apply(env, token, "m-00000002", op="delete", base_rev=1)
    assert deleted["status"] == "applied"
    assert deleted["rev"] == 2 and deleted["record"]["deleted"] is True
    assert deleted["record"]["payload"] is None

    # Stale base_rev cannot resurrect.
    stale = _apply(env, token, "m-00000003", base_rev=1, payload="stale")
    assert stale["status"] == "deleted_conflict"
    assert stale["record"]["deleted"] is True
    assert stale["record"]["rev"] == 2

    # Explicit restore uses base_rev == tombstone rev.
    restored = _apply(env, token, "m-00000004", base_rev=2, payload="restored")
    assert restored["status"] == "applied"
    assert restored["rev"] == 3
    assert restored["record"]["deleted"] is False
    assert restored["record"]["payload"] == "restored"


@pytest.mark.parametrize("mode", ["kv", "doc"])
def test_delete_on_missing_and_tombstone(make_env, mode):
    env, token = _setup(make_env, mode)
    noop = _apply(env, token, "m-00000001", op="delete", base_rev=0)
    assert noop["status"] == "noop"
    assert noop["record"] is None
    assert noop["seq"] is None

    conflict = _apply(env, token, "m-00000002", op="delete", base_rev=2)
    assert conflict["status"] == "conflict"
    assert conflict["record"] is None

    _apply(env, token, "m-00000003", payload="v1")
    _apply(env, token, "m-00000004", op="delete", base_rev=1)
    repeat = _apply(env, token, "m-00000005", op="delete", base_rev=2)
    assert repeat["status"] == "noop"
    assert repeat["record"]["deleted"] is True
    assert repeat["rev"] == 2

    stale_delete = _apply(env, token, "m-00000006", op="delete", base_rev=1)
    assert stale_delete["status"] == "deleted_conflict"
    assert stale_delete["record"]["deleted"] is True


@pytest.mark.parametrize("mode", ["kv", "doc"])
def test_delete_live_rules(make_env, mode):
    env, token = _setup(make_env, mode)
    _apply(env, token, "m-00000001", payload="v1")
    _apply(env, token, "m-00000002", base_rev=1, payload="v2")

    ahead = _apply(env, token, "m-00000003", op="delete", base_rev=5)
    assert ahead["status"] == "conflict"
    assert ahead["record"]["rev"] == 2

    if mode == "kv":
        stale = _apply(env, token, "m-00000004", op="delete", base_rev=1)
        assert stale["status"] == "superseded"
        assert stale["record"]["deleted"] is True
        assert stale["rev"] == 3
        assert [v["op"] for v in env.versions("todo.tasks", "task-1")] == [
            "put",
            "put",
            "delete",
        ]
    else:
        stale = _apply(env, token, "m-00000004", op="delete", base_rev=1)
        assert stale["status"] == "conflict"
        assert stale["record"]["deleted"] is False
        assert stale["record"]["rev"] == 2

        ok = _apply(env, token, "m-00000005", op="delete", base_rev=2)
        assert ok["status"] == "applied"
        assert ok["rev"] == 3
        assert ok["record"]["deleted"] is True


def test_noop_and_conflict_do_not_advance_seq(make_env):
    env, token = _setup(make_env, "doc")
    _apply(env, token, "m-00000001", payload="v1")
    head_before = env.changes(token, "todo.tasks")["head"]
    _apply(env, token, "m-00000002", base_rev=0, payload="stale")  # conflict
    _apply(env, token, "m-00000003", op="delete", base_rev=0, record_id="missing")  # noop
    _apply(env, token, "m-00000004", base_rev=99, payload="ahead")  # conflict
    after = env.changes(token, "todo.tasks")
    assert after["head"] == head_before == 1
    assert after["records"][0]["rev"] == 1


def test_idempotent_replay_returns_stored_result(make_env):
    env, token = _setup(make_env, "doc")
    first = _apply(env, token, "m-00000001", payload={"n": 1})
    head = env.changes(token, "todo.tasks")["head"]
    replay = _apply(env, token, "m-00000001", payload={"n": 999})
    assert replay["status"] == "applied"
    assert replay["replayed"] is True
    assert replay["rev"] == first["rev"]
    assert replay["record"] == first["record"]
    assert env.changes(token, "todo.tasks")["head"] == head


def test_conflict_replay_is_idempotent(make_env):
    env, token = _setup(make_env, "doc")
    _apply(env, token, "m-00000001", payload={"n": 1})
    conflict = _apply(env, token, "m-00000002", base_rev=0, payload="stale")
    assert conflict["status"] == "conflict"
    head = env.changes(token, "todo.tasks")["head"]
    again = _apply(env, token, "m-00000002", base_rev=5, payload="different")
    assert again["status"] == "conflict"
    assert again["replayed"] is True
    assert again["record"] == conflict["record"]
    assert env.changes(token, "todo.tasks")["head"] == head


def test_validation_errors_per_item_and_stored(make_env):
    env, token = _setup(make_env, "doc")
    good = mutation("m-00000001", payload={"ok": True})
    bad_op = mutation("m-00000002", op="restore", base_rev=0)
    bad_payload = mutation("m-00000003", op="delete", base_rev=0, payload={"x": 1})
    missing_payload = {
        "mutation_id": "m-00000004",
        "collection": "todo.tasks",
        "id": "x",
        "op": "put",
        "base_rev": 0,
    }
    bad_rev = mutation("m-00000005", base_rev=-1)
    bad_id = mutation("m-00000006", record_id="a/b")
    results = env.batch(token, [good, bad_op, bad_payload, missing_payload, bad_rev, bad_id])
    assert results[0]["status"] == "applied"
    for item in results[1:]:
        assert item["status"] == "error"
        assert item["error"]["retryable"] is False
    assert {item["error"]["code"] for item in results[1:]} == {"invalid_request"}

    # Validation error results are idempotently replayed.
    replay = env.batch(token, [bad_op])[0]
    assert replay["status"] == "error"
    assert replay["replayed"] is True
    assert replay["error"] == results[1]["error"]


def test_bad_mutation_shapes_do_not_break_batch(make_env):
    env, token = _setup(make_env, "doc")
    results = env.batch(
        token,
        [
            "not-an-object",
            {"mutation_id": "short"},
            {"mutation_id": "bad id with spaces", "collection": "todo.tasks", "id": "x", "op": "put", "base_rev": 0, "payload": 1},
            mutation("m-00000001", payload={"ok": 1}),
        ],
    )
    assert results[0]["status"] == "error"
    assert results[1]["status"] == "error"
    assert results[2]["status"] == "error"
    assert results[3]["status"] == "applied"


def test_payload_limits_and_strict_json(make_env):
    env, token = _setup(make_env, "doc")
    big = {"data": "x" * 300000}
    too_big = env.batch(token, [mutation("m-00000001", payload=big)])[0]
    assert too_big["status"] == "error"
    assert too_big["error"]["code"] == "payload_too_large"

    # Raw duplicate keys / NaN are rejected at the HTTP layer (whole request 400).
    response = env.client.post(
        "/api/v1/batch",
        content='{"mutations": [{"mutation_id": "m-00000002", "collection": "todo.tasks", "id": "x", "op": "put", "base_rev": 0, "payload": {"a": 1, "a": 2}}]}',
        headers=env.auth(token),
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_json"

    response = env.client.post(
        "/api/v1/batch",
        content='{"mutations": [{"mutation_id": "m-00000003", "collection": "todo.tasks", "id": "x", "op": "put", "base_rev": 0, "payload": NaN}]}',
        headers=env.auth(token),
    )
    assert response.status_code == 400


def test_json_null_payload_is_not_a_tombstone(make_env):
    env, token = _setup(make_env, "doc")
    res = _apply(env, token, "m-00000001", payload=None)
    assert res["status"] == "applied"
    assert res["record"]["deleted"] is False
    assert res["record"]["payload"] is None
    stored = env.record("todo.tasks", "task-1")
    assert stored["deleted"] is False and stored["payload"] is None

    deleted = _apply(env, token, "m-00000002", op="delete", base_rev=1)
    assert deleted["record"]["deleted"] is True and deleted["record"]["payload"] is None
    versions = env.versions("todo.tasks", "task-1")
    assert versions[0]["deleted"] is False and versions[0]["payload"] is None
    assert versions[1]["deleted"] is True and versions[1]["payload"] is None
