"""Collection-level export and merge-import (JSON / NDJSON)."""

from __future__ import annotations

import json
import secrets
from typing import Any

from ..config import LimitsConfig
from ..storage.db import Database
from .collections import (
    create_collection,
    get_collection,
    require_collection,
    validate_collection_name,
    validate_mode,
    validate_schema_version,
)
from .errors import DomainError, bad_request, not_found
from .jsonutil import (
    JsonValidationError,
    strict_loads,
    validate_and_canonicalize_payload,
    validate_tree,
)
from .models import decode_payload
from .records import admin_put_record, validate_record_id
from .timeutil import now_iso

EXPORT_FORMAT = "dataroost.collection.v1"
EXPORT_FORMATS = ("json", "ndjson")
IMPORT_ACTOR = "import"


def validate_export_format(value: Any) -> str:
    if value not in EXPORT_FORMATS:
        raise bad_request("format 必须是 json 或 ndjson", field="format")
    return str(value)


def _json_error(exc: JsonValidationError, *, line: int | None = None) -> DomainError:
    message = exc.message
    details = dict(exc.details)
    if line is not None:
        message = f"第 {line} 行: {message}"
        details["line"] = line
    return DomainError(
        exc.code,
        message,
        status=exc.http_status,
        details=details,
    )


def _validate_metadata(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise bad_request("导入文件缺少集合元数据", field="file")
    name = validate_collection_name(raw.get("name"))
    mode = validate_mode(raw.get("mode"))
    schema_version = validate_schema_version(raw.get("schema_version", 1))
    return {"name": name, "mode": mode, "schema_version": schema_version}


def _parse_import_content(
    text: str,
    limits: LimitsConfig,
    *,
    format: str,
) -> tuple[dict[str, Any], list[Any]]:
    depth = limits.json_max_depth + 4
    if format == "json":
        try:
            document = strict_loads(text)
            validate_tree(document, depth)
        except JsonValidationError as exc:
            raise _json_error(exc) from exc
        if not isinstance(document, dict):
            raise bad_request("JSON 导入文件顶层必须是对象", field="file")
        if document.get("format") != EXPORT_FORMAT:
            raise bad_request(
                f"不支持的导出格式，需要 format={EXPORT_FORMAT}",
                field="file",
                details={"format": document.get("format")},
            )
        metadata = _validate_metadata(document.get("collection"))
        records = document.get("records")
        if not isinstance(records, list):
            raise bad_request("导入文件缺少 records 数组", field="file")
        return metadata, records

    metadata: dict[str, Any] | None = None
    records: list[Any] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip():
            continue
        try:
            node = strict_loads(raw_line)
            validate_tree(node, depth)
        except JsonValidationError as exc:
            raise _json_error(exc, line=line_no) from exc
        if not isinstance(node, dict):
            raise bad_request(f"第 {line_no} 行必须是 JSON 对象", field="file")
        if metadata is None:
            if node.get("type") != "collection" or node.get("format") != EXPORT_FORMAT:
                raise bad_request(
                    "NDJSON 第一行必须是 type=collection 且包含受支持的 format 元数据",
                    field="file",
                    details={"line": line_no},
                )
            metadata = _validate_metadata(node)
            continue
        if node.get("type") != "record":
            raise bad_request(
                f"第 {line_no} 行 type 必须是 record",
                field="file",
                details={"line": line_no},
            )
        records.append(node)
    if metadata is None:
        raise bad_request("NDJSON 导入文件为空或缺少集合元数据", field="file")
    return metadata, records


def _validate_import_record(
    raw: Any,
    limits: LimitsConfig,
    *,
    index: int,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise bad_request(f"第 {index} 条记录必须是 JSON 对象", field="file")
    record_id = validate_record_id(raw.get("id"))
    if "payload" not in raw:
        raise bad_request(
            f"第 {index} 条记录缺少 payload",
            field="file",
            details={"id": record_id},
        )
    if raw.get("deleted") is True:
        raise bad_request(
            "导入文件只能包含存活记录，不能包含墓碑记录",
            field="file",
            details={"id": record_id},
        )
    try:
        canonical = validate_and_canonicalize_payload(raw["payload"], limits)
    except JsonValidationError as exc:
        error = _json_error(exc)
        error.details.setdefault("id", record_id)
        raise error from exc
    return {"id": record_id, "payload": raw["payload"], "canonical": canonical}


def export_collection(
    db: Database,
    name: str,
    *,
    format: str = "json",
) -> dict[str, Any]:
    """Export all live records of one collection as JSON or NDJSON."""
    validate_collection_name(name)
    export_format = validate_export_format(format)
    with db.read() as conn:
        collection = require_collection(conn, name)
        rows = conn.execute(
            "SELECT id, payload FROM records "
            "WHERE collection = ? AND deleted = 0 ORDER BY id",
            (name,),
        ).fetchall()
    records = [
        {"id": row["id"], "payload": decode_payload(row["payload"])}
        for row in rows
    ]
    exported_at = now_iso()
    metadata = {
        "name": collection.name,
        "mode": collection.mode,
        "schema_version": collection.schema_version,
    }
    if export_format == "json":
        document = {
            "format": EXPORT_FORMAT,
            "exported_at": exported_at,
            "collection": metadata,
            "record_count": len(records),
            "records": records,
        }
        content = json.dumps(document, ensure_ascii=False, indent=2) + "\n"
    else:
        lines = [
            json.dumps(
                {
                    "type": "collection",
                    "format": EXPORT_FORMAT,
                    "exported_at": exported_at,
                    **metadata,
                    "record_count": len(records),
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
        ]
        lines.extend(
            json.dumps(
                {"type": "record", "id": record["id"], "payload": record["payload"]},
                ensure_ascii=False,
                separators=(",", ":"),
            )
            for record in records
        )
        content = "\n".join(lines) + "\n"
    return {
        "content": content,
        "format": export_format,
        "collection": collection.to_dict(),
        "record_count": len(records),
        "exported_at": exported_at,
    }


def import_collection(
    db: Database,
    limits: LimitsConfig,
    name: str,
    data: bytes,
    *,
    format: str = "json",
    create: bool = False,
) -> dict[str, Any]:
    """Merge imported live records into ``name``, optionally creating it."""
    validate_collection_name(name)
    import_format = validate_export_format(format)
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise bad_request("导入文件不能为空", field="file")
    try:
        text = bytes(data).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise bad_request("导入文件必须是合法的 UTF-8 文本", field="file") from exc

    metadata, raw_records = _parse_import_content(text, limits, format=import_format)
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw_record in enumerate(raw_records, start=1):
        entry = _validate_import_record(raw_record, limits, index=index)
        if entry["id"] in seen:
            raise bad_request(
                f"导入文件包含重复记录 ID: {entry['id']}",
                field="file",
                details={"id": entry["id"]},
            )
        seen.add(entry["id"])
        entries.append(entry)

    with db.read() as conn:
        existing = get_collection(conn, name)
    if existing is None:
        if not create:
            raise not_found(
                "集合不存在，可启用自动创建后重试",
                details={"field": "collection", "collection": name},
            )
        _collection, collection_created = create_collection(
            db, name, metadata["mode"], metadata["schema_version"]
        )
    else:
        if existing.mode != metadata["mode"]:
            raise DomainError(
                "collection_mode_mismatch",
                f"集合 {name} 已存在且模式为 {existing.mode}，导入文件模式为 {metadata['mode']}",
                status=409,
                details={
                    "collection": name,
                    "existing_mode": existing.mode,
                    "requested_mode": metadata["mode"],
                },
            )
        collection_created = False

    with db.read() as conn:
        rows = conn.execute(
            "SELECT id, payload, deleted, rev FROM records WHERE collection = ?",
            (name,),
        ).fetchall()
    current_state: dict[str, dict[str, Any]] = {
        row["id"]: {
            "payload": row["payload"],
            "deleted": bool(row["deleted"]),
            "rev": int(row["rev"]),
        }
        for row in rows
    }

    created_count = 0
    updated_count = 0
    unchanged_count = 0
    for entry in entries:
        record_id = entry["id"]
        current = current_state.get(record_id)
        if (
            current is not None
            and not current["deleted"]
            and current["payload"] == entry["canonical"]
        ):
            unchanged_count += 1
            continue
        base_rev = current["rev"] if current is not None else 0
        if current is None:
            created_count += 1
        else:
            updated_count += 1
        result = admin_put_record(
            db,
            limits,
            name,
            record_id,
            base_rev=base_rev,
            payload=entry["payload"],
            mutation_id=f"import-{secrets.token_hex(12)}",
            actor=IMPORT_ACTOR,
        )
        current_state[record_id] = {
            "payload": entry["canonical"],
            "deleted": False,
            "rev": int(result["record"]["rev"]),
        }

    with db.read() as conn:
        final_collection = require_collection(conn, name)
    return {
        "collection": final_collection.to_dict(),
        "format": import_format,
        "source_collection": metadata,
        "created_collection": collection_created,
        "total": len(entries),
        "created": created_count,
        "updated": updated_count,
        "unchanged": unchanged_count,
    }
