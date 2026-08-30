from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

DEFAULT_OUTPUT_LIMIT_BYTES = 64 * 1024
REDACTED = "[REDACTED]"
TRUNCATION_MARKER = "\n...[TRUNCATED]"

_SENSITIVE_KEY = re.compile(
    r"(?:^|[_-])(token|secret|password|passwd|api[_-]?key|authorization|cookie)(?:$|[_-])",
    re.IGNORECASE,
)

_SECRET_PATTERNS = (
    re.compile(r"\b(?:sk|sk-proj)-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bshpat_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAPP_USR-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*"),
    re.compile(
        r"(?i)(?P<prefix>(?:access[_-]?token|refresh[_-]?token|client[_-]?secret)\s*[=:]\s*)"
        r"(?P<value>[^\s,;&]+)"
    ),
)


def redact(text: str) -> str:
    """Remove representative provider credentials without logging their values."""
    redacted = text
    for pattern in _SECRET_PATTERNS:
        if "prefix" in pattern.groupindex:
            redacted = pattern.sub(lambda match: f"{match.group('prefix')}{REDACTED}", redacted)
        else:
            redacted = pattern.sub(REDACTED, redacted)
    return redacted


def bound_text(text: str, limit_bytes: int = DEFAULT_OUTPUT_LIMIT_BYTES) -> str:
    """Bound UTF-8 output deterministically without splitting a code point."""
    if limit_bytes < len(TRUNCATION_MARKER.encode()):
        raise ValueError("limit_bytes is too small for the truncation marker")
    encoded = text.encode("utf-8")
    if len(encoded) <= limit_bytes:
        return text
    budget = limit_bytes - len(TRUNCATION_MARKER.encode())
    prefix = encoded[:budget].decode("utf-8", errors="ignore")
    return f"{prefix}{TRUNCATION_MARKER}"


def sanitize_for_storage(value: Any, *, limit_bytes: int = DEFAULT_OUTPUT_LIMIT_BYTES) -> Any:
    """Recursively redact and bound untrusted values before persistence."""
    if isinstance(value, str):
        return bound_text(redact(value), limit_bytes)
    if isinstance(value, Mapping):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            normalized_key = str(key)
            if _SENSITIVE_KEY.search(normalized_key):
                sanitized[normalized_key] = REDACTED
            else:
                sanitized[normalized_key] = sanitize_for_storage(item, limit_bytes=limit_bytes)
        return sanitized
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [sanitize_for_storage(item, limit_bytes=limit_bytes) for item in value]
    if isinstance(value, bytes):
        return bound_text(redact(value.decode("utf-8", errors="replace")), limit_bytes)
    return value
