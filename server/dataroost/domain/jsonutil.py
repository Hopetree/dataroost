"""Strict JSON parsing, validation and canonical serialization.

Rules (see docs/protocol.md):

* UTF-8 JSON only; duplicate object keys are rejected.
* ``NaN``, ``Infinity`` and ``-Infinity`` are rejected.
* Lone UTF-16 surrogates and non-string object keys are rejected.
* Nesting depth is limited (containers count from 1 at the root).
* Payloads are persisted as canonical JSON: sorted keys, no whitespace,
  ``ensure_ascii=False``.  The byte length limit applies to that canonical form.
"""

from __future__ import annotations

import json
import math
from typing import Any

from ..config import LimitsConfig


class JsonValidationError(ValueError):
    """Raised when JSON input violates protocol rules."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        http_status: int = 400,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
        self.http_status = http_status


def _reject_constant(token: str) -> Any:
    raise JsonValidationError("invalid_json", f"不允许的 JSON 常量: {token}")


def _pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise JsonValidationError("invalid_json", f"重复的对象键: {key}", details={"key": key})
        result[key] = value
    return result


def _check_string(value: str) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise JsonValidationError("invalid_json", "字符串包含非法 Unicode 代理项") from exc


def strict_loads(text: str) -> Any:
    """Parse JSON strictly, rejecting duplicate keys and non-standard constants."""
    if not isinstance(text, str):
        raise JsonValidationError("invalid_json", "JSON 输入必须是文本")
    try:
        return json.loads(text, object_pairs_hook=_pairs_hook, parse_constant=_reject_constant)
    except JsonValidationError:
        raise
    except json.JSONDecodeError as exc:
        raise JsonValidationError(
            "invalid_json",
            f"JSON 解析失败: 第 {exc.lineno} 行第 {exc.colno} 列",
            details={"line": exc.lineno, "column": exc.colno},
        ) from exc
    except (RecursionError, ValueError) as exc:
        raise JsonValidationError("invalid_json", "JSON 解析失败: 输入非法或嵌套过深") from exc


def validate_tree(value: Any, max_depth: int) -> None:
    """Validate arbitrary JSON values for depth, type and Unicode safety."""
    if max_depth < 1:
        raise ValueError("max_depth must be >= 1")
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        current, level = stack.pop()
        if isinstance(current, dict):
            next_level = level + 1
            if next_level > max_depth:
                raise JsonValidationError(
                    "invalid_json",
                    f"JSON 嵌套深度超过上限 {max_depth}",
                    details={"max_depth": max_depth},
                )
            for key, item in current.items():
                if not isinstance(key, str):
                    raise JsonValidationError("invalid_json", "对象的键必须是字符串")
                _check_string(key)
                stack.append((item, next_level))
        elif isinstance(current, list):
            next_level = level + 1
            if next_level > max_depth:
                raise JsonValidationError(
                    "invalid_json",
                    f"JSON 嵌套深度超过上限 {max_depth}",
                    details={"max_depth": max_depth},
                )
            for item in current:
                stack.append((item, next_level))
        elif isinstance(current, str):
            _check_string(current)
        elif isinstance(current, bool) or current is None or isinstance(current, int):
            continue
        elif isinstance(current, float):
            if not math.isfinite(current):
                raise JsonValidationError("invalid_json", "不允许的浮点值（NaN/Infinity）")
        else:
            raise JsonValidationError("invalid_json", f"不支持的 JSON 值类型: {type(current).__name__}")


def canonical_json(value: Any) -> str:
    """Serialize ``value`` as canonical JSON (sorted keys, compact separators)."""
    try:
        text = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError, RecursionError) as exc:
        raise JsonValidationError("invalid_json", f"无法序列化为合法 JSON: {exc}") from exc
    _check_string(text)
    return text


def validate_and_canonicalize_payload(value: Any, limits: LimitsConfig) -> str:
    """Validate a record payload and return its canonical JSON text."""
    validate_tree(value, limits.json_max_depth)
    text = canonical_json(value)
    size = len(text.encode("utf-8"))
    if size > limits.max_payload_bytes:
        raise JsonValidationError(
            "payload_too_large",
            f"payload 规范化后大小 {size} 字节，超过上限 {limits.max_payload_bytes} 字节",
            details={"size_bytes": size, "max_payload_bytes": limits.max_payload_bytes},
            http_status=413,
        )
    return text


def payload_byte_size(canonical: str) -> int:
    return len(canonical.encode("utf-8"))
