"""
The single hardened HTTP client every data-source tool uses.

Nothing in this project calls `requests.get` directly. Routing all outbound
traffic through one function means the security guards, timeouts, retries,
size limits, and caching are impossible to forget.
"""

from __future__ import annotations

import json
import time
from typing import Any, Mapping

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .cache import cache
from .config import settings
from .errors import DataSourceError, SecurityError
from .logging_setup import get_logger
from .security import assert_url_allowed

log = get_logger(__name__)


def _build_session() -> requests.Session:
    """
    Create a Session with automatic retries on transient failures.

    We retry only on 429 and 5xx -- never on 4xx, because retrying a bad request
    just wastes everyone's time. Backoff is exponential so we don't pile on to a
    struggling free API.
    """
    session = requests.Session()
    retry = Retry(
        total=settings.http_retries,
        backoff_factor=0.6,                       # 0.6s, 1.2s, 2.4s ...
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),       # this app only ever GETs
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_maxsize=8)
    session.mount("https://", adapter)
    session.headers.update(
        {
            "User-Agent": settings.user_agent,
            "Accept": "application/json, text/plain;q=0.8, */*;q=0.5",
            "Accept-Encoding": "gzip, deflate",
        }
    )
    return session


_session = _build_session()


def get_json(
    url: str,
    params: Mapping[str, Any] | None = None,
    *,
    cache_namespace: str | None = None,
    headers: Mapping[str, str] | None = None,
    allow_404: bool = False,
) -> Any:
    """
    Fetch a URL and parse the response as JSON.

    Args:
        url: Full https URL. Its host MUST be on the allowlist in security.py.
        params: Query parameters (requests handles the encoding).
        cache_namespace: If set, the response is cached under this namespace.
            Omit it for anything that changes over time.
        headers: Extra request headers (e.g. a TMDB bearer token).
        allow_404: If True, a 404 returns None instead of raising. Useful for
            "is there a chart for this exact date?" style lookups.

    Raises:
        SecurityError: the URL failed a security guard.
        DataSourceError: network failure, bad status, oversized or invalid body.
    """
    assert_url_allowed(url)

    # Cache key includes the params so /search?q=a and /search?q=b differ.
    cache_key = f"{url}?{json.dumps(dict(params or {}), sort_keys=True)}"
    if cache_namespace:
        hit = cache.get(cache_namespace, cache_key)
        if hit is not None:
            log.debug("cache hit  %s", cache_namespace)
            return hit

    started = time.monotonic()
    try:
        response = _session.get(
            url,
            params=params,
            headers=dict(headers or {}),
            timeout=settings.http_timeout_seconds,
            # Never auto-follow redirects: a redirect could bounce us to a host
            # that isn't on the allowlist, defeating the SSRF guard entirely.
            allow_redirects=False,
            stream=True,  # needed so we can enforce the size cap before reading
        )
    except requests.RequestException as exc:
        raise DataSourceError(f"Request to {_host_of(url)} failed: {exc}") from exc

    with response:
        # --- redirects -----------------------------------------------------
        if response.is_redirect or response.is_permanent_redirect:
            location = response.headers.get("Location", "")
            try:
                # Re-validate the redirect target through the same guard.
                assert_url_allowed(location)
            except SecurityError as exc:
                raise SecurityError(f"Blocked redirect from {_host_of(url)}: {exc}") from exc
            log.debug("following allowlisted redirect -> %s", _host_of(location))
            return get_json(
                location,
                cache_namespace=cache_namespace,
                headers=headers,
                allow_404=allow_404,
            )

        # --- status --------------------------------------------------------
        if response.status_code == 404 and allow_404:
            return None
        if response.status_code >= 400:
            raise DataSourceError(
                f"{_host_of(url)} returned HTTP {response.status_code}"
            )

        # --- size cap ------------------------------------------------------
        # Check the advertised length first (cheap), then enforce it again while
        # reading, because Content-Length can lie or be absent.
        declared = response.headers.get("Content-Length")
        if declared and declared.isdigit() and int(declared) > settings.http_max_bytes:
            raise DataSourceError(f"{_host_of(url)} response too large ({declared} bytes)")

        body = bytearray()
        for chunk in response.iter_content(chunk_size=65536):
            body.extend(chunk)
            if len(body) > settings.http_max_bytes:
                raise DataSourceError(
                    f"{_host_of(url)} response exceeded {settings.http_max_bytes:,} bytes"
                )

        try:
            data = json.loads(body.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise DataSourceError(f"{_host_of(url)} returned invalid JSON: {exc}") from exc

    log.debug("fetched %s in %.2fs", _host_of(url), time.monotonic() - started)

    if cache_namespace:
        cache.set(cache_namespace, cache_key, data)
    return data


def _host_of(url: str) -> str:
    """Hostname only -- used in error messages so we never echo a full URL
    (which could contain an API key) into a log or an exception."""
    from urllib.parse import urlparse

    return urlparse(url).hostname or "unknown-host"
