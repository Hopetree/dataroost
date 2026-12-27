"""In-process maintenance: retention cleanup and automatic backups.

The service runs these tasks once at startup and then on a fixed interval.
No external scheduler (cron, systemd timers) or subprocess is involved.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .config import AppConfig
from .domain.admin import clean_expired_sessions
from .domain.timeutil import format_iso, parse_iso, utc_now
from .storage.backups import BackupError, create_backup, prune_backups
from .storage.db import Database, get_meta, set_meta

BACKUP_INTERVAL = timedelta(hours=24)


@dataclass
class CleanupReport:
    versions_deleted: int = 0
    tombstones_deleted: int = 0
    change_log_deleted: int = 0
    mutations_deleted: int = 0
    sessions_deleted: int = 0
    tombstone_watermark: int = 0

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


def cleanup_database(
    db: Database, config: AppConfig, *, now: datetime | None = None
) -> CleanupReport:
    """Remove old versions, tombstones, audit rows, mutations and sessions."""
    current = now or utc_now()
    retention = config.retention
    report = CleanupReport()
    version_cutoff = format_iso(current - timedelta(days=retention.version_retention_days))
    tombstone_cutoff = format_iso(current - timedelta(days=retention.tombstone_retention_days))
    change_log_cutoff = format_iso(current - timedelta(days=retention.change_log_retention_days))
    mutation_cutoff = format_iso(current - timedelta(days=retention.mutation_retention_days))
    now_text = format_iso(current)

    with db.write() as conn:
        # 1a. Age-based version cleanup; the current version is always kept.
        cursor = conn.execute(
            """
            DELETE FROM record_versions
            WHERE updated_at < ?
              AND NOT EXISTS (
                  SELECT 1 FROM records r
                  WHERE r.collection = record_versions.collection
                    AND r.id = record_versions.record_id
                    AND r.rev = record_versions.rev
              )
            """,
            (version_cutoff,),
        )
        report.versions_deleted += max(cursor.rowcount, 0)

        # 1b. Count-based cleanup: keep the newest N revisions per record.
        cursor = conn.execute(
            """
            DELETE FROM record_versions
            WHERE (collection, record_id, rev) IN (
                SELECT collection, record_id, rev FROM (
                    SELECT collection, record_id, rev,
                           ROW_NUMBER() OVER (PARTITION BY collection, record_id ORDER BY rev DESC) AS rn
                    FROM record_versions
                )
                WHERE rn > ?
            )
            AND NOT EXISTS (
                SELECT 1 FROM records r
                WHERE r.collection = record_versions.collection
                  AND r.id = record_versions.record_id
                  AND r.rev = record_versions.rev
            )
            """,
            (retention.versions_per_record,),
        )
        report.versions_deleted += max(cursor.rowcount, 0)

        # 2. Tombstone cleanup + global watermark (monotonic).
        max_seq_row = conn.execute(
            "SELECT COALESCE(MAX(seq), 0) AS max_seq FROM records "
            "WHERE deleted = 1 AND updated_at < ?",
            (tombstone_cutoff,),
        ).fetchone()
        max_seq = int(max_seq_row["max_seq"]) if max_seq_row is not None else 0
        if max_seq > 0:
            conn.execute(
                """
                DELETE FROM record_versions
                WHERE EXISTS (
                    SELECT 1 FROM records r
                    WHERE r.deleted = 1 AND r.updated_at < ?
                      AND r.collection = record_versions.collection
                      AND r.id = record_versions.record_id
                )
                """,
                (tombstone_cutoff,),
            )
            cursor = conn.execute(
                "DELETE FROM records WHERE deleted = 1 AND updated_at < ?",
                (tombstone_cutoff,),
            )
            report.tombstones_deleted = max(cursor.rowcount, 0)
            previous_watermark = int(get_meta(conn, "tombstone_watermark", "0") or 0)
            watermark = max(previous_watermark, max_seq)
            set_meta(conn, "tombstone_watermark", str(watermark))
        report.tombstone_watermark = int(get_meta(conn, "tombstone_watermark", "0") or 0)

        # 3. Audit log, idempotency records and expired sessions.
        cursor = conn.execute(
            "DELETE FROM change_log WHERE created_at < ?", (change_log_cutoff,)
        )
        report.change_log_deleted = max(cursor.rowcount, 0)

        cursor = conn.execute(
            "DELETE FROM mutations WHERE created_at < ?", (mutation_cutoff,)
        )
        report.mutations_deleted = max(cursor.rowcount, 0)

        report.sessions_deleted = clean_expired_sessions(conn, now_text)

    return report


def create_backup_and_record(
    config: AppConfig,
    *,
    prefix: str = "dataroost",
    now: datetime | None = None,
) -> Path:
    """Create a backup, prune old regular backups and remember the backup time."""
    db_path = config.paths.database_path
    backups_dir = config.paths.backups_dir
    moment = now or utc_now()
    backup_path = create_backup(db_path, backups_dir, prefix=prefix, now=moment)
    if prefix == "dataroost":
        prune_backups(backups_dir, config.retention.backup_keep)
        db = Database(db_path)
        with db.write() as conn:
            set_meta(conn, "last_backup_at", format_iso(moment))
    return backup_path


def backup_due(
    config: AppConfig,
    *,
    now: datetime | None = None,
    logger: logging.Logger | None = None,
) -> bool:
    if not config.paths.database_path.is_file():
        return False
    db = Database(config.paths.database_path)
    try:
        with db.read() as conn:
            last_raw = get_meta(conn, "last_backup_at")
    except Exception as exc:
        if logger is not None:
            logger.warning("读取上次备份时间失败，将尝试创建备份: %s", exc)
        return True
    if not last_raw:
        return True
    try:
        last = parse_iso(last_raw)
    except ValueError:
        return True
    return (now or utc_now()) - last >= BACKUP_INTERVAL


def auto_backup_if_due(
    config: AppConfig,
    logger: logging.Logger | None = None,
    *,
    now: datetime | None = None,
) -> Path | None:
    """Create a backup if none succeeded within the last 24 hours."""
    if not config.paths.database_path.is_file():
        return None
    if not backup_due(config, now=now, logger=logger):
        return None
    try:
        path = create_backup_and_record(config, prefix="dataroost", now=now)
        if logger is not None:
            logger.info("自动备份完成: %s", path.name)
        return path
    except (BackupError, OSError) as exc:
        if logger is not None:
            logger.exception("自动备份失败: %s", exc)
        return None


def run_maintenance_once(
    config: AppConfig,
    logger: logging.Logger | None = None,
    *,
    now: datetime | None = None,
) -> dict[str, object]:
    """Run cleanup and the automatic backup check once. Never raises."""
    result: dict[str, object] = {"cleanup": None, "backup": None}
    if not config.paths.database_path.is_file():
        if logger is not None:
            logger.error("维护任务跳过: 数据库文件不存在 %s", config.paths.database_path)
        return result
    db = Database(config.paths.database_path)
    try:
        report = cleanup_database(db, config, now=now)
        result["cleanup"] = report.to_dict()
        if logger is not None:
            logger.info(
                "清理完成: versions=%d tombstones=%d change_log=%d mutations=%d sessions=%d watermark=%d",
                report.versions_deleted,
                report.tombstones_deleted,
                report.change_log_deleted,
                report.mutations_deleted,
                report.sessions_deleted,
                report.tombstone_watermark,
            )
    except Exception:
        if logger is not None:
            logger.exception("维护清理任务失败（将在下次周期重试）")
    backup_path = auto_backup_if_due(config, logger, now=now)
    if backup_path is not None:
        result["backup"] = str(backup_path)
    return result


def maintenance_loop(config: AppConfig, logger: logging.Logger, stop_event: threading.Event) -> None:
    """Background loop: run once immediately, then every configured interval."""
    interval_seconds = max(float(config.retention.maintenance_interval_hours) * 3600.0, 1.0)
    while True:
        try:
            run_maintenance_once(config, logger)
        except Exception:  # pragma: no cover - defensive; run_maintenance_once catches
            logger.exception("维护任务出现未预期错误")
        if stop_event.wait(interval_seconds):
            break


def start_maintenance_thread(
    config: AppConfig, logger: logging.Logger
) -> tuple[threading.Thread, threading.Event]:
    stop_event = threading.Event()
    logger.info(
        "启动维护任务线程: interval_hours=%s",
        config.retention.maintenance_interval_hours,
    )
    thread = threading.Thread(
        target=maintenance_loop,
        args=(config, logger, stop_event),
        name="dataroost-maintenance",
        daemon=True,
    )
    thread.start()
    return thread, stop_event
