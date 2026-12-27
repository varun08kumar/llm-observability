"""PII redaction, applied by the SDK before an event is sent to Kafka. The Go
ingestion service redacts again as a second line of defence."""

from __future__ import annotations

import re

# Ordered so more specific patterns run before broader ones.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("[REDACTED_EMAIL]", re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")),
    ("[REDACTED_API_KEY]", re.compile(r"\b(?:(?:sk|pk|rk|gsk|xai)[-_][A-Za-z0-9_-]{16,}|AIza[A-Za-z0-9_-]{30,})")),
    ("[REDACTED_CARD]", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("[REDACTED_SSN]", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("[REDACTED_IP]", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    (
        "[REDACTED_PHONE]",
        re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3}\)?[\s.-]?)\d{3}[\s.-]?\d{4}(?!\w)"),
    ),
]


def redact_text(text: str) -> str:
    for replacement, pattern in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
