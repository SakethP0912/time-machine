"""
What was on the radio.

Billboard's own site can't be scraped politely, so we use a maintained public
dataset of Hot 100 charts on GitHub. It's plain JSON, one file per chart week,
keyless, and it goes back to the very first chart in August 1958.

We only ever surface chart POSITIONS and titles -- factual data -- and link back
to Billboard for the chart itself. No lyrics, no audio, nothing copyrighted.
"""

from __future__ import annotations

import datetime as dt

from ..errors import DataSourceError
from ..http import get_json
from ..timeframe import nearest_saturday
from .base import registry

HOT100_URL = "https://raw.githubusercontent.com/mhollingshead/billboard-hot-100/main/date/{date}.json"
ITUNES_SEARCH = "https://itunes.apple.com/search"


@registry.register(
    name="get_billboard_hot_100",
    description=(
        "Get the Billboard Hot 100 singles chart that was current on a given date. Returns the "
        "top N songs with their rank, title, artist, previous week's position, peak position, "
        "and how many weeks they had been on the chart.\n\n"
        "Weeks-on-chart and peak position are the interesting numbers here: a song in its 21st "
        "week at #1 was genuinely inescapable that year, while a song in week 2 was brand new. "
        "Use that to describe what the radio actually felt like.\n\n"
        "Charts are published weekly, dated to a Saturday. If you pass a Tuesday, this tool "
        "automatically snaps back to the chart that was current that day -- you do not need to "
        "do that yourself.\n\n"
        "Do not use this for album charts, genre charts, or non-US charts; it is the US Hot 100 "
        "singles chart only. Do not ask it for lyrics or audio -- it returns titles and rankings "
        "only.\n\n"
        "Coverage: 4 August 1958 to the present. Nothing before 1958 exists."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "date": {
                "type": "string",
                "description": "Any date, ISO 8601 YYYY-MM-DD. Snapped back to that week's chart.",
            },
            "limit": {
                "type": "integer",
                "description": "How many chart positions to return, 1-40. Default 10.",
                "minimum": 1,
                "maximum": 40,
            },
        },
        "required": ["date"],
    },
)
def get_billboard_hot_100(date: str, limit: int = 10) -> dict:
    """Fetch the Hot 100 for the chart week containing `date`."""
    try:
        day = dt.date.fromisoformat(date)
    except ValueError as exc:
        raise DataSourceError(f"Bad date {date!r}; expected YYYY-MM-DD.") from exc

    if day < dt.date(1958, 8, 4):
        raise DataSourceError("The Billboard Hot 100 did not exist before 4 August 1958.")

    limit = max(1, min(int(limit), 40))

    # Snap to the chart Saturday, then walk backwards a few weeks if that exact
    # file is missing (the dataset has occasional holidays and early gaps).
    chart_date = nearest_saturday(day)
    for attempt in range(4):
        candidate = chart_date - dt.timedelta(days=7 * attempt)
        data = get_json(
            HOT100_URL.format(date=candidate.isoformat()),
            cache_namespace="billboard",
            allow_404=True,
        )
        if data:
            entries = data.get("data", [])[:limit]
            return {
                "chart_date": data.get("date", candidate.isoformat()),
                "requested_date": date,
                "songs": [
                    {
                        "rank": e.get("this_week"),
                        "title": e.get("song"),
                        "artist": e.get("artist"),
                        "last_week": e.get("last_week"),
                        "peak": e.get("peak_position"),
                        "weeks_on_chart": e.get("weeks_on_chart"),
                    }
                    for e in entries
                ],
                "source": "Billboard Hot 100",
                "source_url": "https://www.billboard.com/charts/hot-100/",
            }

    raise DataSourceError(f"No Hot 100 chart found for the weeks around {date}.")


@registry.register(
    name="find_song_details",
    description=(
        "Look up release metadata for a specific song or album by name. Returns the artist, the "
        "album it appeared on, the release date, the genre, and a link to its store page.\n\n"
        "Use this to check WHEN something came out, which tells you whether a song was brand new "
        "and exciting or already two years old and playing at the roller rink. Useful for pinning "
        "down a song the user mentions in their own memory.\n\n"
        "Do not use this to discover what was popular -- get_billboard_hot_100 does that far "
        "better. Do not expect lyrics or audio; this returns metadata and a store link only.\n\n"
        "Coverage: the iTunes catalogue, which is broad for commercially released music from the "
        "1950s onward but thin for regional, indie, and non-Western releases."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Song or album title, optionally with the artist. e.g. 'Rolling in the Deep Adele'",
            },
            "limit": {
                "type": "integer",
                "description": "Number of matches to return, 1-5. Default 3.",
                "minimum": 1,
                "maximum": 5,
            },
        },
        "required": ["query"],
    },
)
def find_song_details(query: str, limit: int = 3) -> dict:
    """Search the iTunes catalogue for release metadata about a track."""
    limit = max(1, min(int(limit), 5))
    data = get_json(
        ITUNES_SEARCH,
        params={"term": query[:200], "entity": "song", "limit": limit, "country": "US"},
        cache_namespace="itunes",
    )
    results = data.get("results", [])
    if not results:
        raise DataSourceError(f"No catalogue match for {query!r}.")
    return {
        "matches": [
            {
                "title": r.get("trackName"),
                "artist": r.get("artistName"),
                "album": r.get("collectionName"),
                "released": (r.get("releaseDate") or "")[:10],
                "genre": r.get("primaryGenreName"),
                "url": r.get("trackViewUrl"),
            }
            for r in results
        ],
        "source": "Apple iTunes Search API",
    }
