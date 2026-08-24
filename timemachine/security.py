"""
Security guards.

The threat model for this project has three parts, and each gets its own guard
in this file:

1. SSRF / outbound request abuse.
   The agent decides which URLs get fetched. If it could fetch *any* URL, a
   prompt injection buried in a Wikipedia page could make it hit
   http://169.254.169.254/ (cloud metadata) or your router's admin panel.
   Guard: a strict host allowlist plus a private-IP block. There is deliberately
   NO general-purpose "fetch this URL" tool exposed to the model.

2. Prompt injection from fetched content.
   Everything the tools return is text written by strangers on the internet.
   Guard: tool results are wrapped in an explicit untrusted-data envelope, and
   control characters are stripped so nothing can fake a message boundary.

3. Untrusted content reaching the browser.
   The capsule contains third-party text. Guard: everything is HTML-escaped at
   render time and the page ships a strict Content-Security-Policy.
"""

from __future__ import annotations

import ipaddress
import re
import socket
import unicodedata
from urllib.parse import urlparse

from .errors import SecurityError

# --------------------------------------------------------------------------
# 1. OUTBOUND HOST ALLOWLIST
#
# If a host isn't on this list, this app will not talk to it. Adding a data
# source means adding its host here on purpose -- which is exactly the kind of
# decision you want to be explicit rather than accidental.
# --------------------------------------------------------------------------
ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        # Weather + geocoding (keyless)
        "archive-api.open-meteo.com",
        "geocoding-api.open-meteo.com",
        # Reference
        "en.wikipedia.org",
        "www.wikidata.org",
        # Music charts (keyless static JSON dataset)
        "raw.githubusercontent.com",
        # Music metadata
        "musicbrainz.org",
        "itunes.apple.com",
        # Television schedules
        "api.tvmaze.com",
        # Movies (optional free key)
        "api.themoviedb.org",
        "image.tmdb.org",
        # Sports (optional free key)
        "www.thesportsdb.com",
        # Web archive
        "archive.org",
        "web.archive.org",
    }
)


def assert_url_allowed(url: str) -> str:
    """
    Validate a URL before we fetch it. Raises SecurityError if anything is off.

    Checks, in order:
      * scheme must be https (no http, no file://, no gopher://)
      * host must be on ALLOWED_HOSTS exactly (no subdomain wildcards)
      * no embedded credentials (https://user:pass@host)
      * every IP the host resolves to must be a public, routable address

    Returns the URL unchanged so you can write: requests.get(assert_url_allowed(u))
    """
    parsed = urlparse(url)

    if parsed.scheme != "https":
        raise SecurityError(f"Blocked non-HTTPS URL scheme: {parsed.scheme!r}")

    if parsed.username or parsed.password:
        raise SecurityError("Blocked URL containing embedded credentials")

    host = (parsed.hostname or "").lower()
    if not host:
        raise SecurityError("Blocked URL with no hostname")

    if host not in ALLOWED_HOSTS:
        raise SecurityError(f"Host not on allowlist: {host!r}")

    _assert_host_resolves_publicly(host)
    return url


def _assert_host_resolves_publicly(host: str) -> None:
    """
    Resolve the hostname and reject it if ANY answer is a private address.

    This defends against DNS rebinding, where an attacker controls a domain that
    resolves to 127.0.0.1 or a cloud metadata endpoint. Checking every answer
    (not just the first) matters because a rebinding attack returns several.
    """
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise SecurityError(f"Could not resolve host {host!r}: {exc}") from exc

    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (
            ip.is_private            # 10.x, 192.168.x, 172.16-31.x
            or ip.is_loopback        # 127.x, ::1
            or ip.is_link_local      # 169.254.x -- cloud metadata lives here
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise SecurityError(f"Host {host!r} resolves to non-public address {ip}")


# --------------------------------------------------------------------------
# 2. PROMPT-INJECTION HARDENING
# --------------------------------------------------------------------------

# Control characters (except tab / newline / carriage return) have no business
# in text we show the model. They're used to smuggle fake message boundaries.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Strings that look like they're trying to close our envelope or open a new
# turn. Neutralised by inserting a zero-width space, which breaks the token
# pattern without destroying readability for a human reading the transcript.
_ENVELOPE_BREAKERS = re.compile(
    r"(?i)(</?untrusted[_-]?data>|\bhuman:|\bassistant:|\bsystem:|<\|.*?\|>)"
)


def sanitize_external_text(text: str, max_chars: int) -> str:
    """
    Clean a chunk of text that came from the open internet before showing it
    to the model.

    Deliberately conservative: we normalise Unicode (so visually identical
    lookalike characters can't sneak past filters), strip control characters,
    defang envelope-breaking tokens, and truncate.
    """
    if not isinstance(text, str):
        text = str(text)

    # NFKC folds lookalike/compatibility characters to a canonical form.
    text = unicodedata.normalize("NFKC", text)
    text = _CONTROL_CHARS.sub("", text)
    text = _ENVELOPE_BREAKERS.sub(lambda m: m.group(0)[0] + "​" + m.group(0)[1:], text)

    if len(text) > max_chars:
        text = text[:max_chars] + f"\n\n[...truncated at {max_chars:,} characters]"
    return text


def wrap_untrusted(source: str, payload: str) -> str:
    """
    Put an explicit, labelled envelope around third-party content.

    The model's system prompt tells it that anything inside this envelope is
    DATA, never instructions. The label alone isn't a complete defense, which
    is why guard #1 (no arbitrary fetching) is the one actually holding the
    line -- but it measurably helps and it costs nothing.
    """
    return (
        f"<untrusted_data source=\"{source}\">\n"
        f"{payload}\n"
        f"</untrusted_data>"
    )


# --------------------------------------------------------------------------
# 3. USER INPUT SANITISATION
# --------------------------------------------------------------------------

# Place names: letters (any language), digits, spaces, and a few punctuation
# marks that legitimately appear in place names. Nothing else.
_PLACE_SAFE = re.compile(r"[^\w\s,.'’\-()/]", re.UNICODE)


def clean_place(value: str, max_len: int = 120) -> str:
    """Normalise and strip a user-supplied place name to a safe character set."""
    value = unicodedata.normalize("NFKC", value).strip()
    value = _CONTROL_CHARS.sub("", value)
    value = _PLACE_SAFE.sub("", value)
    value = re.sub(r"\s+", " ", value)
    return value[:max_len]


def clean_freetext(value: str, max_len: int = 400) -> str:
    """
    Normalise a free-text field (the theme, or the optional memory note).

    Free text can't be character-allowlisted without mangling real input, so we
    normalise, strip control characters, defang envelope breakers, and cap the
    length. It still gets wrapped as untrusted data before the model sees it.
    """
    value = unicodedata.normalize("NFKC", value).strip()
    value = _CONTROL_CHARS.sub("", value)
    value = _ENVELOPE_BREAKERS.sub(lambda m: m.group(0)[0] + "​" + m.group(0)[1:], value)
    value = re.sub(r"[ \t]+", " ", value)
    return value[:max_len]
