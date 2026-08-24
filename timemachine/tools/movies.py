"""
What was in theaters.

TMDB is by far the best source for this, and its API is free -- you just need a
(free) account to get a key. If no key is configured, the tool registers itself
as unavailable and the agent simply never sees it, falling back on Wikipedia's
"<year> in film" article instead. That graceful degradation is deliberate: the
project must work end to end with nothing but an Anthropic key.
"""

from __future__ import annotations

import datetime as dt

from ..config import settings
from ..errors import DataSourceError
from ..http import get_json
from .base import registry

DISCOVER_URL = "https://api.themoviedb.org/3/discover/movie"


@registry.register(
    name="get_movies_in_theaters",
    description=(
        "Find the films that were newly released and playing in cinemas around a given date. "
        "Returns each film's title, release date, a one-line overview, its audience rating, and "
        "a popularity score.\n\n"
        "Use the release dates to distinguish a film that had just opened that weekend (the one "
        "everybody was talking about) from one that had been out for two months. For a childhood "
        "capsule, weight family and animated releases more heavily than the highest-grossing "
        "adult drama.\n\n"
        "Do not use this for television, streaming originals, or home video releases. Do not use "
        "it to ask what a film was ABOUT in depth -- it returns a short overview only.\n\n"
        "Coverage: worldwide theatrical releases, strong from the 1970s onward and reasonable "
        "back to the 1930s. Regional and non-English releases are less completely indexed."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "date": {
                "type": "string",
                "description": "The date to centre the window on, ISO 8601 YYYY-MM-DD.",
            },
            "window_days": {
                "type": "integer",
                "description": (
                    "How many days before the date to include, 7-120. Default 45, which "
                    "approximates a typical theatrical run."
                ),
                "minimum": 7,
                "maximum": 120,
            },
            "region": {
                "type": "string",
                "description": "Two-letter ISO country code for release dates. Default 'US'.",
            },
            "limit": {
                "type": "integer",
                "description": "Max films to return, 1-15. Default 8.",
                "minimum": 1,
                "maximum": 15,
            },
        },
        "required": ["date"],
    },
    # Registered but hidden from the model unless a TMDB key exists.
    available=settings.has_tmdb,
)
def get_movies_in_theaters(
    date: str, window_days: int = 45, region: str = "US", limit: int = 8
) -> dict:
    """Query TMDB for films released in the window leading up to `date`."""
    if not settings.has_tmdb:
        raise DataSourceError("TMDB is not configured. Use Wikipedia's '<year> in film' instead.")

    try:
        day = dt.date.fromisoformat(date)
    except ValueError as exc:
        raise DataSourceError(f"Bad date {date!r}; expected YYYY-MM-DD.") from exc

    window_days = max(7, min(int(window_days), 120))
    limit = max(1, min(int(limit), 15))
    region = (region or "US").upper()[:2]

    data = get_json(
        DISCOVER_URL,
        params={
            "primary_release_date.gte": (day - dt.timedelta(days=window_days)).isoformat(),
            "primary_release_date.lte": day.isoformat(),
            "sort_by": "popularity.desc",
            "region": region,
            "include_adult": "false",
            "page": 1,
        },
        # TMDB accepts the v4 read token as a bearer header. Never logged --
        # logging_setup redacts Authorization headers if one ever leaks in.
        headers={"Authorization": f"Bearer {settings.tmdb_api_key}"}
        if settings.tmdb_api_key.startswith("ey")
        else {},
        cache_namespace="tmdb-discover",
    )

    results = (data or {}).get("results", [])
    if not results:
        raise DataSourceError(f"TMDB returned no releases in the {window_days} days before {date}.")

    return {
        "window": f"{(day - dt.timedelta(days=window_days)).isoformat()} to {date}",
        "region": region,
        "films": [
            {
                "title": film.get("title"),
                "released": film.get("release_date"),
                "overview": (film.get("overview") or "")[:300],
                "rating": film.get("vote_average"),
                "popularity": round(film.get("popularity", 0), 1),
                "url": f"https://www.themoviedb.org/movie/{film.get('id')}",
            }
            for film in results[:limit]
        ],
        "source": "The Movie Database (TMDB)",
        "source_url": "https://www.themoviedb.org/",
        "attribution": "This product uses the TMDB API but is not endorsed or certified by TMDB.",
    }
