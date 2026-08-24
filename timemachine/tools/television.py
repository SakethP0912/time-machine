"""
What was on TV that morning.

For the "Saturday morning cartoons" theme this is the whole ballgame. TVMaze
publishes a full daily broadcast schedule by country, so we can answer "what was
literally airing at 8am on that exact Saturday" rather than "cartoons that were
popular around then".

Source: TVMaze. Keyless, no attribution required, rate-limited politely.
"""

from __future__ import annotations

import datetime as dt

from ..errors import DataSourceError
from ..http import get_json
from .base import registry

SCHEDULE_URL = "https://api.tvmaze.com/schedule"
SHOW_SEARCH_URL = "https://api.tvmaze.com/search/shows"


@registry.register(
    name="get_tv_schedule",
    description=(
        "Get the television programmes that aired on a specific date in a specific country, "
        "optionally filtered to a time window. Returns each airing with its start time, episode "
        "title, show name, network, genres, and show type.\n\n"
        "This is the strongest single tool for a 'Saturday morning' capsule: filter to 06:00-12:00 "
        "and you get the actual cartoon block that was on that morning, network by network. "
        "Combine the network name with the genre to tell whether a child would plausibly have "
        "been watching it.\n\n"
        "Do not use this to ask what was popular during a whole year, and do not use it for "
        "streaming-only releases before about 2013 -- it indexes broadcast and cable schedules.\n\n"
        "Coverage: strong for US and UK broadcast/cable from roughly the mid-1990s onward, "
        "patchy before that, and thinner outside English-language markets. If the result is "
        "empty for an older date, say so as a gap rather than guessing at a line-up."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "date": {"type": "string", "description": "The broadcast date, ISO 8601 YYYY-MM-DD."},
            "country": {
                "type": "string",
                "description": "Two-letter ISO country code, uppercase. 'US', 'GB', 'CA'. Default 'US'.",
            },
            "start_hour": {
                "type": "integer",
                "description": "Earliest airtime to include, 0-23 local. Use 6 for a morning block.",
                "minimum": 0,
                "maximum": 23,
            },
            "end_hour": {
                "type": "integer",
                "description": "Latest airtime to include, 0-23 local. Use 12 for a morning block.",
                "minimum": 0,
                "maximum": 23,
            },
            "limit": {
                "type": "integer",
                "description": "Max airings to return, 1-40. Default 25.",
                "minimum": 1,
                "maximum": 40,
            },
        },
        "required": ["date"],
    },
)
def get_tv_schedule(
    date: str,
    country: str = "US",
    start_hour: int = 0,
    end_hour: int = 23,
    limit: int = 25,
) -> dict:
    """Fetch and filter one day's broadcast schedule."""
    try:
        dt.date.fromisoformat(date)
    except ValueError as exc:
        raise DataSourceError(f"Bad date {date!r}; expected YYYY-MM-DD.") from exc

    # Country codes come from model output, so validate rather than trust.
    country = (country or "US").upper()[:2]
    if not country.isalpha():
        raise DataSourceError("Country must be a two-letter ISO code, e.g. 'US'.")

    start_hour = max(0, min(int(start_hour), 23))
    end_hour = max(start_hour, min(int(end_hour), 23))
    limit = max(1, min(int(limit), 40))

    data = get_json(
        SCHEDULE_URL,
        params={"country": country, "date": date},
        cache_namespace="tvmaze-schedule",
    )
    if not isinstance(data, list) or not data:
        raise DataSourceError(
            f"No schedule data for {country} on {date}. TVMaze coverage thins out before ~1995."
        )

    airings = []
    for item in data:
        airtime = item.get("airtime") or ""
        if not airtime:
            continue
        try:
            hour = int(airtime.split(":")[0])
        except ValueError:
            continue
        if not (start_hour <= hour <= end_hour):
            continue

        show = item.get("show") or {}
        network = (show.get("network") or show.get("webChannel") or {}).get("name") or "unknown"
        airings.append(
            {
                "time": airtime,
                "show": show.get("name"),
                "episode": item.get("name"),
                "network": network,
                "genres": show.get("genres") or [],
                "type": show.get("type"),
                "url": show.get("officialSite") or show.get("url"),
            }
        )

    airings.sort(key=lambda a: a["time"])

    if not airings:
        raise DataSourceError(
            f"Schedule for {date} exists but nothing aired between {start_hour:02d}:00 "
            f"and {end_hour:02d}:00 in the index."
        )

    return {
        "date": date,
        "country": country,
        "window": f"{start_hour:02d}:00-{end_hour:02d}:00",
        "total_airings_that_day": len(data),
        "airings": airings[:limit],
        "source": "TVMaze",
        "source_url": "https://www.tvmaze.com/",
    }


@registry.register(
    name="find_tv_show",
    description=(
        "Look up a single television show by name. Returns its premiere and end dates, network, "
        "genres, runtime, official site, and a short summary.\n\n"
        "Use this to check whether a show the user remembers was actually on the air in the "
        "target year -- people misremember this constantly, and putting a show in a capsule two "
        "years before it premiered is exactly the kind of error that breaks the illusion.\n\n"
        "Do not use this to find out what was on at a given time; get_tv_schedule does that. "
        "This answers questions about one named show.\n\n"
        "Coverage: broad for English-language television of any era."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "name": {"type": "string", "description": "The show's title, e.g. 'Pokemon' or 'Recess'."}
        },
        "required": ["name"],
    },
)
def find_tv_show(name: str) -> dict:
    """Search TVMaze for one show's air dates and metadata."""
    data = get_json(
        SHOW_SEARCH_URL, params={"q": name[:100]}, cache_namespace="tvmaze-show"
    )
    if not data:
        raise DataSourceError(f"No show found matching {name!r}.")

    show = data[0].get("show", {})
    network = (show.get("network") or show.get("webChannel") or {}).get("name")
    return {
        "name": show.get("name"),
        "premiered": show.get("premiered"),
        "ended": show.get("ended"),
        "status": show.get("status"),
        "network": network,
        "genres": show.get("genres"),
        "runtime_minutes": show.get("runtime"),
        "url": show.get("officialSite") or show.get("url"),
        # The summary field contains HTML tags; strip them so the model isn't
        # handed markup it might echo into the capsule.
        "summary": _strip_tags(show.get("summary") or "")[:600],
        "source": "TVMaze",
    }


def _strip_tags(html: str) -> str:
    """Remove HTML tags from a summary string."""
    import re

    return re.sub(r"<[^>]+>", "", html).strip()
