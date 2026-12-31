"""Read-only audit timeline queries over ``change_log``."""

from __future__ import annotations

from typing import Any

from ..storage.db import Database
from .collections import validate_collection_name
from .errors import bad_request

AUDIT_OPS = ("put", "delete", "restore")


def list_audit_entries(
    db: Database,
    *,
    limit: int = 50,
    before_seq: int | None = None,
    collection: str | None = None,
    op: str | None = None,
    actor: str | None = None,
) -> dict[str, Any]:
    """Return audit rows newest-first with cursor pagination."""
    if limit < 1:
        raise bad_request("limit 必须大于 0", field="limit")
    if before_seq is not None and before_seq < 0:
        raise bad_request("before_seq 必须是非负整数", field="before_seq")
    clauses: list[str] = []
    params: list[Any] = []
    if before_seq is not None:
        clauses.append("seq < ?")
        params.append(before_seq)
    if collection is not None:
        validate_collection_name(collection)
        clauses.append("collection = ?")
        params.append(collection)
    if op is not None:
        if op not in AUDIT_OPS:
            raise bad_request("op 必须是 put、delete 或 restore", field="op")
        clauses.append("op = ?")
        params.append(op)
    if actor is not None:
        if not isinstance(actor, str) or not actor.strip():
            raise bad_request("actor 必须是非空字符串", field="actor")
        actor_clean = actor.strip()
        if len(actor_clean) > 128:
            raise bad_request("actor 不能超过 128 个字符", field="actor")
        clauses.append("actor = ?")
        params.append(actor_clean)

    sql = (
        "SELECT seq, collection, record_id, rev, op, actor, created_at "
        "FROM change_log"
    )
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY seq DESC LIMIT ?"
    params.append(limit + 1)
    with db.read() as conn:
        rows = conn.execute(sql, params).fetchall()
    has_more = len(rows) > limit
    visible = rows[:limit]
    items = [
        {
            "seq": int(row["seq"]),
            "collection": row["collection"],
            "record_id": row["record_id"],
            "rev": int(row["rev"]),
            "op": row["op"],
            "actor": row["actor"],
            "created_at": row["created_at"],
        }
        for row in visible
    ]
    next_before_seq = items[-1]["seq"] if has_more and items else None
    return {
        "items": items,
        "has_more": has_more,
        "next_before_seq": next_before_seq,
    }
