"""UTC timestamp helpers.  All persisted timestamps are UTC ISO-8601 with ms."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta


def utc_now() -> datetime:
    return datetime.now(UTC)


def format_iso(dt: datetime) -> str:
    """Format a datetime as ``YYYY-MM-DDTHH:MM:SS.mmmZ``."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt = dt.astimezone(UTC)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def now_iso() -> str:
    return format_iso(utc_now())


def iso_before(days: float, *, now: datetime | None = None) -> str:
    return format_iso((now or utc_now()) - timedelta(days=days))


def iso_after(hours: float, *, now: datetime | None = None) -> str:
    return format_iso((now or utc_now()) + timedelta(hours=hours))


def parse_iso(value: str) -> datetime:
    """Parse timestamps produced by :func:`format_iso`."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)
