"""
Period-accurate websites, via the Internet Archive's Wayback Machine.

This is the detail that makes people gasp: a working link to what nick.com or
the local newspaper's homepage actually looked like on the morning in question.

Security note -- this tool takes a DOMAIN, not a URL, and refuses anything that
isn't a plain hostname. That matters: a tool that accepted arbitrary URLs would
hand the model (and therefore anyone who can get text in front of the model) a
general-purpose request forger. The Wayback API host itself is on the allowlist
in security.py; the domain being *looked up* never becomes a host we connect to.
"""

from __future__ import annotations

import datetime as dt
import re

from ..errors import DataSourceError
from ..http import get_json
from .base import registry

AVAILABILITY_URL = "https://archive.org/wayback/available"

# A conservative hostname pattern: labels of letters/digits/hyphens joined by
# dots, with a final label that must be at least two LETTERS. No scheme, no
# path, no port, no credentials.
#
# The trailing-letters rule matters more than it looks: without it, "169.254.169.254"
# is a valid match, and a bare IP would sail through into the Wayback lookup.
# We block bare IPs outright below as well -- belt and braces.
_DOMAIN_RE = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))*\.[a-z]{2,63}$")
_BARE_IPV4_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


@registry.register(
    name="find_archived_website",
    description=(
        "Find an archived snapshot of a website as it looked on or near a given date, using the "
        "Internet Archive's Wayback Machine. Returns a direct link to the archived page and the "
        "exact timestamp of the snapshot.\n\n"
        "Use this for two or three sites that would have mattered to the person that day: the "
        "network that aired their cartoons (nick.com, cartoonnetwork.com), a toy or game brand "
        "they mention, their local newspaper, or a store they would have gone to. A working link "
        "to the real 2011 homepage is the single most evocative thing you can put in a capsule.\n\n"
        "Do not pass a full URL, a path, or anything with a scheme -- pass a bare domain like "
        "'nick.com'. Do not use this to read a page's contents; it returns a link for the reader "
        "to click, not the page text. Always check the returned timestamp: if the closest "
        "snapshot is years away from the target date it is not period-accurate and you should "
        "leave it out.\n\n"
        "Coverage: the Wayback Machine began crawling in 1996 and its coverage of small sites is "
        "sporadic. Expect misses, and treat a miss as a gap rather than a problem."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "domain": {
                "type": "string",
                "description": (
                    "A bare hostname with no scheme and no path. Correct: 'nick.com', "
                    "'www.cartoonnetwork.com'. Incorrect: 'https://nick.com/shows'."
                ),
            },
            "date": {
                "type": "string",
                "description": "The date you want the snapshot closest to, ISO 8601 YYYY-MM-DD.",
            },
        },
        "required": ["domain", "date"],
    },
)
def find_archived_website(domain: str, date: str) -> dict:
    """Ask the Wayback Machine for the snapshot closest to a date."""
    domain = (domain or "").strip().lower()

    # Reject anything that isn't a bare hostname. This is the security boundary
    # for this tool -- keep it strict.
    if _BARE_IPV4_RE.match(domain) or not _DOMAIN_RE.match(domain) or len(domain) > 253:
        raise DataSourceError(
            f"{domain!r} is not a bare domain. Pass something like 'nick.com' "
            "with no scheme, path, port, or query string."
        )

    try:
        day = dt.date.fromisoformat(date)
    except ValueError as exc:
        raise DataSourceError(f"Bad date {date!r}; expected YYYY-MM-DD.") from exc

    data = get_json(
        AVAILABILITY_URL,
        params={"url": domain, "timestamp": day.strftime("%Y%m%d")},
        cache_namespace="wayback",
    )

    closest = ((data or {}).get("archived_snapshots") or {}).get("closest") or {}
    if not closest.get("available"):
        raise DataSourceError(f"The Wayback Machine has no snapshot of {domain} near {date}.")

    stamp = closest.get("timestamp", "")
    try:
        snapshot_date = dt.datetime.strptime(stamp, "%Y%m%d%H%M%S").date()
        days_off = abs((snapshot_date - day).days)
    except ValueError:
        snapshot_date, days_off = None, None

    return {
        "domain": domain,
        "requested_date": date,
        "snapshot_date": snapshot_date.isoformat() if snapshot_date else stamp,
        "days_from_target": days_off,
        "url": closest.get("url"),
        # Spell out the judgement call so the model doesn't have to infer it.
        "period_accurate": days_off is not None and days_off <= 120,
        "source": "Internet Archive Wayback Machine",
    }
