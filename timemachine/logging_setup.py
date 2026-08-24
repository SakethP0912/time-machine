"""
Logging setup with automatic secret redaction.

The single most common way an API key leaks is a debug log line that dumps a
request URL or a headers dict. The filter below scrubs anything that looks like
a key before it is ever written, so a careless log call can't burn your key.
"""

from __future__ import annotations

import logging
import re
import sys

from .config import settings

# Patterns that look like credentials. Add to this list, never remove from it.
_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),          # Anthropic keys
    re.compile(r"(?i)(api[_-]?key=)[^&\s\"']+"),         # ...&api_key=xyz
    re.compile(r"(?i)(authorization:\s*bearer\s+)\S+"),  # Authorization headers
    re.compile(r"(?i)(x-api-key['\"]?\s*[:=]\s*['\"]?)[^\s,'\"}]+"),
]

_REDACTED = "***REDACTED***"


def redact(text: str) -> str:
    """Replace anything that looks like a secret with a placeholder."""
    for pattern in _SECRET_PATTERNS:
        if pattern.groups:
            # Keep the label (e.g. "api_key="), replace only the value.
            text = pattern.sub(lambda m: m.group(1) + _REDACTED, text)
        else:
            text = pattern.sub(_REDACTED, text)
    return text


class _RedactingFilter(logging.Filter):
    """Runs redact() over every log record before it is emitted."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if record.args:
            record.args = tuple(
                redact(a) if isinstance(a, str) else a for a in record.args
            )
        return True  # True = keep the record (we only mutate it, never drop it)


def setup_logging(level: str | None = None) -> None:
    """Configure the root logger once, at process start."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(
        logging.Formatter("%(asctime)s  %(levelname)-7s  %(name)-22s  %(message)s", "%H:%M:%S")
    )
    handler.addFilter(_RedactingFilter())

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, (level or settings.log_level), logging.INFO))

    # These libraries are extremely chatty at DEBUG and can echo request URLs.
    for noisy in ("httpx", "httpcore", "urllib3", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    """Convenience wrapper so modules don't import logging directly."""
    return logging.getLogger(name)
