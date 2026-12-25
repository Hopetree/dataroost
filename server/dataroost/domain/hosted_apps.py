"""Discovery and metadata loading for hosted single-HTML apps."""

from __future__ import annotations

import math
import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .collections import COLLECTION_NAME_RE
from .jsonutil import JsonValidationError, strict_loads, validate_tree
from .timeutil import format_iso

APP_NAME_RE = re.compile(COLLECTION_NAME_RE.pattern)
_METADATA_FILE = "app.json"
_MAX_HTML_METADATA_BYTES = 128 * 1024
_MAX_JSON_METADATA_BYTES = 64 * 1024
_MAX_TITLE_LENGTH = 120
_MAX_DESCRIPTION_LENGTH = 400
_MAX_CATEGORY_LENGTH = 32
_MAX_TAG_LENGTH = 24
_MAX_TAGS = 12
_MAX_ICON_LENGTH = 16
_MAX_BADGE_LENGTH = 16
_MAX_ERROR_LENGTH = 400
_DEFAULT_ORDER = 1000
_ACCENT_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _collapse(value: str) -> str:
    return " ".join(value.split())


def _fit(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: limit - 1].rstrip() + "…"


class _MetadataParser(HTMLParser):
    """Extract ``<title>`` and ``<meta name="description">`` from the head."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.description: str | None = None
        self._in_title = False
        self._finished = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._finished:
            return
        name = tag.lower()
        if name == "title":
            self._in_title = True
            return
        if name != "meta":
            return
        values = {key.lower(): value for key, value in attrs if key is not None}
        if (values.get("name") or "").strip().lower() != "description":
            return
        content = values.get("content")
        if content and self.description is None:
            self.description = content

    def handle_endtag(self, tag: str) -> None:
        if self._finished:
            return
        name = tag.lower()
        if name == "title":
            self._in_title = False
        elif name == "head":
            self._finished = True

    def handle_data(self, data: str) -> None:
        if self._in_title and not self._finished:
            self.title_parts.append(data)


def _read_html_metadata(index_path: Path) -> tuple[str, str]:
    try:
        with index_path.open("rb") as handle:
            chunk = handle.read(_MAX_HTML_METADATA_BYTES)
    except OSError:
        return "", ""
    parser = _MetadataParser()
    try:
        parser.feed(chunk.decode("utf-8", errors="replace"))
        parser.close()
    except Exception:  # pragma: no cover - HTMLParser is defensive
        return "", ""
    title = _fit(_collapse("".join(parser.title_parts)), _MAX_TITLE_LENGTH)
    description = _fit(_collapse(parser.description or ""), _MAX_DESCRIPTION_LENGTH)
    return title, description


def _parse_string_field(
    data: dict[str, Any],
    key: str,
    *,
    limit: int,
    errors: list[str],
) -> str | None:
    if key not in data:
        return None
    raw = data[key]
    if not isinstance(raw, str):
        errors.append(f"{key} 必须是字符串")
        return None
    value = _collapse(raw)
    if not value:
        return ""
    if len(value) > limit:
        errors.append(f"{key} 不能超过 {limit} 个字符")
        return None
    return value


def _parse_tags(data: dict[str, Any], errors: list[str]) -> list[str]:
    if "tags" not in data:
        return []
    raw = data["tags"]
    if not isinstance(raw, list):
        errors.append("tags 必须是字符串数组")
        return []
    tags: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            errors.append("tags 只能包含字符串")
            continue
        value = _collapse(item)
        if not value or value in seen:
            continue
        if len(value) > _MAX_TAG_LENGTH:
            errors.append(f"tags 单个标签不能超过 {_MAX_TAG_LENGTH} 个字符")
            continue
        if len(tags) >= _MAX_TAGS:
            errors.append(f"tags 最多 {_MAX_TAGS} 个")
            break
        seen.add(value)
        tags.append(value)
    return tags


def _parse_json_metadata(data: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    errors: list[str] = []
    parsed: dict[str, Any] = {}

    strings = (
        ("title", _MAX_TITLE_LENGTH),
        ("description", _MAX_DESCRIPTION_LENGTH),
        ("category", _MAX_CATEGORY_LENGTH),
        ("icon", _MAX_ICON_LENGTH),
        ("badge", _MAX_BADGE_LENGTH),
    )
    for key, limit in strings:
        value = _parse_string_field(data, key, limit=limit, errors=errors)
        if value is not None:
            parsed[key] = value

    if "tags" in data:
        parsed["tags"] = _parse_tags(data, errors)

    if "accent" in data:
        raw = data["accent"]
        if isinstance(raw, str):
            accent = raw.strip()
            if not accent or _ACCENT_RE.fullmatch(accent):
                parsed["accent"] = accent.lower()
            else:
                errors.append("accent 必须是 #RRGGBB 格式的颜色")
        else:
            errors.append("accent 必须是 #RRGGBB 格式的字符串")

    if "featured" in data:
        raw = data["featured"]
        if isinstance(raw, bool):
            parsed["featured"] = raw
        else:
            errors.append("featured 必须是布尔值")

    if "order" in data:
        raw = data["order"]
        if (
            isinstance(raw, bool)
            or not isinstance(raw, (int, float))
            or not math.isfinite(raw)
        ):
            errors.append("order 必须是有限数字")
        elif abs(raw) > 100000:
            errors.append("order 超出允许范围（±100000）")
        else:
            parsed["order"] = int(raw) if isinstance(raw, float) and raw.is_integer() else raw

    if not errors:
        return parsed, None
    message = "；".join(errors[:5])
    if len(errors) > 5:
        message += f"（另有 {len(errors) - 5} 个问题）"
    return parsed, _fit(message, _MAX_ERROR_LENGTH)


def _read_json_metadata(
    app_root: Path,
) -> tuple[dict[str, Any], str | None, float | None]:
    metadata_path = app_root / _METADATA_FILE
    try:
        resolved = metadata_path.resolve(strict=True)
    except FileNotFoundError:
        return {}, None, None
    except OSError:
        return {}, "无法读取 app.json", None
    if not _is_within(resolved, app_root):
        return {}, "app.json 不能指向应用目录之外", None
    if not resolved.is_file():
        return {}, None, None
    try:
        with resolved.open("rb") as handle:
            raw_bytes = handle.read(_MAX_JSON_METADATA_BYTES + 1)
        mtime = resolved.stat().st_mtime
    except OSError:
        return {}, "无法读取 app.json", None
    if len(raw_bytes) > _MAX_JSON_METADATA_BYTES:
        return {}, f"app.json 超过 {_MAX_JSON_METADATA_BYTES // 1024} KiB 上限", mtime
    try:
        text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return {}, "app.json 必须是 UTF-8 编码", mtime
    try:
        data = strict_loads(text)
        validate_tree(data, 8)
    except JsonValidationError as exc:
        return {}, f"app.json: {exc.message}", mtime
    if not isinstance(data, dict):
        return {}, "app.json 顶层必须是 JSON 对象", mtime
    parsed, error = _parse_json_metadata(data)
    return parsed, error, mtime


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def list_hosted_apps(apps_dir: Path) -> list[dict[str, Any]]:
    """List valid app directories under ``apps_dir`` that contain ``index.html``."""
    apps: list[dict[str, Any]] = []
    try:
        root = apps_dir.resolve(strict=True)
        entries = sorted(apps_dir.iterdir(), key=lambda entry: entry.name)
    except OSError:
        return apps
    if not root.is_dir():
        return apps

    for entry in entries:
        name = entry.name
        if name.startswith(".") or not APP_NAME_RE.fullmatch(name):
            continue
        try:
            if not entry.is_dir():
                continue
            app_root = entry.resolve(strict=True)
            if not app_root.is_dir() or not _is_within(app_root, root):
                continue
            index_path = (app_root / "index.html").resolve(strict=True)
            if not index_path.is_file() or not _is_within(index_path, app_root):
                continue
            index_mtime = index_path.stat().st_mtime
        except OSError:
            continue

        html_title, html_description = _read_html_metadata(index_path)
        metadata, metadata_error, metadata_mtime = _read_json_metadata(app_root)
        title = metadata.get("title") or html_title or name
        description = metadata.get("description") or html_description
        updated_mtime = max(index_mtime, metadata_mtime or 0.0)
        updated_at = format_iso(datetime.fromtimestamp(updated_mtime, UTC))
        apps.append(
            {
                "name": name,
                "title": title,
                "description": description,
                "category": metadata.get("category", ""),
                "tags": metadata.get("tags", []),
                "icon": metadata.get("icon", ""),
                "accent": metadata.get("accent", ""),
                "badge": metadata.get("badge", ""),
                "featured": metadata.get("featured", False),
                "order": metadata.get("order", _DEFAULT_ORDER),
                "url": f"/apps/{name}/",
                "updated_at": updated_at,
                "metadata_error": metadata_error,
            }
        )
    apps.sort(
        key=lambda app: (
            0 if app["featured"] else 1,
            app["order"],
            app["name"],
        )
    )
    return apps
