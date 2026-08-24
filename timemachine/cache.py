"""
A tiny disk cache for upstream API responses.

Why bother: historical facts don't change. The Billboard chart for June 2011 is
the same today as it was yesterday. Caching means a re-run of the same capsule
is nearly instant, doesn't hammer free APIs that are doing you a favour, and
makes the test suite deterministic.

Design notes:
  * Keys are SHA-256 of the request identity, so a key is never a path
    fragment an attacker could steer (no path traversal via crafted URLs).
  * Entries are plain JSON with a stored timestamp, so they're easy to inspect
    and delete by hand.
  * A corrupt or unreadable entry is treated as a miss, never an error. A cache
    should never be able to break the app.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from .config import settings
from .logging_setup import get_logger

log = get_logger(__name__)


class DiskCache:
    """File-backed key/value cache with a TTL."""

    def __init__(self, directory: Path | None = None, ttl_seconds: int | None = None) -> None:
        self.dir = Path(directory or settings.cache_dir)
        self.ttl = ttl_seconds if ttl_seconds is not None else settings.cache_ttl_seconds
        self.enabled = settings.cache_enabled
        if self.enabled:
            # mode=0o700 -> only the owning user can read the cache.
            self.dir.mkdir(parents=True, exist_ok=True)
            try:
                self.dir.chmod(0o700)
            except OSError:  # e.g. Windows, or a mounted volume
                pass

    def _path(self, namespace: str, key: str) -> Path:
        """Hash the key so the filename is always safe and fixed-length."""
        digest = hashlib.sha256(f"{namespace}::{key}".encode()).hexdigest()[:32]
        return self.dir / f"{namespace}-{digest}.json"

    def get(self, namespace: str, key: str) -> Any | None:
        """Return the cached value, or None on miss / expiry / corruption."""
        if not self.enabled:
            return None
        path = self._path(namespace, key)
        if not path.exists():
            return None
        try:
            envelope = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - envelope["stored_at"] > self.ttl:
                path.unlink(missing_ok=True)
                return None
            return envelope["value"]
        except (json.JSONDecodeError, KeyError, OSError, TypeError):
            # Any problem at all -> treat as a miss and clear the bad entry.
            path.unlink(missing_ok=True)
            return None

    def set(self, namespace: str, key: str, value: Any) -> None:
        """Store a JSON-serialisable value. Failures are logged, never raised."""
        if not self.enabled:
            return
        path = self._path(namespace, key)
        try:
            payload = json.dumps({"stored_at": time.time(), "key": key, "value": value})
            # Write to a temp file then rename: an interrupted write can never
            # leave a half-written entry behind.
            tmp = path.with_suffix(".tmp")
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(path)
        except (TypeError, OSError) as exc:
            log.debug("Cache write skipped for %s/%s: %s", namespace, key, exc)

    def clear(self) -> int:
        """Delete every entry. Returns how many files were removed."""
        if not self.dir.exists():
            return 0
        count = 0
        for path in self.dir.glob("*.json"):
            path.unlink(missing_ok=True)
            count += 1
        return count


# Shared instance used by the HTTP layer.
cache = DiskCache()
