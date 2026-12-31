"""Record writes, conflict rules, history, deletion, restore and sync reads.

This module contains the protocol core.  See ``docs/protocol.md`` section
"Conflict matrix" for the truth table implemented by :func:`apply_sync_mutation`.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import unicodedata
from typing import Any

from ..config import LimitsConfig
from ..storage.db import (
    Database,
    get_head,
    get_meta,
    get_tombstone_watermark,
    set_meta,
)
from .collections import (
    require_collection,
    validate_collection_name,
)
from .errors import DomainError, bad_request, not_found, rev_mismatch
from .jsonutil import JsonValidationError, payload_byte_size, validate_and_canonicalize_payload
from .models import (
    Record,
    VersionDetail,
    VersionMeta,
    decode_payload,
    row_to_record,
)
from .timeutil import now_iso

MUTATION_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{8,64}$")
MAX_RECORD_ID_BYTES = 200
ADMIN_ACTOR = "admin"
logger = logging.getLogger("dataroost.records")
ADMIN_CLIENT_ID = "admin"


# ---------------------------------------------------------------------------
# validation helpers
# ---------------------------------------------------------------------------


def validate_mutation_id(value: Any) -> str:
    if not isinstance(value, str) or not MUTATION_ID_RE.match(value):
        raise bad_request(
            "mutation_id 必须是 8-64 位，仅包含字母、数字和 . _ : -",
            field="mutation_id",
        )
    return value


def validate_record_id(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise bad_request("记录 ID 必须是非空字符串", field="id")
    if "/" in value:
        raise bad_request("记录 ID 不能包含 '/'", field="id")
    for ch in value:
        if unicodedata.category(ch) == "Cc":
            raise bad_request("记录 ID 不能包含控制字符", field="id")
    try:
        raw = value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise bad_request("记录 ID 包含非法 Unicode 字符", field="id") from exc
    if len(raw) > MAX_RECORD_ID_BYTES:
        raise bad_request(f"记录 ID 超过 {MAX_RECORD_ID_BYTES} 字节上限", field="id")
    return value


def validate_base_rev(value: Any) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise bad_request("base_rev 必须是非负整数", field="base_rev")
    return value


def validate_non_negative_int(value: Any, field: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise bad_request(f"{field} 必须是非负整数", field=field)
    return value


def _payload_from_json_error(exc: JsonValidationError) -> DomainError:
    return DomainError(exc.code, exc.message, status=exc.http_status, details=exc.details)


def _canonical_payload_or_raise(value: Any, limits: LimitsConfig) -> str:
    try:
        return validate_and_canonicalize_payload(value, limits)
    except JsonValidationError as exc:
        raise _payload_from_json_error(exc) from exc


# ---------------------------------------------------------------------------
# row access and low-level write path
# ---------------------------------------------------------------------------


def get_record_row(conn: sqlite3.Connection, collection: str, record_id: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT collection, id, payload, rev, seq, deleted, updated_at, updated_by "
        "FROM records WHERE collection = ? AND id = ?",
        (collection, record_id),
    ).fetchone()


def _lookup_mutation(conn: sqlite3.Connection, client_id: str, mutation_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT result_json FROM mutations WHERE client_id = ? AND mutation_id = ?",
        (client_id, mutation_id),
    ).fetchone()
    if row is None:
        return None
    return json.loads(row["result_json"])


def _store_mutation(
    conn: sqlite3.Connection,
    client_id: str,
    mutation_id: str,
    status: str,
    result: dict[str, Any],
    created_at: str,
) -> None:
    conn.execute(
        "INSERT INTO mutations(client_id, mutation_id, status, result_json, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (
            client_id,
            mutation_id,
            status,
            json.dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            created_at,
        ),
    )


def _next_seq(
    conn: sqlite3.Connection,
    *,
    collection: str,
    record_id: str,
    rev: int,
    op: str,
    actor: str,
    now: str,
) -> int:
    cursor = conn.execute(
        "INSERT INTO change_log(collection, record_id, rev, op, actor, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (collection, record_id, rev, op, actor, now),
    )
    seq = int(cursor.lastrowid)
    set_meta(conn, "last_seq", str(seq))
    return seq


def _insert_version(
    conn: sqlite3.Connection,
    *,
    collection: str,
    record_id: str,
    rev: int,
    payload_text: str | None,
    deleted: bool,
    op: str,
    now: str,
    actor: str,
) -> None:
    conn.execute(
        "INSERT INTO record_versions(collection, record_id, rev, payload, deleted, op, updated_at, updated_by) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (collection, record_id, rev, None if deleted else payload_text, 1 if deleted else 0, op, now, actor),
    )


def _write_record(
    conn: sqlite3.Connection,
    *,
    collection: str,
    record_id: str,
    current_row: sqlite3.Row | None,
    payload_text: str | None,
    deleted: bool,
    op: str,
    actor: str,
    now: str,
) -> Record:
    """Apply a new revision to ``records`` and append history + change_log."""
    previous_rev = int(current_row["rev"]) if current_row is not None else 0
    rev = previous_rev + 1
    stored_payload = None if deleted else payload_text
    seq = _next_seq(
        conn,
        collection=collection,
        record_id=record_id,
        rev=rev,
        op=op,
        actor=actor,
        now=now,
    )
    conn.execute(
        """
        INSERT INTO records(collection, id, payload, rev, seq, deleted, updated_at, updated_by)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(collection, id) DO UPDATE SET
            payload = excluded.payload,
            rev = excluded.rev,
            seq = excluded.seq,
            deleted = excluded.deleted,
            updated_at = excluded.updated_at,
            updated_by = excluded.updated_by
        """,
        (collection, record_id, stored_payload, rev, seq, 1 if deleted else 0, now, actor),
    )
    _insert_version(
        conn,
        collection=collection,
        record_id=record_id,
        rev=rev,
        payload_text=stored_payload,
        deleted=deleted,
        op=op,
        now=now,
        actor=actor,
    )
    return Record(
        collection=collection,
        id=record_id,
        payload=None if deleted else decode_payload(stored_payload),
        rev=rev,
        seq=seq,
        deleted=deleted,
        updated_at=now,
        updated_by=actor,
    )


def _make_result(
    mutation_id: str,
    status: str,
    collection: str | None,
    record_id: str | None,
    record: Record | None,
    *,
    replayed: bool = False,
) -> dict[str, Any]:
    return {
        "mutation_id": mutation_id,
        "status": status,
        "replayed": replayed,
        "collection": collection,
        "id": record_id,
        "rev": record.rev if record is not None else None,
        "seq": record.seq if record is not None else None,
        "record": record.to_dict() if record is not None else None,
    }


def _make_error_result(
    mutation_id: str | None,
    collection: str | None,
    record_id: str | None,
    code: str,
    message: str,
    *,
    details: dict[str, Any] | None = None,
    retryable: bool = False,
    replayed: bool = False,
) -> dict[str, Any]:
    return {
        "mutation_id": mutation_id,
        "status": "error",
        "replayed": replayed,
        "collection": collection,
        "id": record_id,
        "error": {
            "code": code,
            "message": message,
            "details": details or {},
            "retryable": retryable,
        },
    }


# ---------------------------------------------------------------------------
# sync API: batch mutation application
# ---------------------------------------------------------------------------


def _validate_sync_mutation(
    conn: sqlite3.Connection,
    limits: LimitsConfig,
    allowed_collections: list[str] | None,
    mutation: dict[str, Any],
) -> dict[str, Any]:
    collection = validate_collection_name(mutation.get("collection"))
    if allowed_collections is not None and collection not in allowed_collections:
        raise DomainError(
            "forbidden",
            "当前 Token 无权访问该集合",
            status=403,
            details={"collection": collection},
        )
    # Raises not_found when the collection does not exist.
    require_collection(conn, collection)

    record_id = validate_record_id(mutation.get("id"))
    op = mutation.get("op")
    if op not in ("put", "delete"):
        raise bad_request("op 必须是 put 或 delete", field="op")
    base_rev = validate_base_rev(mutation.get("base_rev"))

    payload_text: str | None = None
    if op == "put":
        if "payload" not in mutation:
            raise bad_request("op=put 必须提供 payload", field="payload")
        payload_text = _canonical_payload_or_raise(mutation.get("payload"), limits)
    else:
        if "payload" in mutation:
            raise bad_request("op=delete 不允许携带 payload", field="payload")

    return {
        "collection": collection,
        "id": record_id,
        "op": op,
        "base_rev": base_rev,
        "payload_text": payload_text,
    }


def apply_sync_mutation(
    db: Database,
    limits: LimitsConfig,
    *,
    client_id: str,
    allowed_collections: list[str] | None,
    mutation: Any,
) -> dict[str, Any]:
    """Validate and apply one sync mutation in its own transaction.

    Returns the per-mutation result envelope.  Idempotent replays return the
    stored result with ``replayed: true``.
    """
    if not isinstance(mutation, dict):
        return _make_error_result(
            None, None, None, "invalid_request", "mutation 必须是 JSON 对象", retryable=False
        )

    raw_mutation_id = mutation.get("mutation_id")
    raw_collection = mutation.get("collection") if isinstance(mutation.get("collection"), str) else None
    raw_id = mutation.get("id") if isinstance(mutation.get("id"), str) else None
    if not isinstance(raw_mutation_id, str) or not MUTATION_ID_RE.match(raw_mutation_id):
        return _make_error_result(
            raw_mutation_id if isinstance(raw_mutation_id, str) else None,
            raw_collection,
            raw_id,
            "invalid_request",
            "mutation_id 必须是 8-64 位，仅包含字母、数字和 . _ : -",
            details={"field": "mutation_id"},
            retryable=False,
        )
    mutation_id = raw_mutation_id

    with db.write() as conn:
        replay = _lookup_mutation(conn, client_id, mutation_id)
        if replay is not None:
            replay["replayed"] = True
            return replay

        now = now_iso()
        try:
            spec = _validate_sync_mutation(conn, limits, allowed_collections, mutation)
        except DomainError as exc:
            result = _make_error_result(
                mutation_id,
                raw_collection,
                raw_id,
                exc.code,
                exc.message,
                details=exc.details,
                retryable=False,
            )
            _store_mutation(conn, client_id, mutation_id, "error", result, now)
            return result

        collection = spec["collection"]
        record_id = spec["id"]
        op = spec["op"]
        base_rev = spec["base_rev"]
        payload_text = spec["payload_text"]

        collection_row = conn.execute(
            "SELECT mode FROM collections WHERE name = ?", (collection,)
        ).fetchone()
        assert collection_row is not None
        mode = collection_row["mode"]

        current_row = get_record_row(conn, collection, record_id)
        current = row_to_record(current_row) if current_row is not None else None
        write = False

        if current is None:
            if op == "put":
                if base_rev == 0:
                    status, write = "applied", True
                else:
                    status = "conflict"
            else:
                if base_rev == 0:
                    status = "noop"
                else:
                    status = "conflict"
        elif not current.deleted:
            if base_rev == current.rev:
                status, write = "applied", True
            elif base_rev > current.rev:
                status = "conflict"
            elif mode == "kv":
                status, write = "superseded", True
            else:
                status = "conflict"
        else:  # current is a tombstone
            if op == "put":
                if base_rev == current.rev:
                    status, write = "applied", True
                else:
                    status = "deleted_conflict"
            else:
                if base_rev == current.rev:
                    status = "noop"
                else:
                    status = "deleted_conflict"

        if write:
            record: Record | None = _write_record(
                conn,
                collection=collection,
                record_id=record_id,
                current_row=current_row,
                payload_text=payload_text if op == "put" else None,
                deleted=(op == "delete"),
                op=op,
                actor=client_id,
                now=now,
            )
        else:
            record = current

        result = _make_result(mutation_id, status, collection, record_id, record)
        _store_mutation(conn, client_id, mutation_id, status, result, now)
        return result


def process_batch(
    db: Database,
    limits: LimitsConfig,
    *,
    client_id: str,
    allowed_collections: list[str] | None,
    mutations: list[Any],
    request_id: str | None = None,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for mutation in mutations:
        try:
            result = apply_sync_mutation(
                db,
                limits,
                client_id=client_id,
                allowed_collections=allowed_collections,
                mutation=mutation,
            )
        except sqlite3.Error as exc:
            raw_mid = mutation.get("mutation_id") if isinstance(mutation, dict) else None
            raw_coll = mutation.get("collection") if isinstance(mutation, dict) else None
            raw_id = mutation.get("id") if isinstance(mutation, dict) else None
            logger.exception(
                "sync batch database error request_id=%s client_id=%s mutation_id=%s "
                "collection=%s record_id=%s error_type=%s",
                request_id or "-",
                client_id,
                raw_mid if isinstance(raw_mid, str) else "-",
                raw_coll if isinstance(raw_coll, str) else "-",
                raw_id if isinstance(raw_id, str) else "-",
                type(exc).__name__,
            )
            retryable = isinstance(exc, sqlite3.OperationalError)
            result = _make_error_result(
                raw_mid if isinstance(raw_mid, str) else None,
                raw_coll if isinstance(raw_coll, str) else None,
                raw_id if isinstance(raw_id, str) else None,
                "internal_error",
                "数据库暂时不可用，请稍后重试" if retryable else "数据库操作失败",
                retryable=retryable,
            )
        results.append(result)
    return results


# ---------------------------------------------------------------------------
# admin write path (strict optimistic locking, no LWW fallback)
# ---------------------------------------------------------------------------


def _admin_replay(conn: sqlite3.Connection, mutation_id: str) -> dict[str, Any] | None:
    replay = _lookup_mutation(conn, ADMIN_CLIENT_ID, mutation_id)
    if replay is not None:
        replay["replayed"] = True
    return replay


def admin_put_record(
    db: Database,
    limits: LimitsConfig,
    collection: str,
    record_id: str,
    *,
    base_rev: Any,
    payload: Any,
    mutation_id: Any,
    actor: str = ADMIN_ACTOR,
) -> dict[str, Any]:
    mutation_id = validate_mutation_id(mutation_id)
    with db.write() as conn:
        replay = _admin_replay(conn, mutation_id)
        if replay is not None:
            return replay

        validate_collection_name(collection)
        validate_record_id(record_id)
        require_collection(conn, collection)
        base_rev = validate_base_rev(base_rev)
        payload_text = _canonical_payload_or_raise(payload, limits)

        current_row = get_record_row(conn, collection, record_id)
        current = row_to_record(current_row) if current_row is not None else None
        expected_rev = current.rev if current is not None else 0
        if base_rev != expected_rev:
            raise rev_mismatch(current=current.to_dict() if current is not None else None)

        now = now_iso()
        record = _write_record(
            conn,
            collection=collection,
            record_id=record_id,
            current_row=current_row,
            payload_text=payload_text,
            deleted=False,
            op="put",
            actor=actor,
            now=now,
        )
        result = _make_result(mutation_id, "applied", collection, record_id, record)
        _store_mutation(conn, ADMIN_CLIENT_ID, mutation_id, "applied", result, now)
        return result


def admin_delete_record(
    db: Database,
    collection: str,
    record_id: str,
    *,
    base_rev: Any,
    mutation_id: Any,
    actor: str = ADMIN_ACTOR,
) -> dict[str, Any]:
    mutation_id = validate_mutation_id(mutation_id)
    with db.write() as conn:
        replay = _admin_replay(conn, mutation_id)
        if replay is not None:
            return replay

        validate_collection_name(collection)
        validate_record_id(record_id)
        require_collection(conn, collection)
        base_rev = validate_base_rev(base_rev)

        now = now_iso()
        current_row = get_record_row(conn, collection, record_id)
        current = row_to_record(current_row) if current_row is not None else None
        expected_rev = current.rev if current is not None else 0
        if base_rev != expected_rev:
            raise rev_mismatch(current=current.to_dict() if current is not None else None)

        if current is None:
            result = _make_result(mutation_id, "noop", collection, record_id, None)
            _store_mutation(conn, ADMIN_CLIENT_ID, mutation_id, "noop", result, now)
            return result
        if current.deleted:
            result = _make_result(mutation_id, "noop", collection, record_id, current)
            _store_mutation(conn, ADMIN_CLIENT_ID, mutation_id, "noop", result, now)
            return result

        record = _write_record(
            conn,
            collection=collection,
            record_id=record_id,
            current_row=current_row,
            payload_text=None,
            deleted=True,
            op="delete",
            actor=actor,
            now=now,
        )
        result = _make_result(mutation_id, "applied", collection, record_id, record)
        _store_mutation(conn, ADMIN_CLIENT_ID, mutation_id, "applied", result, now)
        return result


def admin_restore_version(
    db: Database,
    collection: str,
    record_id: str,
    *,
    version_rev: Any,
    base_rev: Any,
    mutation_id: Any,
    actor: str = ADMIN_ACTOR,
) -> dict[str, Any]:
    mutation_id = validate_mutation_id(mutation_id)
    with db.write() as conn:
        replay = _admin_replay(conn, mutation_id)
        if replay is not None:
            return replay

        validate_collection_name(collection)
        validate_record_id(record_id)
        require_collection(conn, collection)
        version_rev = validate_non_negative_int(version_rev, "version_rev")
        base_rev = validate_base_rev(base_rev)

        version_row = conn.execute(
            "SELECT rev, payload, deleted FROM record_versions "
            "WHERE collection = ? AND record_id = ? AND rev = ?",
            (collection, record_id, version_rev),
        ).fetchone()
        if version_row is None:
            raise not_found(
                "指定版本不存在",
                details={"field": "version_rev", "version_rev": version_rev},
            )

        current_row = get_record_row(conn, collection, record_id)
        current = row_to_record(current_row) if current_row is not None else None
        expected_rev = current.rev if current is not None else 0
        if base_rev != expected_rev:
            raise rev_mismatch(current=current.to_dict() if current is not None else None)
        if bool(version_row["deleted"]):
            raise bad_request("无法从删除态版本恢复，请选择删除前的历史版本", field="version_rev")
        payload_text = version_row["payload"]
        if payload_text is None:  # pragma: no cover - guarded by deleted flag
            raise bad_request("该版本没有可恢复的载荷", field="version_rev")

        now = now_iso()
        record = _write_record(
            conn,
            collection=collection,
            record_id=record_id,
            current_row=current_row,
            payload_text=payload_text,
            deleted=False,
            op="restore",
            actor=actor,
            now=now,
        )
        result = _make_result(mutation_id, "applied", collection, record_id, record)
        _store_mutation(conn, ADMIN_CLIENT_ID, mutation_id, "applied", result, now)
        return result


# ---------------------------------------------------------------------------
# sync pull
# ---------------------------------------------------------------------------


def pull_changes(
    db: Database,
    collection: str,
    *,
    since: int,
    until: int | None,
    limit: int,
) -> dict[str, Any]:
    validate_collection_name(collection)
    validate_non_negative_int(since, "since")
    if until is not None:
        validate_non_negative_int(until, "until")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise bad_request("limit 必须是正整数", field="limit")

    with db.read() as conn:
        coll = require_collection(conn, collection)
        head = get_head(conn)
        watermark = get_tombstone_watermark(conn)

        if until is not None and until < since:
            raise bad_request("until 不能小于 since", field="until")

        if since > 0 and (since < watermark or since > head):
            return {
                "collection": coll.name,
                "mode": coll.mode,
                "since": since,
                "until": head,
                "next_since": 0,
                "head": head,
                "has_more": False,
                "resync_required": True,
                "tombstone_watermark": watermark,
                "records": [],
            }

        if until is None:
            effective_until = head
        else:
            effective_until = min(until, head)
            if effective_until < since:
                effective_until = since

        rows = conn.execute(
            "SELECT collection, id, payload, rev, seq, deleted, updated_at, updated_by "
            "FROM records WHERE collection = ? AND seq > ? AND seq <= ? "
            "ORDER BY seq ASC LIMIT ?",
            (collection, since, effective_until, limit + 1),
        ).fetchall()
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        records = [row_to_record(row).to_dict() for row in page_rows]
        if has_more:
            next_since = int(page_rows[-1]["seq"])
        else:
            next_since = effective_until
        return {
            "collection": coll.name,
            "mode": coll.mode,
            "since": since,
            "until": effective_until,
            "next_since": next_since,
            "head": head,
            "has_more": has_more,
            "resync_required": False,
            "tombstone_watermark": watermark,
            "records": records,
        }


# ---------------------------------------------------------------------------
# admin read queries
# ---------------------------------------------------------------------------


def list_admin_records(
    db: Database,
    collection: str,
    *,
    q: str | None = None,
    deleted: str = "exclude",
    offset: int = 0,
    limit: int = 50,
) -> dict[str, Any]:
    validate_collection_name(collection)
    if deleted not in ("exclude", "include", "only"):
        raise bad_request("deleted 必须是 exclude、include 或 only", field="deleted")
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise bad_request("offset 必须是非负整数", field="offset")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise bad_request("limit 必须是正整数", field="limit")
    if q is not None and not isinstance(q, str):
        raise bad_request("q 必须是字符串", field="q")
    if q is not None and len(q) > 200:
        raise bad_request("q 长度不能超过 200", field="q")

    with db.read() as conn:
        require_collection(conn, collection)
        clauses = ["collection = ?"]
        params: list[Any] = [collection]
        if deleted == "exclude":
            clauses.append("deleted = 0")
        elif deleted == "only":
            clauses.append("deleted = 1")
        if q:
            clauses.append("substr(id, 1, length(?)) = ?")
            params.extend([q, q])
        where = " AND ".join(clauses)
        total_row = conn.execute(
            f"SELECT COUNT(*) AS c FROM records WHERE {where}",  # noqa: S608 - fixed clause fragments
            params,
        ).fetchone()
        total = int(total_row["c"]) if total_row is not None else 0
        rows = conn.execute(
            "SELECT collection, id, payload, rev, seq, deleted, updated_at, updated_by "
            f"FROM records WHERE {where} "  # noqa: S608
            "ORDER BY updated_at DESC, seq DESC, id ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        items = [row_to_record(row).summary_dict() for row in rows]
        return {"items": items, "total": total, "offset": offset, "limit": limit}


def get_admin_record(db: Database, collection: str, record_id: str) -> dict[str, Any]:
    validate_collection_name(collection)
    validate_record_id(record_id)
    with db.read() as conn:
        require_collection(conn, collection)
        row = get_record_row(conn, collection, record_id)
        if row is None:
            raise not_found("记录不存在", details={"collection": collection, "id": record_id})
        return row_to_record(row).to_dict()


def list_record_versions(
    db: Database,
    collection: str,
    record_id: str,
    *,
    before_rev: int | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    validate_collection_name(collection)
    validate_record_id(record_id)
    if before_rev is not None:
        validate_non_negative_int(before_rev, "before_rev")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise bad_request("limit 必须是正整数", field="limit")
    with db.read() as conn:
        require_collection(conn, collection)
        if get_record_row(conn, collection, record_id) is None:
            raise not_found("记录不存在", details={"collection": collection, "id": record_id})
        clauses = ["collection = ?", "record_id = ?"]
        params: list[Any] = [collection, record_id]
        if before_rev is not None:
            clauses.append("rev < ?")
            params.append(before_rev)
        rows = conn.execute(
            "SELECT collection, record_id, rev, payload, deleted, op, updated_at, updated_by "
            f"FROM record_versions WHERE {' AND '.join(clauses)} "  # noqa: S608
            "ORDER BY rev DESC LIMIT ?",
            [*params, limit + 1],
        ).fetchall()
        has_more = len(rows) > limit
        items: list[dict[str, Any]] = []
        for row in rows[:limit]:
            payload_bytes = (
                payload_byte_size(row["payload"])
                if row["payload"] is not None and not bool(row["deleted"])
                else 0
            )
            items.append(
                VersionMeta(
                    collection=row["collection"],
                    record_id=row["record_id"],
                    rev=int(row["rev"]),
                    deleted=bool(row["deleted"]),
                    op=row["op"],
                    updated_at=row["updated_at"],
                    updated_by=row["updated_by"],
                    payload_bytes=payload_bytes,
                ).to_dict()
            )
        return {"items": items, "has_more": has_more}


def get_record_version(
    db: Database, collection: str, record_id: str, rev: int
) -> dict[str, Any]:
    validate_collection_name(collection)
    validate_record_id(record_id)
    validate_non_negative_int(rev, "rev")
    with db.read() as conn:
        require_collection(conn, collection)
        row = conn.execute(
            "SELECT collection, record_id, rev, payload, deleted, op, updated_at, updated_by "
            "FROM record_versions WHERE collection = ? AND record_id = ? AND rev = ?",
            (collection, record_id, rev),
        ).fetchone()
        if row is None:
            raise not_found(
                "指定版本不存在",
                details={"collection": collection, "id": record_id, "rev": rev},
            )
        deleted = bool(row["deleted"])
        return VersionDetail(
            collection=row["collection"],
            record_id=row["record_id"],
            rev=int(row["rev"]),
            payload=None if deleted else decode_payload(row["payload"]),
            deleted=deleted,
            op=row["op"],
            updated_at=row["updated_at"],
            updated_by=row["updated_by"],
        ).to_dict()


# ---------------------------------------------------------------------------
# lightweight stats used by the admin overview
# ---------------------------------------------------------------------------


def overall_stats(db: Database) -> dict[str, Any]:
    with db.read() as conn:
        collections_count = int(
            conn.execute("SELECT COUNT(*) AS c FROM collections").fetchone()["c"]
        )
        row = conn.execute(
            "SELECT "
            "COALESCE(SUM(CASE WHEN deleted = 0 THEN 1 ELSE 0 END), 0) AS live, "
            "COALESCE(SUM(CASE WHEN deleted = 1 THEN 1 ELSE 0 END), 0) AS tombstones "
            "FROM records"
        ).fetchone()
        clients_row = conn.execute(
            "SELECT COUNT(*) AS total, "
            "COALESCE(SUM(CASE WHEN revoked_at IS NULL "
            "AND (expires_at IS NULL OR expires_at > ?) THEN 1 ELSE 0 END), 0) AS active "
            "FROM clients",
            (now_iso(),),
        ).fetchone()
        return {
            "collections_count": collections_count,
            "records_count": int(row["live"]),
            "tombstones_count": int(row["tombstones"]),
            "clients_count": int(clients_row["active"]),
            "clients_total": int(clients_row["total"]),
            "head": get_head(conn),
            "tombstone_watermark": get_tombstone_watermark(conn),
            "instance_id": get_meta(conn, "instance_id", ""),
            "initialized_at": get_meta(conn, "initialized_at", ""),
        }
