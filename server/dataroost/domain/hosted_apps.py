"""Discovery of hosted single-HTML apps for the admin console."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from .collections import COLLECTION_NAME_RE
from .timeutil import format_iso

APP_NAME_RE = re.compile(COLLECTION_NAME_RE.pattern)
_MAX_METADATA_BYTES = 128 * 1024
_MAX_TITLE_LENGTH = 200
_MAX_DESCRIPTION_LENGTH = 300


def _normalize_text(value: str | None, *, limit: int) -> str:
    if not value:
        return ""
    collapsed = " ".join(value.split())
    if len(collapsed) > limit:
        return collapsed[: limit - 1].rstrip() + "…"
    return collapsed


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


def _read_metadata(index_path: Path) -> tuple[str, str]:
    try:
        with index_path.open("rb") as handle:
            chunk = handle.read(_MAX_METADATA_BYTES)
    except OSError:
        return "", ""
    parser = _MetadataParser()
    try:
        parser.feed(chunk.decode("utf-8", errors="replace"))
        parser.close()
    except Exception:  # pragma: no cover - HTMLParser is defensive
        return "", ""
    title = _normalize_text("".join(parser.title_parts), limit=_MAX_TITLE_LENGTH)
    description = _normalize_text(parser.description, limit=_MAX_DESCRIPTION_LENGTH)
    return title, description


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
            stat = index_path.stat()
        except OSError:
            continue
        title, description = _read_metadata(index_path)
        updated_at = format_iso(datetime.fromtimestamp(stat.st_mtime, UTC))
        apps.append(
            {
                "name": name,
                "title": title or name,
                "description": description,
                "url": f"/apps/{name}/",
                "updated_at": updated_at,
            }
        )
    return apps
