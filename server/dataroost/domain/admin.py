"""Admin password (scrypt), sessions (hashed tokens) and login throttling."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from ..storage.db import Database
from .errors import DomainError, bad_request, unauthorized
from .timeutil import format_iso, iso_after, now_iso, utc_now

SESSION_COOKIE_NAME = "dataroost_session"
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 1024
SCRYPT_PARAMS = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}
SCRYPT_MAXMEM = 128 * 1024 * 1024
logger = logging.getLogger("dataroost.admin")


def validate_new_password(password: Any) -> str:
    if not isinstance(password, str):
        raise ValueError("密码必须是字符串")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"密码长度至少为 {MIN_PASSWORD_LENGTH} 个字符")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"密码长度不能超过 {MAX_PASSWORD_LENGTH} 个字符")
    if not password.strip():
        raise ValueError("密码不能只包含空白字符")
    return password


def _scrypt(password: str, salt: bytes, params: dict[str, int]) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=int(params["n"]),
        r=int(params["r"]),
        p=int(params["p"]),
        dklen=int(params["dklen"]),
        maxmem=SCRYPT_MAXMEM,
    )


def _password_material(password: str) -> tuple[str, str, str]:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, SCRYPT_PARAMS)
    params_json = json.dumps(SCRYPT_PARAMS, sort_keys=True, separators=(",", ":"))
    return digest.hex(), salt.hex(), params_json


def set_admin_password(db: Database, password: str) -> None:
    password = validate_new_password(password)
    password_hash, salt_hex, params_json = _password_material(password)
    with db.write() as conn:
        # Resetting the password invalidates every existing admin session.
        conn.execute("DELETE FROM admin_sessions")
        conn.execute(
            """
            INSERT INTO admin(id, password_hash, salt, params_json, updated_at)
            VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                password_hash = excluded.password_hash,
                salt = excluded.salt,
                params_json = excluded.params_json,
                updated_at = excluded.updated_at
            """,
            (password_hash, salt_hex, params_json, now_iso()),
        )


def change_admin_password(
    db: Database,
    current_password: Any,
    new_password: Any,
    *,
    keep_session_hash: str | None = None,
) -> None:
    """Verify the current password and set a new one.

    When ``keep_session_hash`` is provided, only that admin session remains
    valid and all other sessions are invalidated.
    """
    if not isinstance(current_password, str) or not current_password:
        raise bad_request("请输入当前密码", field="current_password")
    if len(current_password) > MAX_PASSWORD_LENGTH:
        raise bad_request("当前密码长度超出上限", field="current_password")
    try:
        clean_new = validate_new_password(new_password)
    except ValueError as exc:
        raise bad_request(str(exc), field="new_password") from exc
    if hmac.compare_digest(current_password, clean_new):
        raise bad_request("新密码不能与当前密码相同", field="new_password")
    if not verify_admin_password(db, current_password):
        raise bad_request("当前密码不正确", field="current_password")
    password_hash, salt_hex, params_json = _password_material(clean_new)
    with db.write() as conn:
        if keep_session_hash:
            conn.execute(
                "DELETE FROM admin_sessions WHERE session_hash != ?",
                (keep_session_hash,),
            )
        else:
            conn.execute("DELETE FROM admin_sessions")
        conn.execute(
            """
            INSERT INTO admin(id, password_hash, salt, params_json, updated_at)
            VALUES (1, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                password_hash = excluded.password_hash,
                salt = excluded.salt,
                params_json = excluded.params_json,
                updated_at = excluded.updated_at
            """,
            (password_hash, salt_hex, params_json, now_iso()),
        )


def is_admin_initialized(db: Database) -> bool:
    with db.read() as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM admin").fetchone()
        return bool(row and row["c"] > 0)


def verify_admin_password(db: Database, password: Any) -> bool:
    if not isinstance(password, str) or len(password) > MAX_PASSWORD_LENGTH:
        return False
    with db.read() as conn:
        row = conn.execute(
            "SELECT password_hash, salt, params_json FROM admin WHERE id = 1"
        ).fetchone()
    if row is None:
        raise DomainError(
            "not_initialized",
            "服务尚未初始化管理员，请先运行 python3.12 -B -m dataroost init",
            status=503,
        )
    try:
        salt = bytes.fromhex(row["salt"])
        expected = bytes.fromhex(row["password_hash"])
        params = json.loads(row["params_json"])
        digest = _scrypt(password, salt, params)
    except (ValueError, KeyError, json.JSONDecodeError) as exc:
        logger.exception("管理员密码校验数据损坏: %s", exc)
        return False
    return hmac.compare_digest(digest, expected)


# ---------------------------------------------------------------------------
# admin sessions
# ---------------------------------------------------------------------------


def _hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(db: Database, ttl_hours: float) -> dict[str, str]:
    """Create a session and return its raw session token, CSRF token and expiry."""
    now = utc_now()
    session_token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    created_at = format_iso(now)
    expires_at = format_iso(now + timedelta(hours=ttl_hours))
    with db.write() as conn:
        conn.execute(
            "INSERT INTO admin_sessions(session_hash, csrf_token, created_at, expires_at, last_seen_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (_hash_session_token(session_token), csrf_token, created_at, expires_at, created_at),
        )
    return {
        "session_token": session_token,
        "csrf_token": csrf_token,
        "created_at": created_at,
        "expires_at": expires_at,
    }


def get_session(db: Database, session_token: Any) -> dict[str, str] | None:
    """Return a valid session (refreshing last_seen_at lazily) or ``None``."""
    if not isinstance(session_token, str) or not session_token or len(session_token) > 512:
        return None
    session_hash = _hash_session_token(session_token)
    now = now_iso()
    with db.read() as conn:
        row = conn.execute(
            "SELECT session_hash, csrf_token, created_at, expires_at, last_seen_at "
            "FROM admin_sessions WHERE session_hash = ?",
            (session_hash,),
        ).fetchone()
    if row is None:
        return None
    if row["expires_at"] <= now:
        with db.write() as conn:
            conn.execute("DELETE FROM admin_sessions WHERE session_hash = ?", (session_hash,))
        return None
    threshold = format_iso(utc_now() - timedelta(seconds=60))
    if row["last_seen_at"] < threshold:
        with db.write() as conn:
            conn.execute(
                "UPDATE admin_sessions SET last_seen_at = ? WHERE session_hash = ? AND last_seen_at < ?",
                (now, session_hash, threshold),
            )
    return {
        "session_hash": row["session_hash"],
        "csrf_token": row["csrf_token"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
    }


def delete_session(db: Database, session_token: Any) -> bool:
    if not isinstance(session_token, str) or not session_token:
        return False
    with db.write() as conn:
        cursor = conn.execute(
            "DELETE FROM admin_sessions WHERE session_hash = ?",
            (_hash_session_token(session_token),),
        )
        return cursor.rowcount > 0


def clean_expired_sessions(conn: Any, now: str | None = None) -> int:
    cursor = conn.execute(
        "DELETE FROM admin_sessions WHERE expires_at <= ?", (now or now_iso(),)
    )
    return int(cursor.rowcount)


def verify_csrf(session: dict[str, str], csrf_header: Any) -> bool:
    if not isinstance(csrf_header, str) or not csrf_header:
        return False
    return hmac.compare_digest(session["csrf_token"], csrf_header)


# ---------------------------------------------------------------------------
# login throttling (in-memory, single-process)
# ---------------------------------------------------------------------------


class LoginThrottle:
    """Small failure backoff for admin login attempts.

    After ``max_failures`` consecutive failures the key is locked for
    ``base_delay`` seconds.  State is per process, which matches the supported
    single-worker deployment.
    """

    def __init__(
        self,
        *,
        max_failures: int = 5,
        base_delay: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.base_delay = base_delay
        self._clock = clock
        self._lock = threading.Lock()
        self._failures: dict[str, int] = {}
        self._locked_until: dict[str, float] = {}

    def retry_after(self, key: str) -> float:
        now = self._clock()
        with self._lock:
            until = self._locked_until.get(key)
            if until is None:
                return 0.0
            if until <= now:
                self._locked_until.pop(key, None)
                self._failures.pop(key, None)
                return 0.0
            return until - now

    def record_failure(self, key: str) -> None:
        now = self._clock()
        with self._lock:
            count = self._failures.get(key, 0) + 1
            self._failures[key] = count
            if count >= self.max_failures:
                delay = self.base_delay * (2 ** (count - self.max_failures))
                delay = min(delay, 900.0)
                self._locked_until[key] = now + delay

    def record_success(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)
            self._locked_until.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._failures.clear()
            self._locked_until.clear()


def require_admin_session(db: Database, session_token: Any) -> dict[str, str]:
    session = get_session(db, session_token)
    if session is None:
        raise unauthorized("管理员会话无效或已过期")
    return session


def session_expiry(ttl_hours: float) -> str:
    return iso_after(ttl_hours)
