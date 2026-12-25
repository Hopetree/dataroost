"""Domain exceptions and their JSON error mapping."""

from __future__ import annotations

from typing import Any


class DomainError(Exception):
    """An expected, client-visible error with a stable machine-readable code."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 400,
        details: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}
        self.extra = extra or {}
        self.headers = headers or {}

    def to_body(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "error": {
                "code": self.code,
                "message": self.message,
                "details": self.details,
            }
        }
        body.update(self.extra)
        return body


def bad_request(message: str, *, field: str | None = None, details: dict[str, Any] | None = None) -> DomainError:
    payload = dict(details or {})
    if field is not None:
        payload.setdefault("field", field)
    return DomainError("invalid_request", message, status=400, details=payload)


def not_found(message: str = "资源不存在", *, details: dict[str, Any] | None = None) -> DomainError:
    return DomainError("not_found", message, status=404, details=details)


def unauthorized(message: str = "未认证或会话已失效") -> DomainError:
    return DomainError(
        "unauthorized", message, status=401, details={}, headers={"WWW-Authenticate": "Bearer"}
    )


def forbidden(message: str = "无权执行该操作", *, details: dict[str, Any] | None = None) -> DomainError:
    return DomainError("forbidden", message, status=403, details=details)


def rev_mismatch(message: str = "记录已被其他客户端修改", *, current: dict[str, Any] | None) -> DomainError:
    return DomainError(
        "rev_mismatch", message, status=409, details={"current_rev": current.get("rev") if current else 0},
        extra={"current": current},
    )
