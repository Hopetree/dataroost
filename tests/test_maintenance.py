from __future__ import annotations

from datetime import timedelta

from conftest import mutation
from dataroost.domain.admin import create_session
from dataroost.domain.timeutil import iso_before, utc_now
from dataroost.maintenance import (
    auto_backup_if_due,
    backup_due,
    cleanup_database,
    create_backup_and_record,
    run_maintenance_once,
)
from dataroost.storage.backups import create_backup, list_backups


def _setup(make_env, **retention):
    defaults = {
        "versions_per_record": 3,
        "version_retention_days": 30,
        "tombstone_retention_days": 10,
        "mutation_retention_days": 10,
        "change_log_retention_days": 5,
        "backup_keep": 2,
    }
    defaults.update(retention)
    env = make_env(retention=defaults)
    env.create_collection("kv.items", "kv")
    _, token = env.create_client()
    return env, token


def test_version_cleanup_count_and_age(make_env):
    env, token = _setup(make_env)
    for i in range(1, 6):
        env.batch(
            token,
            [
                mutation(
                    f"m-0000000{i}",
                    collection="kv.items",
                    record_id="k1",
                    base_rev=i - 1,
                    payload={"v": i},
                )
            ],
        )
    report = cleanup_database(env.db, env.config)
    assert report.versions_deleted == 2
    assert [v["rev"] for v in env.versions("kv.items", "k1")] == [3, 4, 5]
    assert env.record("kv.items", "k1")["rev"] == 5

    # Age cleanup removes stale non-current versions but always keeps the current one.
    future = utc_now() + timedelta(days=31)
    report2 = cleanup_database(env.db, env.config, now=future)
    assert report2.versions_deleted == 2
    assert [v["rev"] for v in env.versions("kv.items", "k1")] == [5]
    assert env.record("kv.items", "k1")["rev"] == 5

    # Even far in the future the live record and its current version survive.
    far_future = utc_now() + timedelta(days=500)
    cleanup_database(env.db, env.config, now=far_future)
    assert env.record("kv.items", "k1")["rev"] == 5
    assert [v["rev"] for v in env.versions("kv.items", "k1")] == [5]


def test_tombstone_cleanup_watermark_monotonic_and_versions_removed(make_env):
    env, token = _setup(make_env)
    env.batch(
        token,
        [
            mutation("m-00000001", collection="kv.items", record_id="a", payload=1),
            mutation("m-00000002", collection="kv.items", record_id="b", payload=2),
            mutation("m-00000003", collection="kv.items", record_id="c", payload=3),
        ],
    )
    env.batch(
        token,
        [
            mutation("m-00000004", collection="kv.items", record_id="a", op="delete", base_rev=1),
            mutation("m-00000005", collection="kv.items", record_id="b", op="delete", base_rev=1),
        ],
    )
    assert env.record("kv.items", "a")["deleted"] is True
    assert env.record("kv.items", "c")["deleted"] is False

    # Before retention expires nothing is deleted.
    early = cleanup_database(env.db, env.config)
    assert early.tombstones_deleted == 0
    assert early.tombstone_watermark == 0

    future = utc_now() + timedelta(days=11)
    report = cleanup_database(env.db, env.config, now=future)
    assert report.tombstones_deleted == 2
    assert report.tombstone_watermark == 5
    assert env.record("kv.items", "a") is None
    assert env.record("kv.items", "b") is None
    assert env.versions("kv.items", "a") == []
    assert env.record("kv.items", "c")["rev"] == 1
    assert env.versions("kv.items", "c") == [
        {"rev": 1, "payload": 3, "deleted": False, "op": "put"}
    ]

    # Cursor older than watermark requires resync; full snapshot does not.
    assert env.changes(token, "kv.items", since=2)["resync_required"] is True
    snapshot = env.changes(token, "kv.items", since=0)
    assert snapshot["resync_required"] is False
    assert [r["id"] for r in snapshot["records"]] == ["c"]

    # Deleting c later and cleaning again advances the watermark, never lowers it.
    env.batch(
        token,
        [mutation("m-00000006", collection="kv.items", record_id="c", op="delete", base_rev=1)],
    )
    report2 = cleanup_database(env.db, env.config, now=future + timedelta(days=11))
    assert report2.tombstone_watermark == 6
    report3 = cleanup_database(env.db, env.config, now=future + timedelta(days=100))
    assert report3.tombstone_watermark == 6


def test_change_log_mutation_and_session_cleanup(make_env):
    env, token = _setup(make_env)
    env.batch(
        token,
        [mutation("m-00000001", collection="kv.items", record_id="k1", payload="x")],
    )
    session = create_session(env.db, 24)
    # Make the mutation and change_log old enough for their retention cutoffs,
    # and expire the session, without relying on wall-clock sleeps.
    old_mutation = iso_before(6)
    old_session = iso_before(1)
    with env.db.write() as conn:
        conn.execute("UPDATE change_log SET created_at = ?", (old_mutation,))
        conn.execute("UPDATE mutations SET created_at = ?", (old_mutation,))
        conn.execute(
            "UPDATE admin_sessions SET expires_at = ? WHERE session_hash IS NOT NULL",
            (old_session,),
        )

    report = cleanup_database(env.db, env.config)
    assert report.change_log_deleted == 1
    assert report.mutations_deleted == 0  # mutation_retention_days = 10 > 6
    assert report.sessions_deleted >= 1
    with env.db.read() as conn:
        assert conn.execute("SELECT COUNT(*) FROM change_log").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM mutations").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM admin_sessions").fetchone()[0] == 0
        assert int(conn.execute("SELECT value FROM meta WHERE key='last_seq'").fetchone()[0]) == 1

    # Incremental pull still works after change_log cleanup (seq from records).
    changes = env.changes(token, "kv.items", since=0)
    assert changes["head"] == 1 and len(changes["records"]) == 1

    # Mutations older than 10 days are removed; then the same id can apply again.
    report2 = cleanup_database(env.db, env.config, now=utc_now() + timedelta(days=11))
    assert report2.mutations_deleted == 1
    assert session["session_token"]  # silence unused warning
    replay = env.batch(
        token,
        [mutation("m-00000001", collection="kv.items", record_id="k1", payload="again")],
    )[0]
    assert replay["status"] == "superseded"
    assert replay["replayed"] is False


def test_auto_backup_due_record_and_prune(make_env, tmp_path):
    env, token = _setup(make_env)
    env.batch(
        token,
        [mutation("m-00000001", collection="kv.items", record_id="k1", payload={"a": 1})],
    )
    assert backup_due(env.config) is True
    first = auto_backup_if_due(env.config)
    assert first is not None and first.exists()
    assert first.name.startswith("dataroost-")
    assert backup_due(env.config) is False
    assert auto_backup_if_due(env.config) is None

    # 24h later a new backup is due.
    later = utc_now() + timedelta(hours=25)
    second = auto_backup_if_due(env.config, now=later)
    assert second is not None and second != first
    assert backup_due(env.config, now=later) is False

    # A third backup with keep=2 prunes the oldest regular backup.
    even_later = later + timedelta(hours=25)
    third = auto_backup_if_due(env.config, now=even_later)
    assert third is not None
    regular = [b for b in list_backups(env.config.paths.backups_dir) if b.kind == "dataroost"]
    assert len(regular) == 2
    assert first.name not in [b.filename for b in regular]
    assert {second.name, third.name} == {b.filename for b in regular}

    # Safety backups (pre-migrate / pre-restore) are never pruned automatically.
    safety = create_backup(
        env.config.paths.database_path, env.config.paths.backups_dir, prefix="pre-restore"
    )
    fourth = auto_backup_if_due(env.config, now=even_later + timedelta(hours=25))
    assert fourth is not None
    names = [b.filename for b in list_backups(env.config.paths.backups_dir)]
    assert safety.name in names
    assert len([n for n in names if n.startswith("dataroost-")]) == 2


def test_run_maintenance_once_returns_report(make_env):
    env, token = _setup(make_env)
    env.batch(
        token,
        [mutation("m-00000001", collection="kv.items", record_id="k1", payload=1)],
    )
    result = run_maintenance_once(env.config)
    assert result["cleanup"]["versions_deleted"] == 0
    assert result["backup"] is not None
    assert create_backup_and_record(env.config).exists()


def test_maintenance_with_missing_database_does_not_raise(make_env):
    env, _ = _setup(make_env)
    env.config.paths.database_path.unlink()
    result = run_maintenance_once(env.config)
    assert result["cleanup"] is None
    assert result["backup"] is None
