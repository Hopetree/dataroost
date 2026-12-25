from __future__ import annotations

import pytest

from dataroost.config import LimitsConfig
from dataroost.domain.jsonutil import (
    JsonValidationError,
    canonical_json,
    strict_loads,
    validate_and_canonicalize_payload,
    validate_tree,
)


def test_canonical_json_sorts_keys_and_keeps_unicode():
    text = canonical_json({"b": 1, "a": {"z": "中文", "y": [3, 2, 1]}})
    assert text == '{"a":{"y":[3,2,1],"z":"中文"},"b":1}'


def test_strict_loads_rejects_duplicate_keys_including_nested():
    with pytest.raises(JsonValidationError) as exc_info:
        strict_loads('{"a": 1, "a": 2}')
    assert exc_info.value.code == "invalid_json"
    assert "重复" in exc_info.value.message

    with pytest.raises(JsonValidationError):
        strict_loads('{"outer": {"x": 1, "x": 2}}')


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
def test_strict_loads_rejects_non_finite_constants(literal):
    with pytest.raises(JsonValidationError):
        strict_loads(f'{{"value": {literal}}}')


def test_strict_loads_rejects_surrogates():
    with pytest.raises(JsonValidationError):
        validate_tree(strict_loads('"\\ud800"'), 10)
    value = strict_loads('{"ok": "\\ud83d\\ude00"}')
    validate_tree(value, 10)
    assert value["ok"] == "😀"


def test_depth_limit_boundary():
    limits = LimitsConfig(json_max_depth=4)

    def nest(levels: int) -> list:
        root: list = []
        current = root
        for _ in range(levels - 1):
            child: list = []
            current.append(child)
            current = child
        return root

    validate_and_canonicalize_payload(nest(4), limits)
    with pytest.raises(JsonValidationError) as exc_info:
        validate_and_canonicalize_payload(nest(5), limits)
    assert "嵌套深度" in exc_info.value.message


def test_payload_size_is_measured_on_canonical_utf8():
    limits = LimitsConfig(max_payload_bytes=10)
    # Whitespace is not part of canonical JSON; {"a": "中"} = 12 UTF-8 bytes.
    with pytest.raises(JsonValidationError) as exc_info:
        validate_and_canonicalize_payload({"a": "中"}, limits)
    assert exc_info.value.code == "payload_too_large"
    assert exc_info.value.http_status == 413
    assert exc_info.value.details["max_payload_bytes"] == 10

    assert validate_and_canonicalize_payload("ok", limits) == '"ok"'
    assert validate_and_canonicalize_payload(None, limits) == "null"


def test_payload_allows_any_json_value():
    limits = LimitsConfig()
    for value in (None, True, False, 0, 1.5, "text", [1, 2], {"k": "v"}):
        assert validate_and_canonicalize_payload(value, limits) == canonical_json(value)


def test_validate_tree_rejects_non_json_types_and_non_finite_floats():
    with pytest.raises(JsonValidationError):
        validate_tree({"x": float("nan")}, 10)
    with pytest.raises(JsonValidationError):
        validate_tree({"x": object()}, 10)
    with pytest.raises(JsonValidationError):
        validate_tree({1: "non-string key"}, 10)
