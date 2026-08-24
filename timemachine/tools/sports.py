"""
Sports results.

TheSportsDB has a free tier with a public test key ('3') that covers major
leagues. It's occasionally flaky, so this tool is written to fail softly and let
the agent fall back on Wikipedia's season articles -- which are actually better
for "who won the World Series that year" anyway.

The reason sports matters in a nostalgia capsule: if you were ten in Houston in
2011, the Rangers going to the World Series is a shared memory with everyone
around you. It anchors the year socially, not just culturally.
"""

from __future__ import annotations

import datetime as dt

from ..config import settings
from ..errors import DataSourceError
from ..http import get_json
from .base import registry

# The free tier lives under a key-in-path URL. v1/json/{key}/...
EVENTS_DAY_URL = "https://www.thesportsdb.com/api/v1/json/{key}/eventsday.php"


@registry.register(
    name="get_sports_results",
    description=(
        "Get professional sports games that were played on a specific date, optionally filtered "
        "to one league. Returns each game with the two teams, the final score, and the round or "
        "week.\n\n"
        "Use this when the capsule's date falls in a season that would have mattered locally -- "
        "a hometown team's game is a shared memory in a way that a national news story is not. "
        "Pair it with a search_wikipedia call for the season's outcome to give the result its "
        "stakes ('they went on to win the pennant that October').\n\n"
        "Do not use this for college, amateur, or minor-league sport, and do not rely on it for "
        "anything before about 2000 -- coverage of older seasons is thin and often missing "
        "scores entirely. If it comes back empty, use search_wikipedia for the season instead "
        "and note the gap.\n\n"
        "Leagues with the best coverage: NFL, NBA, MLB, NHL, English Premier League."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "date": {"type": "string", "description": "The match date, ISO 8601 YYYY-MM-DD."},
            "league": {
                "type": "string",
                "description": (
                    "League name exactly as TheSportsDB spells it: 'NFL', 'NBA', 'MLB', 'NHL', "
                    "'English Premier League'. Omit to get every league that played that day."
                ),
            },
            "limit": {
                "type": "integer",
                "description": "Max games to return, 1-20. Default 8.",
                "minimum": 1,
                "maximum": 20,
            },
        },
        "required": ["date"],
    },
)
def get_sports_results(date: str, league: str = "", limit: int = 8) -> dict:
    """Fetch one day of professional fixtures and scores."""
    try:
        dt.date.fromisoformat(date)
    except ValueError as exc:
        raise DataSourceError(f"Bad date {date!r}; expected YYYY-MM-DD.") from exc

    limit = max(1, min(int(limit), 20))

    params: dict[str, str] = {"d": date}
    if league:
        params["l"] = league[:60]

    data = get_json(
        EVENTS_DAY_URL.format(key=settings.sportsdb_api_key),
        params=params,
        cache_namespace="sportsdb",
        allow_404=True,
    )

    events = (data or {}).get("events") or []
    if not events:
        raise DataSourceError(
            f"No indexed games for {date}"
            + (f" in {league}" if league else "")
            + ". Try search_wikipedia for the season instead."
        )

    games = []
    for event in events[:limit]:
        home_score, away_score = event.get("intHomeScore"), event.get("intAwayScore")
        games.append(
            {
                "league": event.get("strLeague"),
                "home": event.get("strHomeTeam"),
                "away": event.get("strAwayTeam"),
                "score": (
                    f"{home_score}-{away_score}"
                    if home_score is not None and away_score is not None
                    else "score not recorded"
                ),
                "round": event.get("intRound"),
                "season": event.get("strSeason"),
            }
        )

    return {
        "date": date,
        "games": games,
        "source": "TheSportsDB",
        "source_url": "https://www.thesportsdb.com/",
    }
