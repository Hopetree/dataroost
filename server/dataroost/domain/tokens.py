"""Client tokens: creation, hashing, authentication, revocation, rotation and expiry."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from datetime import timedelta
from typing import Any

from ..storage.db import Database
from .collections import validate_collection_name
from .errors import DomainError, bad_request, not_found, unauthorized
from .models import Client, row_to_client
from .timeutil import format_iso, now_iso, parse_iso, utc_now

TOKEN_PREFIX = "dr_"
TOKEN_HINT_LENGTH = 10
CLIENT_KINDS = ("extension", "app", "other")
LAST_SEEN_THROTTLE = timedelta(seconds=60)
_CLIENT_COLUMNS = (
    "id, name, kind, token_hint, collections_json, created_at, revoked_at, last_seen_at, expires_at"
)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def generate_token() -> str:
    # token_urlsafe(32) yields 256 bits of entropy.
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def token_hint(token: str) -> str:
    return token[:TOKEN_HINT_LENGTH]


def validate_client_name(value: Any) -> str:
    if not isinstance(value, str):
        raise bad_request("name 必须是字符串", field="name")
    name = value.strip()
    if not name:
        raise bad_request("name 不能为空", field="name")
    if len(name) > 100:
        raise bad_request("name 长度不能超过 100", field="name")
    return name


def validate_client_kind(value: Any) -> str:
    if value not in CLIENT_KINDS:
        raise bad_request("kind 必须是 extension、app 或 other", field="kind")
    return value


def parse_expires_at(value: Any) -> str | None:
    """Validate an optional absolute expiration timestamp and normalize to UTC ISO."""
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise bad_request("expires_at 必须是 ISO-8601 时间字符串或 null", field="expires_at")
    try:
        parsed = parse_iso(value)
    except ValueError as exc:
        raise bad_request("expires_at 必须是合法的 ISO-8601 时间", field="expires_at") from exc
    if parsed <= utc_now():
        raise bad_request("expires_at 必须晚于当前时间", field="expires_at")
    return format_iso(parsed)


def is_expired(expires_at: str | None, *, now: str | None = None) -> bool:
    if expires_at is None:
        return False
    return expires_at <= (now or now_iso())


def normalize_collections(value: Any) -> list[str] | None:
    if value is None:
        return None
    if not isinstance(value, list):
        raise bad_request("collections 必须是 null 或集合名数组", field="collections")
    result: list[str] = []
    seen: set[str] = set()
    for item in value:
        name = validate_collection_name(item)
        if name not in seen:
            seen.add(name)
            result.append(name)
    return result


def collections_to_json(collections: list[str] | None) -> str:
    if collections is None:
        return "null"
    return json.dumps(collections, ensure_ascii=False, separators=(",", ":"))


def get_client_by_id(conn: sqlite3.Connection, client_id: str) -> Client | None:
    row = conn.execute(
        f"SELECT {_CLIENT_COLUMNS} FROM clients WHERE id = ?",
        (client_id,),
    ).fetchone()
    return row_to_client(row) if row is not None else None


def list_clients(db: Database) -> list[Client]:
    with db.read() as conn:
        rows = conn.execute(
            f"SELECT {_CLIENT_COLUMNS} FROM clients ORDER BY created_at DESC, id DESC"
        ).fetchall()
        return [row_to_client(row) for row in rows]


def create_client(
    db: Database,
    *,
    name: Any,
    kind: Any,
    collections: Any,
    expires_at: Any = None,
) -> tuple[Client, str]:
    """Create a client and return ``(client, token)``; token is shown once."""
    clean_name = validate_client_name(name)
    clean_kind = validate_client_kind(kind)
    clean_collections = normalize_collections(collections)
    clean_expires_at = parse_expires_at(expires_at)
    client_id = "cl_" + secrets.token_hex(6)
    now = now_iso()
    for _ in range(5):
        token = generate_token()
        token_hash = hash_token(token)
        try:
            with db.write() as conn:
                conn.execute(
                    "INSERT INTO clients("
                    "id, name, kind, token_hash, token_hint, collections_json, created_at, expires_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        client_id,
                        clean_name,
                        clean_kind,
                        token_hash,
                        token_hint(token),
                        collections_to_json(clean_collections),
                        now,
                        clean_expires_at,
                    ),
                )
                row = conn.execute(
                    f"SELECT {_CLIENT_COLUMNS} FROM clients WHERE id = ?",
                    (client_id,),
                ).fetchone()
                assert row is not None
                return row_to_client(row), token
        except sqlite3.IntegrityError:
            # Token hash or client id collision: extremely unlikely, retry with fresh values.
            client_id = "cl_" + secrets.token_hex(6)
            continue
    raise DomainError("internal_error", "无法生成唯一客户端标识，请重试", status=500)


def authenticate_token(db: Database, token: Any) -> Client:
    """Resolve a bearer token to an active, non-expired client and throttle-update last_seen_at."""
    if not isinstance(token, str) or not token.startswith(TOKEN_PREFIX) or len(token) > 512:
        raise unauthorized("无效或缺失的访问令牌")
    digest = hash_token(token)
    with db.read() as conn:
        row = conn.execute(
            f"SELECT {_CLIENT_COLUMNS} FROM clients WHERE token_hash = ?",
            (digest,),
        ).fetchone()
    if row is None or row["revoked_at"] is not None:
        raise unauthorized("无效或已吊销的访问令牌")
    now = utc_now()
    now_text = format_iso(now)
    if is_expired(row["expires_at"], now=now_text):
        raise unauthorized("访问令牌已过期")
    client = row_to_client(row)
    threshold = format_iso(now - LAST_SEEN_THROTTLE)
    if client.last_seen_at is None or client.last_seen_at < threshold:
        with db.write() as conn:
            conn.execute(
                "UPDATE clients SET last_seen_at = ? "
                "WHERE id = ? AND (last_seen_at IS NULL OR last_seen_at < ?)",
                (now_text, client.id, threshold),
            )
    return client


def revoke_client(db: Database, client_id: str) -> Client:
    with db.write() as conn:
        client = get_client_by_id(conn, client_id)
        if client is None:
            raise not_found("客户端不存在", details={"client_id": client_id})
        if client.revoked_at is None:
            conn.execute(
                "UPDATE clients SET revoked_at = ? WHERE id = ?", (now_iso(), client_id)
            )
            client = get_client_by_id(conn, client_id)
            assert client is not None
        return client


def rotate_client(db: Database, client_id: str) -> tuple[Client, str]:
    """Issue a new token for a non-revoked, non-expired client; the old token stops working."""
    with db.write() as conn:
        client = get_client_by_id(conn, client_id)
        if client is None:
            raise not_found("客户端不存在", details={"client_id": client_id})
        if client.revoked_at is not None:
            raise DomainError(
                "client_revoked",
                "客户端已吊销，无法轮换 Token；请新建客户端",
                status=409,
                details={"client_id": client_id},
            )
        if is_expired(client.expires_at):
            raise DomainError(
                "client_expired",
                "客户端 Token 已过期，请先调整有效期后再轮换",
                status=409,
                details={"client_id": client_id},
            )
        for _ in range(5):
            token = generate_token()
            try:
                conn.execute(
                    "UPDATE clients SET token_hash = ?, token_hint = ? WHERE id = ?",
                    (hash_token(token), token_hint(token), client_id),
                )
                updated = get_client_by_id(conn, client_id)
                assert updated is not None
                return updated, token
            except sqlite3.IntegrityError:
                continue
        raise DomainError("internal_error", "无法生成唯一令牌，请重试", status=500)


def update_client_expiry(db: Database, client_id: str, expires_at: Any) -> Client:
    clean_expires_at = parse_expires_at(expires_at)
    with db.write() as conn:
        client = get_client_by_id(conn, client_id)
        if client is None:
            raise not_found("客户端不存在", details={"client_id": client_id})
        if client.revoked_at is not None:
            raise DomainError(
                "client_revoked",
                "客户端已吊销，无法修改有效期",
                status=409,
                details={"client_id": client_id},
            )
        conn.execute(
            "UPDATE clients SET expires_at = ? WHERE id = ?",
            (clean_expires_at, client_id),
        )
        updated = get_client_by_id(conn, client_id)
        assert updated is not None
        return updated


def delete_client(db: Database, client_id: str) -> None:
    with db.write() as conn:
        client = get_client_by_id(conn, client_id)
        if client is None:
            raise not_found("客户端不存在", details={"client_id": client_id})
        if client.revoked_at is None:
            raise DomainError(
                "client_not_revoked",
                "客户端尚未吊销，请先吊销后再删除",
                status=409,
                details={"client_id": client_id},
            )
        conn.execute("DELETE FROM clients WHERE id = ?", (client_id,))


def can_access_collection(client: Client, collection: str) -> bool:
    return client.collections is None or collection in client.collections
