from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import dataroost.storage.db as db_module
from dataroost.domain.timeutil import utc_now
from dataroost.storage.backups import (
    BackupError,
    backup_file_info,
    backup_sort_key,
    create_backup,
    is_valid_backup_name,
    list_backups,
    prune_backups,
    restore_database,
    validate_backup_file,
)
from dataroost.storage.db import (
    Database,
    MigrationError,
    SchemaError,
    ensure_data_dirs,
    init_database,
    inspect_database,
    latest_schema_version,
)


def _fresh(tmp_path: Path):
    data_dir = tmp_path / "data"
    backups_dir = data_dir / "backups"
    ensure_data_dirs(data_dir, backups_dir, data_dir / "apps", data_dir / "logs")
    return data_dir, backups_dir, data_dir / "dataroost.db"


def test_init_database_creates_schema_wal_meta_and_permissions(tmp_path):
    data_dir, backups_dir, db_path = _fresh(tmp_path)
    result = init_database(db_path, backups_dir)
    assert result == {
        "previous_version": 0,
        "schema_version": latest_schema_version(),
        "applied": latest_schema_version(),
    }
    assert (data_dir.stat().st_mode & 0o777) == 0o700
    assert (db_path.stat().st_mode & 0o777) == 0o600

    info = inspect_database(db_path)
    assert info["exists"] and info["openable"] and info["integrity"] == "ok"
    assert info["schema_version"] == info["latest_schema_version"] == latest_schema_version()
    assert info["journal_mode"] == "wal"
    assert info["admin_initialized"] is False

    conn = sqlite3.connect(db_path)
    try:
        meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        client_columns = {row[1] for row in conn.execute("PRAGMA table_info(clients)")}
    finally:
        conn.close()
    assert meta["last_seq"] == "0"
    assert meta["tombstone_watermark"] == "0"
    assert len(meta["instance_id"]) == 32
    assert meta["initialized_at"].endswith("Z")
    assert {
        "collections",
        "records",
        "change_log",
        "record_versions",
        "clients",
        "mutations",
        "admin",
        "admin_sessions",
        "meta",
    } <= tables
    assert "expires_at" in client_columns


def test_init_database_is_idempotent(tmp_path):
    _, backups_dir, db_path = _fresh(tmp_path)
    init_database(db_path, backups_dir)
    conn = sqlite3.connect(db_path)
    instance_id = conn.execute("SELECT value FROM meta WHERE key='instance_id'").fetchone()[0]
    conn.close()
    result = init_database(db_path, backups_dir)
    assert result["applied"] == 0
    conn = sqlite3.connect(db_path)
    assert conn.execute("SELECT value FROM meta WHERE key='instance_id'").fetchone()[0] == instance_id
    conn.close()


def test_migration_creates_pre_migrate_backup_and_applies_next_version(tmp_path, monkeypatch):
    data_dir, backups_dir, db_path = _fresh(tmp_path)
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    original = db_module.MIGRATIONS_DIR
    (migrations_dir / "0001_init.sql").write_text(
        (original / "0001_init.sql").read_text(encoding="utf-8"), encoding="utf-8"
    )
    monkeypatch.setattr(db_module, "MIGRATIONS_DIR", migrations_dir)
    init_database(db_path, backups_dir)

    conn = sqlite3.connect(db_path)
    conn.execute("INSERT INTO meta(key, value) VALUES ('probe', 'before-migration')")
    conn.commit()
    conn.close()

    (migrations_dir / "0002_extra.sql").write_text(
        "-- add an extra table\nCREATE TABLE extra (id INTEGER PRIMARY KEY, note TEXT);\n",
        encoding="utf-8",
    )
    result = init_database(db_path, backups_dir)
    assert result == {"previous_version": 1, "schema_version": 2, "applied": 1}

    backups = list_backups(backups_dir)
    assert len(backups) == 1
    assert backups[0].kind == "pre-migrate"
    backup_path = backups_dir / backups[0].filename
    bconn = sqlite3.connect(backup_path)
    try:
        assert bconn.execute("PRAGMA user_version").fetchone()[0] == 1
        tables = {r[0] for r in bconn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "extra" not in tables
        assert bconn.execute("SELECT value FROM meta WHERE key='probe'").fetchone()[0] == "before-migration"
    finally:
        bconn.close()

    dconn = sqlite3.connect(db_path)
    try:
        assert dconn.execute("PRAGMA user_version").fetchone()[0] == 2
        assert "extra" in {
            r[0] for r in dconn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    finally:
        dconn.close()


def test_migration_gap_and_newer_schema_rejected(tmp_path, monkeypatch):
    _, backups_dir, db_path = _fresh(tmp_path)
    migrations_dir = tmp_path / "migrations"
    migrations_dir.mkdir()
    original = db_module.MIGRATIONS_DIR
    (migrations_dir / "0001_init.sql").write_text(
        (original / "0001_init.sql").read_text(encoding="utf-8"), encoding="utf-8"
    )
    monkeypatch.setattr(db_module, "MIGRATIONS_DIR", migrations_dir)
    init_database(db_path, backups_dir)

    (migrations_dir / "0003_gap.sql").write_text("CREATE TABLE gap (x INTEGER);\n", encoding="utf-8")
    with pytest.raises(MigrationError, match="连续版本号"):
        init_database(db_path, backups_dir)

    with pytest.raises(SchemaError):
        conn = sqlite3.connect(db_path)
        conn.execute("PRAGMA user_version = 99")
        conn.close()
        init_database(db_path, backups_dir)


def test_backup_creation_listing_and_whitelist(tmp_path):
    _, backups_dir, db_path = _fresh(tmp_path)
    init_database(db_path, backups_dir)
    Database(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO meta(key, value) VALUES ('probe', '1') ON CONFLICT(key) DO UPDATE SET value='1'"
        )
    now = utc_now()
    first = create_backup(db_path, backups_dir, now=now)
    second = create_backup(db_path, backups_dir, now=now)
    assert first.name.startswith("dataroost-") and first.name.endswith("Z.db")
    assert second.name.endswith("-1.db")
    assert (first.stat().st_mode & 0o777) == 0o600
    assert (
        validate_backup_file(first, latest_schema_version())["schema_version"]
        == latest_schema_version()
    )

    pre = create_backup(db_path, backups_dir, prefix="pre-migrate", now=now)
    items = list_backups(backups_dir)
    assert {item.filename for item in items} == {first.name, second.name, pre.name}
    kinds = [item.kind for item in items]
    assert kinds.count("dataroost") == 2 and kinds.count("pre-migrate") == 1

    assert backup_sort_key("dataroost-20260101T000000Z.db") < backup_sort_key(
        "dataroost-20260101T000000Z-1.db"
    )
    assert is_valid_backup_name("dataroost-20261231T235959Z-12.db")
    for bad in ("evil.db", "dataroost-2026.db", "../dataroost-20260101T000000Z.db", "a/b"):
        assert not is_valid_backup_name(bad)
    assert backup_file_info(backups_dir, "../x") is None
    assert backup_file_info(backups_dir, first.name).size > 0

    # Random non-whitelisted files are ignored by listing.
    (backups_dir / "notes.txt").write_text("x", encoding="utf-8")
    assert len(list_backups(backups_dir)) == 3


def test_prune_backups_keeps_newest_regular_backups(tmp_path):
    _, backups_dir, db_path = _fresh(tmp_path)
    init_database(db_path, backups_dir)
    names = []
    base = utc_now().replace(microsecond=0)
    for offset in range(4):
        moment = base + __import__("datetime").timedelta(seconds=offset)
        names.append(create_backup(db_path, backups_dir, now=moment).name)
    safety = create_backup(db_path, backups_dir, prefix="pre-restore", now=base).name
    removed = prune_backups(backups_dir, 2)
    assert sorted(removed) == sorted(names[:2])
    remaining = {b.filename for b in list_backups(backups_dir)}
    assert remaining == {names[2], names[3], safety}


def test_validate_backup_rejects_corrupt_and_wrong_schema(tmp_path):
    _, backups_dir, db_path = _fresh(tmp_path)
    init_database(db_path, backups_dir)
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"this is not sqlite")
    with pytest.raises(BackupError, match="无法读取|不是合法"):
        validate_backup_file(corrupt, 1)
    with pytest.raises(BackupError, match="不存在"):
        validate_backup_file(tmp_path / "missing.db", 1)

    valid = create_backup(db_path, backups_dir)
    with pytest.raises(BackupError, match="schema 版本"):
        validate_backup_file(valid, 99)


def test_restore_database_snapshots_current_and_removes_sidecars(tmp_path):
    data_dir, backups_dir, db_path = _fresh(tmp_path)
    init_database(db_path, backups_dir)
    with sqlite3.connect(db_path) as conn:
        conn.execute("INSERT INTO meta(key, value) VALUES ('probe', 'before-backup')")
    backup = create_backup(db_path, backups_dir)

    # Modify the live database after the backup and keep a reader connection open
    # so the update remains in the WAL sidecar until restore runs.
    reader = sqlite3.connect(db_path)
    reader.execute("SELECT COUNT(*) FROM meta").fetchone()
    writer = sqlite3.connect(db_path, isolation_level=None)
    writer.execute("PRAGMA wal_autocheckpoint = 0")
    writer.execute("BEGIN IMMEDIATE")
    writer.execute("UPDATE meta SET value = 'after-backup' WHERE key = 'probe'")
    writer.execute("COMMIT")
    writer.close()
    assert Path(str(db_path) + "-wal").exists()

    result = restore_database(
        db_path, backup, backups_dir, expected_schema_version=latest_schema_version()
    )
    reader.close()
    assert result["safety_backup"] is not None
    safety = Path(result["safety_backup"])
    assert safety.name.startswith("pre-restore-")
    assert safety.exists()

    # Restored database has the old value; safety backup has the newer value.
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT value FROM meta WHERE key='probe'").fetchone()[0] == "before-backup"
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "delete"
    finally:
        conn.close()
    assert not Path(str(db_path) + "-wal").exists()
    assert not Path(str(db_path) + "-shm").exists()
    assert (db_path.stat().st_mode & 0o777) == 0o600

    sconn = sqlite3.connect(safety)
    try:
        assert sconn.execute("SELECT value FROM meta WHERE key='probe'").fetchone()[0] == "after-backup"
    finally:
        sconn.close()

    # Restoring the safety backup brings the newer value back.
    restore_database(db_path, safety, backups_dir, expected_schema_version=latest_schema_version())
    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("SELECT value FROM meta WHERE key='probe'").fetchone()[0] == "after-backup"
    finally:
        conn.close()
