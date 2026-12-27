"""Consistent SQLite backups via ``sqlite3.Connection.backup()``.

Backup files live in ``<data_dir>/backups`` and follow a strict naming scheme::

    dataroost-YYYYMMDDTHHMMSSZ.db          regular (manual / admin / auto) backup
    dataroost-YYYYMMDDTHHMMSSZ-1.db        suffix when created within the same second
    pre-migrate-YYYYMMDDTHHMMSSZ.db        written before applying SQL migrations
    pre-restore-YYYYMMDDTHHMMSSZ.db        snapshot of the database before a restore

Only names matching this whitelist can be listed, downloaded or pruned.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sqlite3
import tempfile
import urllib.parse
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..domain.timeutil import format_iso
from .db import chmod_private_file, secure_mkdir

logger = logging.getLogger("dataroost.backups")

BACKUP_PREFIXES = ("dataroost", "pre-migrate", "pre-restore")
BACKUP_NAME_RE = re.compile(
    r"^(?P<prefix>dataroost|pre-migrate|pre-restore)-"
    r"(?P<stamp>\d{8}T\d{6}Z)(?:-(?P<seq>\d{1,4}))?\.db$"
)
REQUIRED_TABLES = {
    "meta",
    "collections",
    "records",
    "change_log",
    "record_versions",
    "clients",
    "mutations",
    "admin",
    "admin_sessions",
}


class BackupError(RuntimeError):
    """Raised when creating, validating or restoring a backup fails."""


@dataclass(frozen=True)
class BackupInfo:
    filename: str
    kind: str
    size: int
    created_at: str

    def to_dict(self) -> dict[str, object]:
        return {
            "filename": self.filename,
            "kind": self.kind,
            "size": self.size,
            "created_at": self.created_at,
        }


def _utc_stamp(now: datetime | None = None) -> str:
    dt = now or datetime.now(UTC)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def parse_backup_filename(filename: str) -> tuple[str, str, int] | None:
    """Return ``(prefix, stamp, seq)`` for a valid backup filename, else ``None``."""
    match = BACKUP_NAME_RE.match(filename)
    if not match:
        return None
    return match.group("prefix"), match.group("stamp"), int(match.group("seq") or 0)


def is_valid_backup_name(filename: str) -> bool:
    return parse_backup_filename(filename) is not None


def backup_sort_key(filename: str) -> tuple[str, int]:
    parsed = parse_backup_filename(filename)
    if parsed is None:
        return ("", 0)
    _, stamp, seq = parsed
    return (stamp, seq)


def create_backup(
    db_path: Path,
    backups_dir: Path,
    *,
    prefix: str = "dataroost",
    now: datetime | None = None,
) -> Path:
    """Create a consistent backup using SQLite's online backup API."""
    if prefix not in BACKUP_PREFIXES:
        raise BackupError(f"不支持的备份前缀: {prefix}")
    db_path = Path(db_path)
    backups_dir = Path(backups_dir)
    if not db_path.is_file():
        raise BackupError(f"数据库文件不存在: {db_path}")
    secure_mkdir(backups_dir)

    stamp = _utc_stamp(now)
    dest_path: Path | None = None
    for seq in range(0, 10000):
        suffix = "" if seq == 0 else f"-{seq}"
        candidate = backups_dir / f"{prefix}-{stamp}{suffix}.db"
        if not candidate.exists():
            dest_path = candidate
            break
    if dest_path is None:
        raise BackupError("同一秒内创建的备份过多，无法生成唯一文件名")

    source: sqlite3.Connection | None = None
    dest: sqlite3.Connection | None = None
    try:
        source = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None)
        source.execute("PRAGMA busy_timeout = 5000")
        dest = sqlite3.connect(str(dest_path), isolation_level=None)
        source.backup(dest)
        dest.execute("PRAGMA journal_mode = DELETE")
    except sqlite3.Error as exc:
        if dest is not None:
            dest.close()
            dest = None
        if source is not None:
            source.close()
            source = None
        try:
            if dest_path.exists():
                dest_path.unlink()
        except OSError as cleanup_exc:
            logger.warning(
                "清理失败的备份临时文件失败 path=%s error=%s", dest_path, cleanup_exc
            )
        raise BackupError(f"创建备份失败: {exc}") from exc
    finally:
        if dest is not None:
            dest.close()
        if source is not None:
            source.close()

    chmod_private_file(dest_path)
    return dest_path


def list_backups(backups_dir: Path) -> list[BackupInfo]:
    """List whitelisted backup files, newest first."""
    backups_dir = Path(backups_dir)
    if not backups_dir.is_dir():
        return []
    items: list[BackupInfo] = []
    with os.scandir(backups_dir) as entries:
        for entry in entries:
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
                parsed = parse_backup_filename(entry.name)
                if parsed is None:
                    continue
                stat = entry.stat(follow_symlinks=False)
            except OSError as exc:
                logger.warning("跳过无法读取的备份条目 path=%s error=%s", entry.path, exc)
                continue
            created = datetime.fromtimestamp(stat.st_mtime, UTC)
            items.append(
                BackupInfo(
                    filename=entry.name,
                    kind=parsed[0],
                    size=stat.st_size,
                    created_at=format_iso(created),
                )
            )
    items.sort(key=lambda item: (backup_sort_key(item.filename), item.filename), reverse=True)
    return items


def prune_backups(backups_dir: Path, keep: int) -> list[str]:
    """Keep the newest ``keep`` regular backups; safety backups are preserved."""
    if keep < 1:
        raise ValueError("keep must be >= 1")
    backups_dir = Path(backups_dir)
    if not backups_dir.is_dir():
        return []
    regular = [
        info.filename
        for info in list_backups(backups_dir)
        if info.kind == "dataroost"
    ]
    regular.sort(key=backup_sort_key)
    removed: list[str] = []
    if len(regular) <= keep:
        return removed
    for filename in regular[: len(regular) - keep]:
        try:
            (backups_dir / filename).unlink()
            removed.append(filename)
        except OSError as exc:
            logger.warning("清理旧备份失败 path=%s error=%s", backups_dir / filename, exc)
            continue
    return removed


def backup_file_info(backups_dir: Path, filename: str) -> BackupInfo | None:
    """Return metadata for a whitelisted backup file (no path traversal)."""
    if not is_valid_backup_name(filename) or "/" in filename or "\\" in filename:
        return None
    path = Path(backups_dir) / filename
    try:
        if path.is_symlink() or not path.is_file():
            return None
        stat = path.stat()
    except OSError:
        return None
    parsed = parse_backup_filename(filename)
    assert parsed is not None
    return BackupInfo(
        filename=filename,
        kind=parsed[0],
        size=stat.st_size,
        created_at=format_iso(datetime.fromtimestamp(stat.st_mtime, UTC)),
    )


def validate_backup_file(backup_path: Path, expected_schema_version: int) -> dict[str, object]:
    """Check that a file is a readable dataroost SQLite backup of a compatible schema."""
    backup_path = Path(backup_path).expanduser()
    if not backup_path.exists():
        raise BackupError(f"备份文件不存在: {backup_path}")
    if not backup_path.is_file():
        raise BackupError(f"备份路径不是文件: {backup_path}")
    uri = "file:" + urllib.parse.quote(str(backup_path.resolve())) + "?mode=ro"
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        if integrity is None or str(integrity[0]).lower() != "ok":
            raise BackupError(f"备份文件完整性检查失败: {integrity[0] if integrity else 'unknown'}")
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version != expected_schema_version:
            raise BackupError(
                f"备份文件 schema 版本 {version} 与当前程序要求的版本 {expected_schema_version} 不一致"
            )
        tables = {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
        missing = sorted(REQUIRED_TABLES - tables)
        if missing:
            raise BackupError(f"备份文件缺少数据表: {', '.join(missing)}")
    except sqlite3.Error as exc:
        raise BackupError(f"备份文件无法读取或不是合法的 SQLite 数据库: {exc}") from exc
    finally:
        if conn is not None:
            conn.close()
    return {"schema_version": version, "size": backup_path.stat().st_size}


def restore_database(
    db_path: Path,
    backup_path: Path,
    backups_dir: Path,
    *,
    expected_schema_version: int,
) -> dict[str, str | None]:
    """Restore ``backup_path`` over ``db_path`` after snapshotting the current DB.

    The caller must ensure the service is stopped.  WAL/SHM sidecar files are
    removed so SQLite cannot replay stale frames on top of the restored file.
    """
    db_path = Path(db_path)
    backups_dir = Path(backups_dir)
    validate_backup_file(backup_path, expected_schema_version)
    secure_mkdir(db_path.parent)
    secure_mkdir(backups_dir)

    safety_backup: Path | None = None
    if db_path.exists() and db_path.stat().st_size > 0:
        safety_backup = create_backup(db_path, backups_dir, prefix="pre-restore")

    tmp_name: str | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix=".restore-", suffix=".db", dir=str(db_path.parent))
        os.close(fd)
        shutil.copyfile(backup_path, tmp_name)
        chmod_private_file(Path(tmp_name))
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(db_path) + suffix)
            if sidecar.exists():
                sidecar.unlink()
        os.replace(tmp_name, db_path)
        tmp_name = None
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(db_path) + suffix)
            if sidecar.exists():
                sidecar.unlink()
        chmod_private_file(db_path)
    except OSError as exc:
        raise BackupError(f"恢复数据库失败: {exc}") from exc
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError as exc:
                logger.warning("清理恢复临时文件失败 path=%s error=%s", tmp_name, exc)

    return {
        "restored_from": str(Path(backup_path).expanduser()),
        "safety_backup": str(safety_backup) if safety_backup else None,
        "database": str(db_path),
    }
