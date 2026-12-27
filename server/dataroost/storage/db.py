"""SQLite connection management, WAL setup and SQL migrations."""

from __future__ import annotations

import logging
import os
import re
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..domain.timeutil import now_iso

logger = logging.getLogger("dataroost.storage")

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
MIGRATION_FILE_RE = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


class DatabaseError(RuntimeError):
    """Base class for storage-level failures."""


class MigrationError(DatabaseError):
    """Raised when applying a SQL migration fails."""


class SchemaError(DatabaseError):
    """Raised when the database schema is newer or incompatible."""


def list_migrations() -> list[tuple[int, Path]]:
    """Return ``(version, path)`` pairs sorted by version."""
    migrations: list[tuple[int, Path]] = []
    if not MIGRATIONS_DIR.is_dir():
        raise MigrationError(f"迁移目录不存在: {MIGRATIONS_DIR}")
    for entry in sorted(MIGRATIONS_DIR.iterdir()):
        if not entry.is_file():
            continue
        match = MIGRATION_FILE_RE.match(entry.name)
        if not match:
            continue
        migrations.append((int(match.group(1)), entry))
    if not migrations:
        raise MigrationError("未找到任何 SQL 迁移文件")
    versions = [version for version, _ in migrations]
    if versions != sorted(set(versions)):
        raise MigrationError("SQL 迁移版本号存在重复或乱序")
    return migrations


def latest_schema_version() -> int:
    return list_migrations()[-1][0]


def secure_mkdir(path: Path) -> None:
    """Create a directory (and parents) and tighten the leaf to ``0700``."""
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path, 0o700)
    except OSError as exc:
        logger.warning("无法设置目录权限 path=%s error=%s", path, exc)


def chmod_private_file(path: Path) -> None:
    try:
        os.chmod(path, 0o600)
    except OSError as exc:
        logger.warning("无法设置文件权限 path=%s error=%s", path, exc)


def ensure_data_dirs(data_dir: Path, backups_dir: Path, apps_dir: Path, logs_dir: Path) -> None:
    secure_mkdir(data_dir)
    secure_mkdir(backups_dir)
    secure_mkdir(apps_dir)
    secure_mkdir(logs_dir)


def _open_raw(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), timeout=5.0, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def split_sql_statements(script: str) -> list[str]:
    """Split a SQL script into complete statements without ``executescript``.

    ``Connection.executescript`` implicitly commits before running, which would
    break transactional migrations.  We therefore split on complete statements
    ourselves and execute them one by one inside an explicit transaction.
    """
    statements: list[str] = []
    buffer: list[str] = []
    for line in script.splitlines(keepends=True):
        stripped = line.strip()
        if not buffer and (not stripped or stripped.startswith("--")):
            continue
        buffer.append(line)
        candidate = "".join(buffer)
        if sqlite3.complete_statement(candidate):
            stmt = candidate.strip()
            if stmt and stmt != ";":
                statements.append(stmt)
            buffer = []
    leftover = "".join(buffer).strip()
    if leftover:
        raise MigrationError(f"SQL 迁移文件包含不完整语句: {leftover[:80]!r}")
    return statements


def get_user_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("PRAGMA user_version").fetchone()
    return int(row[0]) if row is not None else 0


def init_database(db_path: Path, backups_dir: Path) -> dict[str, int]:
    """Create or migrate the database.

    When an existing non-empty database needs a migration, a ``pre-migrate``
    backup is written first.  Safe to call repeatedly (idempotent).
    """
    db_path = Path(db_path)
    backups_dir = Path(backups_dir)
    secure_mkdir(db_path.parent)
    secure_mkdir(backups_dir)

    existed_nonempty = db_path.exists() and db_path.stat().st_size > 0
    migrations = list_migrations()
    latest = migrations[-1][0]

    try:
        conn = _open_raw(db_path)
    except sqlite3.Error as exc:
        raise DatabaseError(f"无法打开数据库 {db_path}: {exc}") from exc

    try:
        current = get_user_version(conn)
        if current > latest:
            raise SchemaError(
                f"数据库 schema 版本 {current} 高于当前程序支持的版本 {latest}，请升级 DataRoost"
            )
        applied = 0
        if current < latest:
            if existed_nonempty and current > 0:
                # Imported lazily to avoid a module import cycle.
                from .backups import create_backup

                pre_migrate_backup = create_backup(
                    db_path, backups_dir, prefix="pre-migrate"
                )
                logger.info("迁移前已创建备份: %s", pre_migrate_backup.name)
            for version, path in migrations:
                if version <= current:
                    continue
                if version != current + 1:
                    raise MigrationError(
                        f"迁移文件必须按连续版本号编号：缺少 {current + 1:04d}（遇到 {version:04d}）"
                    )
                statements = split_sql_statements(path.read_text(encoding="utf-8"))
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    for statement in statements:
                        conn.execute(statement)
                    conn.execute(f"PRAGMA user_version = {int(version)}")
                    conn.execute("COMMIT")
                except sqlite3.Error as exc:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise MigrationError(f"应用迁移 {path.name} 失败: {exc}") from exc
                logger.info("已应用数据库迁移: version=%04d file=%s", version, path.name)
                current = version
                applied += 1

        mode = conn.execute("PRAGMA journal_mode = WAL").fetchone()
        if mode is None or str(mode[0]).lower() != "wal":
            raise DatabaseError(f"无法将数据库切换为 WAL 模式（当前: {mode[0] if mode else 'unknown'}）")

        try:
            conn.execute("BEGIN IMMEDIATE")
            defaults = {
                "last_seq": "0",
                "tombstone_watermark": "0",
                "instance_id": secrets.token_hex(16),
                "initialized_at": now_iso(),
            }
            for key, value in defaults.items():
                conn.execute("INSERT OR IGNORE INTO meta(key, value) VALUES (?, ?)", (key, value))
            conn.execute("COMMIT")
        except sqlite3.Error as exc:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise DatabaseError(f"初始化元数据失败: {exc}") from exc
    finally:
        conn.close()

    chmod_private_file(db_path)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(db_path) + suffix)
        if sidecar.exists():
            chmod_private_file(sidecar)
    return {"previous_version": current - applied, "schema_version": latest, "applied": applied}


class Database:
    """Short-lived connections with explicit transactions.

    Reads use autocommit connections; writes use ``BEGIN IMMEDIATE`` so that
    concurrent writers serialize on SQLite's write lock and fail fast with the
    configured busy timeout rather than interleaving.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = _open_raw(self.path)
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = _open_raw(self.path)
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        conn = _open_raw(self.path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            else:
                if conn.in_transaction:
                    conn.execute("COMMIT")
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# meta helpers
# ---------------------------------------------------------------------------


def get_meta(conn: sqlite3.Connection, key: str, default: str | None = None) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row is not None else default


def get_meta_int(conn: sqlite3.Connection, key: str, default: int = 0) -> int:
    raw = get_meta(conn, key)
    if raw is None:
        return default
    try:
        return int(raw)
    except (TypeError, ValueError):
        return default


def set_meta(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def get_head(conn: sqlite3.Connection) -> int:
    return get_meta_int(conn, "last_seq", 0)


def get_tombstone_watermark(conn: sqlite3.Connection) -> int:
    return get_meta_int(conn, "tombstone_watermark", 0)


def compact_database(db_path: Path) -> dict[str, int]:
    """Reclaim free pages with ``VACUUM``; requires the service to be stopped."""
    db_path = Path(db_path)
    before_bytes = db_path.stat().st_size if db_path.exists() else 0
    try:
        conn = sqlite3.connect(str(db_path), timeout=5.0, isolation_level=None, check_same_thread=False)
    except sqlite3.Error as exc:
        raise DatabaseError(f"无法打开数据库 {db_path}: {exc}") from exc
    try:
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute("PRAGMA foreign_keys = ON")
        page_size = int(conn.execute("PRAGMA page_size").fetchone()[0])
        pages_before = int(conn.execute("PRAGMA page_count").fetchone()[0])
        freelist_before = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
        conn.execute("VACUUM")
        pages_after = int(conn.execute("PRAGMA page_count").fetchone()[0])
        freelist_after = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
    except sqlite3.Error as exc:
        if conn.in_transaction:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        message = str(exc)
        if "locked" in message.lower() or "busy" in message.lower():
            raise DatabaseError("数据库正被占用，请先停止 DataRoost 服务后重试") from exc
        raise DatabaseError(f"压缩数据库失败: {message}") from exc
    finally:
        conn.close()
    chmod_private_file(db_path)
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(db_path) + suffix)
        if sidecar.exists():
            chmod_private_file(sidecar)
    after_bytes = db_path.stat().st_size if db_path.exists() else 0
    return {
        "before_bytes": before_bytes,
        "after_bytes": after_bytes,
        "reclaimed_bytes": max(before_bytes - after_bytes, 0),
        "page_size": page_size,
        "pages_before": pages_before,
        "pages_after": pages_after,
        "freelist_before": freelist_before,
        "freelist_after": freelist_after,
    }


def inspect_database(db_path: Path) -> dict[str, object]:
    """Read-only health inspection used by ``dataroost check``."""
    info: dict[str, object] = {
        "exists": db_path.exists(),
        "openable": False,
        "integrity": None,
        "schema_version": None,
        "latest_schema_version": latest_schema_version(),
        "journal_mode": None,
        "admin_initialized": False,
        "head": None,
    }
    if not db_path.exists():
        return info
    try:
        conn = _open_raw(db_path)
    except sqlite3.Error as exc:
        info["error"] = str(exc)
        return info
    try:
        info["openable"] = True
        row = conn.execute("PRAGMA integrity_check").fetchone()
        info["integrity"] = str(row[0]) if row is not None else None
        info["schema_version"] = get_user_version(conn)
        mode = conn.execute("PRAGMA journal_mode").fetchone()
        info["journal_mode"] = str(mode[0]).lower() if mode is not None else None
        if info["schema_version"] == info["latest_schema_version"]:
            admin_row = conn.execute("SELECT COUNT(*) AS c FROM admin").fetchone()
            info["admin_initialized"] = bool(admin_row and admin_row["c"] > 0)
            info["head"] = get_head(conn)
    except sqlite3.Error as exc:
        info["error"] = str(exc)
    finally:
        conn.close()
    return info
