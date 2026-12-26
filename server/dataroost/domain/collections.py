"""Collection management and validation."""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from ..storage.db import Database, get_head, get_tombstone_watermark, set_meta
from .errors import bad_request, not_found
from .models import Collection, row_to_collection
from .timeutil import now_iso

COLLECTION_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
COLLECTION_MODES = ("kv", "doc")


def validate_collection_name(value: Any) -> str:
    if not isinstance(value, str) or not COLLECTION_NAME_RE.match(value):
        raise bad_request(
            "集合名必须匹配 ^[a-z0-9][a-z0-9._-]{0,63}$（仅小写字母、数字、点、下划线和连字符）",
            field="name",
        )
    return value


def validate_mode(value: Any) -> str:
    if value not in COLLECTION_MODES:
        raise bad_request("集合模式必须是 kv 或 doc", field="mode")
    return value


def validate_schema_version(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise bad_request("schema_version 必须是非负整数", field="schema_version")
    return value


def get_collection(conn: sqlite3.Connection, name: str) -> Collection | None:
    row = conn.execute(
        "SELECT name, mode, schema_version, created_at, updated_at FROM collections WHERE name = ?",
        (name,),
    ).fetchone()
    return row_to_collection(row) if row is not None else None


def require_collection(conn: sqlite3.Connection, name: str) -> Collection:
    collection = get_collection(conn, name)
    if collection is None:
        raise not_found("集合不存在", details={"field": "collection", "collection": name})
    return collection


def create_collection(
    db: Database,
    name: str,
    mode: str,
    schema_version: int = 1,
    *,
    fail_if_exists: bool = False,
) -> tuple[Collection, bool]:
    """Create a collection idempotently.

    Returns ``(collection, created)``.  Mode is immutable: requesting a
    different mode for an existing collection raises ``collection_mode_mismatch``.
    """
    validate_collection_name(name)
    validate_mode(mode)
    validate_schema_version(schema_version)
    now = now_iso()
    with db.write() as conn:
        existing = get_collection(conn, name)
        if existing is not None:
            if fail_if_exists:
                from .errors import DomainError

                raise DomainError(
                    "collection_exists",
                    f"集合 {name} 已存在",
                    status=409,
                    details={"collection": name},
                )
            if existing.mode != mode:
                from .errors import DomainError

                raise DomainError(
                    "collection_mode_mismatch",
                    f"集合 {name} 已存在且模式为 {existing.mode}，不能改为 {mode}",
                    status=409,
                    details={
                        "collection": name,
                        "existing_mode": existing.mode,
                        "requested_mode": mode,
                    },
                )
            return existing, False
        conn.execute(
            "INSERT INTO collections(name, mode, schema_version, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (name, mode, schema_version, now, now),
        )
        created = get_collection(conn, name)
        assert created is not None
        return created, True


def list_collections(conn: sqlite3.Connection) -> list[Collection]:
    rows = conn.execute(
        "SELECT name, mode, schema_version, created_at, updated_at FROM collections ORDER BY name"
    ).fetchall()
    return [row_to_collection(row) for row in rows]


def list_collections_with_stats(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        WITH record_stats AS (
            SELECT collection,
                   COALESCE(SUM(CASE WHEN deleted = 0 THEN 1 ELSE 0 END), 0) AS record_count,
                   COALESCE(SUM(CASE WHEN deleted = 1 THEN 1 ELSE 0 END), 0) AS tombstone_count,
                   COALESCE(SUM(CASE WHEN deleted = 0 AND payload IS NOT NULL
                                     THEN LENGTH(CAST(payload AS BLOB)) ELSE 0 END), 0) AS data_bytes,
                   MAX(updated_at) AS last_change_at
            FROM records
            GROUP BY collection
        ),
        version_stats AS (
            SELECT collection,
                   COALESCE(SUM(CASE WHEN payload IS NOT NULL
                                     THEN LENGTH(CAST(payload AS BLOB)) ELSE 0 END), 0) AS history_bytes
            FROM record_versions
            GROUP BY collection
        )
        SELECT c.name, c.mode, c.schema_version, c.created_at, c.updated_at,
               COALESCE(rs.record_count, 0) AS record_count,
               COALESCE(rs.tombstone_count, 0) AS tombstone_count,
               COALESCE(rs.data_bytes, 0) AS data_bytes,
               COALESCE(vs.history_bytes, 0) AS history_bytes,
               rs.last_change_at AS last_change_at
        FROM collections c
        LEFT JOIN record_stats rs ON rs.collection = c.name
        LEFT JOIN version_stats vs ON vs.collection = c.name
        ORDER BY c.name
        """
    ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        data_bytes = int(row["data_bytes"])
        history_bytes = int(row["history_bytes"])
        item = {
            "name": row["name"],
            "mode": row["mode"],
            "schema_version": int(row["schema_version"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "record_count": int(row["record_count"]),
            "tombstone_count": int(row["tombstone_count"]),
            "data_bytes": data_bytes,
            "history_bytes": history_bytes,
            "size_bytes": data_bytes + history_bytes,
            "last_change_at": row["last_change_at"],
        }
        result.append(item)
    return result


def collection_stats(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    items = list_collections_with_stats(conn)
    for item in items:
        if item["name"] == name:
            return item
    return None


def update_schema_version(db: Database, name: str, schema_version: int) -> Collection:
    validate_collection_name(name)
    validate_schema_version(schema_version)
    with db.write() as conn:
        existing = get_collection(conn, name)
        if existing is None:
            raise not_found("集合不存在", details={"field": "collection", "collection": name})
        conn.execute(
            "UPDATE collections SET schema_version = ?, updated_at = ? WHERE name = ?",
            (schema_version, now_iso(), name),
        )
        updated = get_collection(conn, name)
        assert updated is not None
        return updated


def delete_collection(db: Database, name: str) -> dict[str, int]:
    """Permanently delete a collection and all data owned by it.

    Records, tombstones, versions, audit rows and related idempotency results
    are removed, and client collection whitelists are scrubbed.  When the
    platform has any history, the global head advances and the tombstone
    watermark is raised to the new head so existing client cursors are forced
    to resynchronize instead of retaining stale records after re-creation.
    """
    validate_collection_name(name)
    with db.write() as conn:
        existing = get_collection(conn, name)
        if existing is None:
            raise not_found("集合不存在", details={"field": "collection", "collection": name})

        mutation_keys: list[tuple[str, str]] = []
        for row in conn.execute("SELECT client_id, mutation_id, result_json FROM mutations"):
            try:
                result = json.loads(row["result_json"])
            except (TypeError, ValueError):
                continue
            if isinstance(result, dict) and result.get("collection") == name:
                mutation_keys.append((row["client_id"], row["mutation_id"]))

        records_deleted = max(
            conn.execute("DELETE FROM records WHERE collection = ?", (name,)).rowcount, 0
        )
        versions_deleted = max(
            conn.execute("DELETE FROM record_versions WHERE collection = ?", (name,)).rowcount, 0
        )
        change_log_deleted = max(
            conn.execute("DELETE FROM change_log WHERE collection = ?", (name,)).rowcount, 0
        )
        for client_id, mutation_id in mutation_keys:
            conn.execute(
                "DELETE FROM mutations WHERE client_id = ? AND mutation_id = ?",
                (client_id, mutation_id),
            )

        clients_updated = 0
        client_rows = conn.execute(
            "SELECT id, collections_json FROM clients WHERE collections_json != 'null'"
        ).fetchall()
        for row in client_rows:
            try:
                allowed = json.loads(row["collections_json"])
            except (TypeError, ValueError):
                continue
            if isinstance(allowed, list) and name in allowed:
                remaining = [item for item in allowed if item != name]
                conn.execute(
                    "UPDATE clients SET collections_json = ? WHERE id = ?",
                    (json.dumps(remaining, ensure_ascii=False, separators=(",", ":")), row["id"]),
                )
                clients_updated += 1

        conn.execute("DELETE FROM collections WHERE name = ?", (name,))

        old_head = get_head(conn)
        if old_head > 0:
            # Consume one autoincrement seq without retaining a fake audit row,
            # then move head + watermark together so old cursors must resync.
            now = now_iso()
            seq_cursor = conn.execute(
                "INSERT INTO change_log(collection, record_id, rev, op, actor, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (name, "__collection_deleted__", 1, "delete", "admin", now),
            )
            new_head = int(seq_cursor.lastrowid)
            conn.execute("DELETE FROM change_log WHERE seq = ?", (new_head,))
            set_meta(conn, "last_seq", str(new_head))
            watermark = max(get_tombstone_watermark(conn), new_head)
            set_meta(conn, "tombstone_watermark", str(watermark))

        return {
            "records": records_deleted,
            "versions": versions_deleted,
            "change_log": change_log_deleted,
            "mutations": len(mutation_keys),
            "clients_updated": clients_updated,
        }
