"""Domain data models and row conversion helpers."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Collection:
    name: str
    mode: str
    schema_version: int
    created_at: str
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "mode": self.mode,
            "schema_version": self.schema_version,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass(frozen=True)
class Record:
    collection: str
    id: str
    payload: Any
    rev: int
    seq: int
    deleted: bool
    updated_at: str
    updated_by: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "collection": self.collection,
            "id": self.id,
            "payload": None if self.deleted else self.payload,
            "rev": self.rev,
            "seq": self.seq,
            "deleted": self.deleted,
            "updated_at": self.updated_at,
            "updated_by": self.updated_by,
        }

    def summary_dict(self) -> dict[str, Any]:
        data = self.to_dict()
        data.pop("payload", None)
        return data


@dataclass(frozen=True)
class Client:
    id: str
    name: str
    kind: str
    token_hint: str
    collections: list[str] | None
    created_at: str
    revoked_at: str | None
    last_seen_at: str | None
    expires_at: str | None

    @property
    def revoked(self) -> bool:
        return self.revoked_at is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "token_hint": self.token_hint,
            "collections": self.collections,
            "created_at": self.created_at,
            "revoked_at": self.revoked_at,
            "last_seen_at": self.last_seen_at,
            "expires_at": self.expires_at,
        }


@dataclass(frozen=True)
class VersionMeta:
    collection: str
    record_id: str
    rev: int
    deleted: bool
    op: str
    updated_at: str
    updated_by: str
    payload_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "collection": self.collection,
            "id": self.record_id,
            "rev": self.rev,
            "deleted": self.deleted,
            "op": self.op,
            "updated_at": self.updated_at,
            "updated_by": self.updated_by,
            "payload_bytes": self.payload_bytes,
        }


@dataclass(frozen=True)
class VersionDetail:
    collection: str
    record_id: str
    rev: int
    payload: Any
    deleted: bool
    op: str
    updated_at: str
    updated_by: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "collection": self.collection,
            "id": self.record_id,
            "rev": self.rev,
            "payload": None if self.deleted else self.payload,
            "deleted": self.deleted,
            "op": self.op,
            "updated_at": self.updated_at,
            "updated_by": self.updated_by,
        }


def decode_payload(text: str | None) -> Any:
    """Decode canonical JSON text; SQL ``NULL`` means tombstone (never passed here)."""
    if text is None:
        return None
    return json.loads(text)


def row_to_collection(row: sqlite3.Row) -> Collection:
    return Collection(
        name=row["name"],
        mode=row["mode"],
        schema_version=int(row["schema_version"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def row_to_record(row: sqlite3.Row) -> Record:
    deleted = bool(row["deleted"])
    return Record(
        collection=row["collection"],
        id=row["id"],
        payload=None if deleted else decode_payload(row["payload"]),
        rev=int(row["rev"]),
        seq=int(row["seq"]),
        deleted=deleted,
        updated_at=row["updated_at"],
        updated_by=row["updated_by"],
    )


def row_to_client(row: sqlite3.Row) -> Client:
    raw_collections = row["collections_json"]
    collections: list[str] | None
    if raw_collections == "null":
        collections = None
    else:
        parsed = json.loads(raw_collections)
        collections = [str(item) for item in parsed]
    return Client(
        id=row["id"],
        name=row["name"],
        kind=row["kind"],
        token_hint=row["token_hint"],
        collections=collections,
        created_at=row["created_at"],
        revoked_at=row["revoked_at"],
        last_seen_at=row["last_seen_at"],
        expires_at=row["expires_at"],
    )
