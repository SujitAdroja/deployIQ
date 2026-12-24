"""Secret redaction. Applied before anything is stored, logged or sent to a model."""
from __future__ import annotations

import re
from typing import Any

MARK = "[REDACTED]"

_PATTERNS: list[tuple[re.Pattern, str]] = [
    # PEM private keys
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), MARK),
    # credentials inside connection strings: scheme://user:password@host
    (re.compile(r"\b([a-zA-Z][a-zA-Z0-9+.-]*://[^:/\s@]+):([^@\s/]+)@"), r"\1:" + MARK + "@"),
    # Authorization headers / bearer tokens
    (re.compile(r"(?i)\b(bearer|token|basic)\s+[A-Za-z0-9\-._~+/]{12,}=*"), r"\1 " + MARK),
    # NAME=value / NAME: value where the name looks secret
    (re.compile(r"(?i)\b([A-Z0-9_]*(?:SECRET|TOKEN|PASSWORD|PASSWD|PWD|API_?KEY|PRIVATE_?KEY|ACCESS_?KEY|CREDENTIALS?)[A-Z0-9_]*)"
                r"(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;]+)"), r"\1\2" + MARK),
    # well-known token formats
    (re.compile(r"\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9_]{8,}"), MARK),
    (re.compile(r"\bsk-ant-[A-Za-z0-9\-_]{10,}"), MARK),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}"), MARK),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"), MARK),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), MARK),
    (re.compile(r"\brnd_[A-Za-z0-9]{16,}"), MARK),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), MARK),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), MARK),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), MARK),
]

_SECRET_KEY_NAMES = re.compile(r"(?i)(secret|token|password|passwd|api_?key|private_?key|access_?key|credential|authorization|cookie)")


def redact_text(text: str | None) -> str | None:
    if not text:
        return text
    for pattern, repl in _PATTERNS:
        text = pattern.sub(repl, text)
    return text


def redact(obj: Any) -> Any:
    """Recursively redact strings in dicts/lists. Values under secret-looking keys are replaced."""
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if isinstance(k, str) and _SECRET_KEY_NAMES.search(k) and isinstance(v, (str, int, float)) and v != "":
                out[k] = MARK
            else:
                out[k] = redact(v)
        return out
    if isinstance(obj, (list, tuple)):
        return [redact(v) for v in obj]
    return obj
