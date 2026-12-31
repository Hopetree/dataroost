"""Discovery and metadata loading for hosted single-HTML apps."""

from __future__ import annotations

import io
import json
import logging
import math
import os
import re
import secrets
import shutil
import stat
import tempfile
import zipfile
import zlib
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .collections import COLLECTION_NAME_RE
from .errors import DomainError, bad_request, not_found
from .jsonutil import JsonValidationError, strict_loads, validate_tree
from .timeutil import format_iso

logger = logging.getLogger("dataroost.hosted_apps")

APP_NAME_RE = re.compile(COLLECTION_NAME_RE.pattern)
_MAX_APP_ZIP_ENTRIES = 2000
_MAX_APP_FILES = 1000
_MAX_APP_FILE_BYTES = 64 * 1024 * 1024
_MAX_APP_TOTAL_BYTES = 128 * 1024 * 1024
_ALLOWED_APP_EXTENSIONS = frozenset(
    {
        ".html",
        ".htm",
        ".css",
        ".js",
        ".mjs",
        ".json",
        ".webmanifest",
        ".txt",
        ".xml",
        ".map",
        ".svg",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".avif",
        ".ico",
        ".bmp",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
    }
)
_IGNORED_ZIP_BASENAMES = frozenset({".DS_Store", "Thumbs.db"})
_UPLOAD_TEMP_PREFIX = ".upload-"
_REPLACE_BACKUP_PREFIX = ".replace-"
_REPLACE_BACKUP_RE = re.compile(r"^\.replace-([0-9a-f]{12})-(.+)$")
_METADATA_FILE = "app.json"
_KNOWN_METADATA_FIELDS = frozenset(
    {"title", "description", "category", "tags", "icon", "accent", "badge", "featured", "order"}
)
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


def _resolve_app_entry(apps_dir: Path, name: str) -> tuple[Path, Path, Path] | None:
    """Return ``(apps_root, app_root, index_path)`` for a valid hosted app."""
    if not name or name.startswith(".") or not APP_NAME_RE.fullmatch(name):
        return None
    try:
        root = apps_dir.resolve(strict=True)
        if not root.is_dir():
            return None
        entry = apps_dir / name
        if not entry.is_dir():
            return None
        app_root = entry.resolve(strict=True)
        if not app_root.is_dir() or not _is_within(app_root, root):
            return None
        index_path = (app_root / "index.html").resolve(strict=True)
        if not index_path.is_file() or not _is_within(index_path, app_root):
            return None
        return root, app_root, index_path
    except OSError:
        return None


def _describe_app(name: str, app_root: Path, index_path: Path) -> dict[str, Any]:
    html_title, html_description = _read_html_metadata(index_path)
    metadata, metadata_error, metadata_mtime = _read_json_metadata(app_root)
    index_mtime = index_path.stat().st_mtime
    updated_mtime = max(index_mtime, metadata_mtime or 0.0)
    updated_at = format_iso(datetime.fromtimestamp(updated_mtime, UTC))
    return {
        "name": name,
        "title": metadata.get("title") or html_title or name,
        "description": metadata.get("description") or html_description,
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


def _sort_key(app: dict[str, Any]) -> tuple[int, float, str]:
    return (
        0 if app["featured"] else 1,
        float(app["order"]),
        str(app["name"]),
    )


def list_hosted_apps(apps_dir: Path) -> list[dict[str, Any]]:
    """List valid app directories under ``apps_dir`` that contain ``index.html``."""
    apps: list[dict[str, Any]] = []
    try:
        entries = sorted(apps_dir.iterdir(), key=lambda entry: entry.name)
    except OSError as exc:
        logger.warning("扫描托管应用目录失败 apps_dir=%s error=%s", apps_dir, exc)
        return apps

    for entry in entries:
        name = entry.name
        resolved = _resolve_app_entry(apps_dir, name)
        if resolved is None:
            continue
        _root, app_root, index_path = resolved
        try:
            apps.append(_describe_app(name, app_root, index_path))
        except OSError as exc:
            logger.warning("读取托管应用失败 app=%s error=%s", name, exc)
            continue
    apps.sort(key=_sort_key)
    return apps


def _read_existing_unknown_fields(app_root: Path) -> dict[str, Any]:
    metadata_path = app_root / _METADATA_FILE
    try:
        if metadata_path.is_symlink():
            return {}
        resolved = metadata_path.resolve(strict=True)
        if not resolved.is_file() or not _is_within(resolved, app_root):
            return {}
        with resolved.open("rb") as handle:
            raw_bytes = handle.read(_MAX_JSON_METADATA_BYTES + 1)
        if len(raw_bytes) > _MAX_JSON_METADATA_BYTES:
            return {}
        data = strict_loads(raw_bytes.decode("utf-8"))
        validate_tree(data, 8)
    except (OSError, UnicodeDecodeError, JsonValidationError) as exc:
        logger.warning(
            "读取已有 app.json 扩展字段失败 app=%s error=%s",
            app_root.name,
            exc,
        )
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: value for key, value in data.items() if key not in _KNOWN_METADATA_FIELDS}


def _clean_metadata_for_file(parsed: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key in ("title", "description", "category"):
        value = parsed.get(key)
        if value:
            cleaned[key] = value
    tags = parsed.get("tags")
    if tags:
        cleaned["tags"] = tags
    for key in ("icon", "accent", "badge"):
        value = parsed.get(key)
        if value:
            cleaned[key] = value
    if parsed.get("featured") is True:
        cleaned["featured"] = True
    order = parsed.get("order", _DEFAULT_ORDER)
    if order != _DEFAULT_ORDER:
        cleaned["order"] = order
    return cleaned


def validate_app_name(value: Any) -> str:
    if not isinstance(value, str) or not APP_NAME_RE.fullmatch(value):
        raise bad_request(
            "应用目录名必须匹配 ^[a-z0-9][a-z0-9._-]{0,63}$（仅小写字母、数字、点、下划线和连字符）",
            field="name",
        )
    return value


def _validate_upload_filename(value: Any) -> str:
    if not isinstance(value, str) or not value:
        raise bad_request("filename 必须是非空文件名", field="filename")
    if len(value) > 255:
        raise bad_request("filename 不能超过 255 个字符", field="filename")
    if "/" in value or "\\" in value or "\x00" in value:
        raise bad_request("filename 不能包含路径分隔符或 NUL 字符", field="filename")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise bad_request("filename 不能包含控制字符", field="filename")
    if value in (".", ".."):
        raise bad_request("filename 非法", field="filename")
    if not value.lower().endswith((".html", ".htm", ".zip")):
        raise bad_request("仅支持上传 .html/.htm 单页面或 .zip 应用包", field="filename")
    return value


def _validate_index_html(root: Path) -> None:
    index_path = root / "index.html"
    if not index_path.is_file() or index_path.is_symlink():
        raise bad_request("应用根目录缺少有效的 index.html", field="file")
    raw = index_path.read_bytes()
    if not raw:
        raise bad_request("index.html 不能为空", field="file")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise bad_request("index.html 必须是 UTF-8 编码", field="file") from exc
    if "\x00" in text:
        raise bad_request("index.html 不能包含 NUL 字节", field="file")
    if not text.strip():
        raise bad_request("index.html 不能为空", field="file")


def _write_single_html(root: Path, data: bytes) -> None:
    if not data:
        raise bad_request("上传文件不能为空", field="file")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise bad_request("HTML 文件必须是 UTF-8 编码", field="file") from exc
    if "\x00" in text:
        raise bad_request("HTML 文件不能包含 NUL 字节", field="file")
    if not text.strip():
        raise bad_request("HTML 文件内容不能为空", field="file")
    target = root / "index.html"
    target.write_bytes(data)
    os.chmod(target, 0o600)


def _zip_member_parts(raw_name: str) -> tuple[str, ...]:
    if not raw_name or "\x00" in raw_name or "\\" in raw_name:
        raise bad_request("ZIP 包含非法路径", field="file")
    if raw_name.startswith("/") or (len(raw_name) >= 2 and raw_name[1] == ":"):
        raise bad_request("ZIP 不能包含绝对路径", field="file")
    trimmed = raw_name[:-1] if raw_name.endswith("/") else raw_name
    parts = tuple(trimmed.split("/"))
    if not parts or any(part in ("", ".", "..") for part in parts):
        raise bad_request("ZIP 路径不能包含空段、. 或 ..", field="file")
    if any(ord(ch) < 32 or ord(ch) == 127 for part in parts for ch in part):
        raise bad_request("ZIP 路径不能包含控制字符", field="file")
    return parts


def _is_ignored_zip_path(parts: tuple[str, ...]) -> bool:
    return parts[0] == "__MACOSX" or parts[-1] in _IGNORED_ZIP_BASENAMES


def _extract_zip_package(root: Path, data: bytes) -> None:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise bad_request("上传的 ZIP 文件损坏或不是有效的 ZIP 包", field="file") from exc

    with archive:
        infos = archive.infolist()
        if len(infos) > _MAX_APP_ZIP_ENTRIES:
            raise bad_request(
                f"ZIP 条目数量不能超过 {_MAX_APP_ZIP_ENTRIES} 个", field="file"
            )
        files: list[tuple[tuple[str, ...], zipfile.ZipInfo]] = []
        total_declared = 0
        for info in infos:
            raw_name = info.filename
            parts = _zip_member_parts(raw_name)
            if _is_ignored_zip_path(parts):
                continue
            is_dir = raw_name.endswith("/") or info.is_dir()
            if any(part.startswith(".") for part in parts):
                raise bad_request("ZIP 不能包含隐藏文件或目录", field="file")
            file_type = stat.S_IFMT(info.external_attr >> 16)
            if file_type == stat.S_IFLNK:
                raise bad_request("ZIP 不能包含符号链接", field="file")
            if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise bad_request("ZIP 只能包含普通文件和目录", field="file")
            if info.flag_bits & 0x1:
                raise bad_request("ZIP 不能包含加密条目", field="file")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise bad_request("ZIP 仅支持 STORED/DEFLATED 压缩方式", field="file")
            if is_dir:
                continue
            extension = Path(parts[-1]).suffix.lower()
            if extension not in _ALLOWED_APP_EXTENSIONS:
                raise bad_request(f"ZIP 包含不支持的文件类型: {raw_name}", field="file")
            file_size = int(info.file_size)
            if file_size < 0 or file_size > _MAX_APP_FILE_BYTES:
                raise bad_request(
                    f"ZIP 中单个文件超过 {_MAX_APP_FILE_BYTES // (1024 * 1024)} MiB 上限: {raw_name}",
                    field="file",
                )
            total_declared += file_size
            if total_declared > _MAX_APP_TOTAL_BYTES:
                raise bad_request(
                    f"ZIP 解压后总大小不能超过 {_MAX_APP_TOTAL_BYTES // (1024 * 1024)} MiB",
                    field="file",
                )
            files.append((parts, info))

        if not files:
            raise bad_request("ZIP 包不能为空", field="file")
        if len(files) > _MAX_APP_FILES:
            raise bad_request(f"ZIP 最多包含 {_MAX_APP_FILES} 个文件", field="file")

        if any(parts == ("index.html",) for parts, _ in files):
            selected = files
        else:
            top_levels = {parts[0] for parts, _ in files}
            if len(top_levels) != 1:
                raise bad_request(
                    "ZIP 必须在根目录包含 index.html，或只包含一个顶层目录且其中包含 index.html",
                    field="file",
                )
            selected = []
            for parts, info in files:
                if len(parts) < 2:
                    raise bad_request("ZIP 顶层目录内缺少 index.html", field="file")
                selected.append((parts[1:], info))
            if not any(parts == ("index.html",) for parts, _ in selected):
                raise bad_request("ZIP 顶层目录内缺少 index.html", field="file")

        folded_paths: dict[str, str] = {}
        for parts, _info in selected:
            rel_name = "/".join(parts)
            folded = rel_name.casefold()
            if folded in folded_paths:
                raise bad_request(f"ZIP 包含重复路径（忽略大小写）: {rel_name}", field="file")
            folded_paths[folded] = rel_name
        for folded in folded_paths:
            parts = folded.split("/")
            for index in range(1, len(parts)):
                if "/".join(parts[:index]) in folded_paths:
                    raise bad_request("ZIP 路径存在文件与目录冲突", field="file")

        written_total = 0
        try:
            for parts, info in selected:
                target = root.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                file_written = 0
                with archive.open(info, "r") as source, target.open("wb") as handle:
                    while True:
                        chunk = source.read(64 * 1024)
                        if not chunk:
                            break
                        file_written += len(chunk)
                        written_total += len(chunk)
                        if file_written > _MAX_APP_FILE_BYTES:
                            raise bad_request(
                                f"ZIP 中单个文件超过 {_MAX_APP_FILE_BYTES // (1024 * 1024)} MiB 上限: {info.filename}",
                                field="file",
                            )
                        if written_total > _MAX_APP_TOTAL_BYTES:
                            raise bad_request(
                                f"ZIP 解压后总大小不能超过 {_MAX_APP_TOTAL_BYTES // (1024 * 1024)} MiB",
                                field="file",
                            )
                        handle.write(chunk)
                os.chmod(target, 0o600)
        except (
            zipfile.BadZipFile,
            zipfile.LargeZipFile,
            RuntimeError,
            OSError,
            EOFError,
            ValueError,
            zlib.error,
        ) as exc:
            raise bad_request(f"ZIP 解压失败: {exc}", field="file") from exc


def cleanup_stale_upload_dirs(apps_dir: Path) -> int:
    """Remove leftover upload temp dirs and recover interrupted replacements."""
    root = Path(apps_dir)
    if not root.is_dir():
        return 0
    removed = 0
    try:
        entries = list(root.iterdir())
    except OSError as exc:
        logger.warning("扫描遗留上传临时目录失败 apps_dir=%s error=%s", root, exc)
        return 0
    for entry in entries:
        if entry.name.startswith(_UPLOAD_TEMP_PREFIX):
            try:
                if entry.is_symlink() or not entry.is_dir():
                    continue
                shutil.rmtree(entry)
                removed += 1
            except OSError as exc:
                logger.warning("清理遗留上传临时目录失败 path=%s error=%s", entry, exc)
                continue
        elif entry.name.startswith(_REPLACE_BACKUP_PREFIX):
            match = _REPLACE_BACKUP_RE.match(entry.name)
            if match is None:
                continue
            app_name = match.group(2)
            if not APP_NAME_RE.fullmatch(app_name):
                continue
            try:
                if entry.is_symlink() or not entry.is_dir():
                    continue
                target = root / app_name
                if target.exists() or target.is_symlink():
                    shutil.rmtree(entry)
                else:
                    os.rename(entry, target)
                    logger.warning("恢复上次被中断替换的应用目录 app=%s", app_name)
                removed += 1
            except OSError as exc:
                logger.warning("处理遗留应用替换备份失败 path=%s error=%s", entry, exc)
                continue
    return removed


def _create_upload_temp_dir(apps_root: Path) -> Path:
    try:
        return Path(tempfile.mkdtemp(prefix=_UPLOAD_TEMP_PREFIX, dir=str(apps_root)))
    except OSError as exc:
        raise DomainError("internal_error", f"无法创建上传临时目录: {exc}", status=500) from exc


def _cleanup_temp_dir(temp_dir: Path | None) -> None:
    if temp_dir is None:
        return
    try:
        shutil.rmtree(temp_dir)
    except OSError as exc:
        logger.warning("清理上传临时目录失败 path=%s error=%s", temp_dir, exc)


def _populate_upload_dir(temp_dir: Path, upload_name: str, payload: bytes) -> None:
    if upload_name.lower().endswith((".html", ".htm")):
        _write_single_html(temp_dir, payload)
    else:
        _extract_zip_package(temp_dir, payload)
    _validate_index_html(temp_dir)
    _metadata, metadata_error, _mtime = _read_json_metadata(temp_dir)
    if metadata_error is not None:
        raise bad_request(f"app.json 不合规：{metadata_error}", field="file")
    os.chmod(temp_dir, 0o700)


def _remove_upload_metadata(temp_dir: Path) -> None:
    path = temp_dir / _METADATA_FILE
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _existing_metadata_file(app_root: Path) -> Path | None:
    metadata_path = app_root / _METADATA_FILE
    try:
        if metadata_path.is_symlink():
            return None
        resolved = metadata_path.resolve(strict=True)
        if not resolved.is_file() or not _is_within(resolved, app_root):
            return None
        return resolved
    except OSError:
        return None


def _preserve_metadata(temp_dir: Path, existing_metadata: Path) -> None:
    _remove_upload_metadata(temp_dir)
    destination = temp_dir / _METADATA_FILE
    try:
        shutil.copyfile(existing_metadata, destination)
        os.chmod(destination, 0o600)
    except OSError as exc:
        raise DomainError("internal_error", f"无法保留现有 app.json: {exc}", status=500) from exc


def create_hosted_app(
    apps_dir: Path,
    name: Any,
    filename: Any,
    data: bytes,
) -> dict[str, Any]:
    """Create a hosted app from a single HTML file or a compliant ZIP package."""
    app_name = validate_app_name(name)
    upload_name = _validate_upload_filename(filename)
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise bad_request("上传文件不能为空", field="file")
    payload = bytes(data)
    apps_root = Path(apps_dir)
    apps_root.mkdir(parents=True, exist_ok=True)
    target = apps_root / app_name
    if target.exists() or target.is_symlink():
        raise DomainError(
            "app_exists", f"应用 {app_name} 已存在", status=409, details={"name": app_name}
        )

    temp_dir: Path | None = _create_upload_temp_dir(apps_root)
    try:
        _populate_upload_dir(temp_dir, upload_name, payload)
        if target.exists() or target.is_symlink():
            raise DomainError(
                "app_exists", f"应用 {app_name} 已存在", status=409, details={"name": app_name}
            )
        try:
            os.rename(temp_dir, target)
        except FileExistsError as exc:
            raise DomainError(
                "app_exists", f"应用 {app_name} 已存在", status=409, details={"name": app_name}
            ) from exc
        except OSError as exc:
            raise DomainError(
                "internal_error", f"无法保存应用: {exc}", status=500
            ) from exc
        temp_dir = None
    finally:
        _cleanup_temp_dir(temp_dir)

    resolved = _resolve_app_entry(apps_root, app_name)
    if resolved is None:  # pragma: no cover - defensive
        raise DomainError("internal_error", "应用创建后无法加载", status=500)
    _root, app_root, index_path = resolved
    return _describe_app(app_name, app_root, index_path)


def update_hosted_app(
    apps_dir: Path,
    name: str,
    filename: Any,
    data: bytes,
    *,
    overwrite_metadata: bool = False,
) -> dict[str, Any]:
    """Replace an existing hosted app's files from a new HTML or ZIP package."""
    upload_name = _validate_upload_filename(filename)
    if not isinstance(data, (bytes, bytearray)) or not data:
        raise bad_request("上传文件不能为空", field="file")
    payload = bytes(data)
    apps_root = Path(apps_dir)
    resolved = _resolve_app_entry(apps_root, name)
    if resolved is None:
        raise not_found("应用不存在")
    root, app_root, _index_path = resolved
    target = root / name
    if target.is_symlink() or not target.is_dir() or target.resolve() != app_root:
        raise not_found("应用不存在")
    existing_metadata = _existing_metadata_file(app_root)

    temp_dir: Path | None = _create_upload_temp_dir(root)
    try:
        _populate_upload_dir(temp_dir, upload_name, payload)
        if not overwrite_metadata and existing_metadata is not None:
            _preserve_metadata(temp_dir, existing_metadata)
        if target.is_symlink() or not target.is_dir():
            raise not_found("应用不存在")
        backup_dir = root / f"{_REPLACE_BACKUP_PREFIX}{secrets.token_hex(6)}-{name}"
        try:
            os.rename(target, backup_dir)
        except FileNotFoundError as exc:
            raise not_found("应用不存在") from exc
        except OSError as exc:
            raise DomainError(
                "internal_error", f"无法备份现有应用: {exc}", status=500
            ) from exc
        try:
            os.rename(temp_dir, target)
        except OSError as exc:
            try:
                os.rename(backup_dir, target)
            except OSError:
                logger.exception(
                    "恢复被替换应用目录失败 backup=%s target=%s", backup_dir, target
                )
            raise DomainError(
                "internal_error", f"无法保存应用: {exc}", status=500
            ) from exc
        temp_dir = None
        try:
            shutil.rmtree(backup_dir)
        except OSError as exc:
            logger.warning("清理被替换应用旧目录失败 path=%s error=%s", backup_dir, exc)
    finally:
        _cleanup_temp_dir(temp_dir)

    resolved_after = _resolve_app_entry(root, name)
    if resolved_after is None:  # pragma: no cover - defensive
        raise DomainError("internal_error", "应用更新后无法加载", status=500)
    _root, app_root_after, index_after = resolved_after
    return _describe_app(name, app_root_after, index_after)


def delete_hosted_app(apps_dir: Path, name: str) -> None:
    """Permanently delete one valid hosted app directory."""
    resolved = _resolve_app_entry(apps_dir, name)
    if resolved is None:
        raise not_found("应用不存在")
    root, app_root, _index_path = resolved
    entry = Path(apps_dir) / name
    if entry.is_symlink() or not entry.is_dir() or app_root != entry.resolve():
        raise not_found("应用不存在")
    try:
        shutil.rmtree(app_root)
    except OSError as exc:
        raise DomainError("internal_error", f"无法删除应用: {exc}", status=500) from exc


def rename_hosted_app(apps_dir: Path, name: str, new_name: Any) -> dict[str, Any]:
    """Atomically rename a valid hosted app directory within ``apps_dir``."""
    resolved = _resolve_app_entry(apps_dir, name)
    if resolved is None:
        raise not_found("应用不存在")
    root, app_root, _index_path = resolved
    entry = Path(apps_dir) / name
    if entry.is_symlink() or not entry.is_dir() or app_root != entry.resolve():
        raise not_found("应用不存在")
    target_name = validate_app_name(new_name)
    if target_name == name:
        return _describe_app(name, app_root, _index_path)
    target = root / target_name
    if target.exists() or target.is_symlink():
        raise DomainError(
            "app_exists",
            f"应用 {target_name} 已存在",
            status=409,
            details={"name": target_name},
        )
    try:
        os.rename(app_root, target)
    except FileExistsError as exc:
        raise DomainError(
            "app_exists",
            f"应用 {target_name} 已存在",
            status=409,
            details={"name": target_name},
        ) from exc
    except OSError as exc:
        raise DomainError("internal_error", f"无法重命名应用: {exc}", status=500) from exc
    resolved_after = _resolve_app_entry(root, target_name)
    if resolved_after is None:  # pragma: no cover - defensive
        raise DomainError("internal_error", "应用重命名后无法加载", status=500)
    _root, app_root_after, index_after = resolved_after
    return _describe_app(target_name, app_root_after, index_after)


def save_hosted_app_metadata(apps_dir: Path, name: str, payload: Any) -> dict[str, Any]:
    """Validate and atomically write ``apps/<name>/app.json`` for one app."""
    if not isinstance(payload, dict):
        raise bad_request("元数据必须是 JSON 对象")
    parsed, error = _parse_json_metadata(payload)
    if error is not None:
        raise bad_request(f"元数据校验失败：{error}", field="metadata")

    resolved = _resolve_app_entry(apps_dir, name)
    if resolved is None:
        raise not_found("应用不存在")
    _root, app_root, index_path = resolved

    metadata_path = app_root / _METADATA_FILE
    if metadata_path.is_symlink():
        raise bad_request("app.json 不能是符号链接", field="metadata")
    unknown_fields = _read_existing_unknown_fields(app_root)
    document: dict[str, Any] = {**_clean_metadata_for_file(parsed), **unknown_fields}
    text = json.dumps(document, ensure_ascii=False, indent=2) + "\n"

    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=app_root,
            prefix=".app.json.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_name = handle.name
            handle.write(text)
        os.replace(temp_name, metadata_path)
        temp_name = None
    except OSError as exc:
        raise bad_request(f"无法写入 app.json: {exc}", field="metadata") from exc
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError as exc:
                logger.warning("清理 app.json 临时文件失败 path=%s error=%s", temp_name, exc)

    return _describe_app(name, app_root, index_path)
