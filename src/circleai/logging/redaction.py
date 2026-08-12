"""Redact MCP tool payloads before DEBUG logging."""

from __future__ import annotations

import re
from typing import Any

_OMITTED = "<omitted>"
_SECRET_KEY_PATTERN = re.compile(
    r"(password|passwd|token|authorization|auth|secret|api_key|apikey|credential|database_url)",
    re.IGNORECASE,
)
_FILE_BUNDLE_KEY = re.compile(r"^file_bundle$", re.IGNORECASE)
_DEFAULT_MAX_STRING_LEN = 200
_MAX_LIST_ITEMS = 20
_MAX_DICT_KEYS = 50
_MAX_DEPTH = 10


def _is_secret_key(key: str) -> bool:
    return bool(_SECRET_KEY_PATTERN.search(key))


def _is_file_bundle_key(key: str) -> bool:
    return bool(_FILE_BUNDLE_KEY.match(key))


def _truncate_string(value: str, *, max_len: int) -> str:
    if len(value) <= max_len:
        return value
    return f"{value[:max_len]}…<{len(value)} chars>"


def redact_payload(
    value: Any,
    *,
    max_string_len: int = _DEFAULT_MAX_STRING_LEN,
    _depth: int = 0,
) -> Any:
    """Return a JSON-safe summary of *value* with secrets and file bodies removed."""
    if _depth > _MAX_DEPTH:
        return f"<max_depth {_MAX_DEPTH}>"

    if value is None or isinstance(value, (bool, int, float)):
        return value

    if isinstance(value, str):
        return _truncate_string(value, max_len=max_string_len)

    if isinstance(value, bytes):
        return f"<bytes len={len(value)}>"

    if isinstance(value, dict):
        if len(value) > _MAX_DICT_KEYS:
            return f"<dict len={len(value)}>"
        result: dict[str, Any] = {}
        for key, item in value.items():
            key_str = str(key)
            if _is_file_bundle_key(key_str) or _is_secret_key(key_str):
                result[key_str] = _OMITTED
            else:
                result[key_str] = redact_payload(
                    item,
                    max_string_len=max_string_len,
                    _depth=_depth + 1,
                )
        return result

    if isinstance(value, (list, tuple)):
        if len(value) > _MAX_LIST_ITEMS:
            return f"<{type(value).__name__} len={len(value)}>"
        return [
            redact_payload(item, max_string_len=max_string_len, _depth=_depth + 1)
            for item in value
        ]

    return _truncate_string(str(value), max_len=max_string_len)
