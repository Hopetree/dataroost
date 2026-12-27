"""Standard-library logging setup: console + rotating file in ``<data_dir>/logs``."""

from __future__ import annotations

import json
import logging
import logging.handlers
import time
from pathlib import Path
from typing import Any

from .config import AppConfig
from .storage.db import chmod_private_file, secure_mkdir

LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"
LOG_FILE_MAX_BYTES = 5 * 1024 * 1024
LOG_FILE_BACKUP_COUNT = 5
_HANDLER_MARKER = "_dataroost_handler"


class UTCFormatter(logging.Formatter):
    """Formatter that renders timestamps in UTC with milliseconds."""

    converter = time.gmtime

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:  # noqa: N802
        created = time.gmtime(record.created)
        millis = int((record.created - int(record.created)) * 1000)
        return time.strftime("%Y-%m-%dT%H:%M:%S", created) + f".{millis:03d}Z"


def configure_logging(
    config: AppConfig,
    *,
    console: bool = True,
    level: int = logging.INFO,
    log_file: Path | None = None,
) -> logging.Logger:
    """Configure the root logger once; safe to call repeatedly."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARKER, False):
            root.removeHandler(handler)
            try:
                handler.close()
            except Exception:
                pass
    root.setLevel(level)

    formatter = UTCFormatter(LOG_FORMAT)
    if console:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        stream_handler.setLevel(level)
        setattr(stream_handler, _HANDLER_MARKER, True)
        root.addHandler(stream_handler)

    target = log_file if log_file is not None else config.paths.logs_dir / "dataroost.log"
    try:
        secure_mkdir(target.parent)
        file_handler = logging.handlers.RotatingFileHandler(
            target,
            maxBytes=LOG_FILE_MAX_BYTES,
            backupCount=LOG_FILE_BACKUP_COUNT,
            encoding="utf-8",
        )
        chmod_private_file(target)
        file_handler.setFormatter(formatter)
        file_handler.setLevel(level)
        setattr(file_handler, _HANDLER_MARKER, True)
        root.addHandler(file_handler)
    except OSError as exc:
        # A read-only log directory must not prevent the service from starting.
        root.warning("无法写入日志文件 %s，仅使用控制台日志: %s", target, exc)

    # Keep uvicorn's own loggers flowing through the root handlers we configured.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).propagate = True
    return logging.getLogger("dataroost")


def get_logger(name: str = "dataroost") -> logging.Logger:
    return logging.getLogger(name)


def format_log_value(value: Any, *, limit: int = 800) -> str:
    """Serialize a diagnostic value for one log line with a hard length cap."""
    try:
        text = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        )
    except (TypeError, ValueError):
        text = str(value)
    if len(text) > limit:
        return text[:limit] + "…"
    return text
