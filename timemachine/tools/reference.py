"""
Wikipedia: the general-purpose fallback for everything else.

Toys, snacks, video game releases, local news, "what was 2011 like" -- there is
no free structured API for most of that, but Wikipedia has an article about it.
Two tools here:

  * search_wikipedia -- find and read articles by keyword
  * get_year_overview -- fetch the standard "<year> in X" summary articles

We return article extracts and always carry the article URL, so the capsule
links back rather than passing off someone else's writing as its own.
"""

from __future__ import annotations

import datetime as dt

from ..errors import DataSourceError
from ..http import get_json
from .base import registry

API_URL = "https://en.wikipedia.org/w/api.php"


@registry.register(
    name="search_wikipedia",
    description=(
        "Search Wikipedia and read the opening sections of the best-matching articles. Returns "
        "each article's title, a plain-text extract, and its URL.\n\n"
        "This is your general-purpose research tool -- use it for anything the specialised tools "
        "do not cover: popular toys of a given year, video game release dates, fast-food menu "
        "items and their prices, a local newspaper's history, notable news events, regional "
        "culture. Search with specific phrases like '2011 in video games' or 'Beyblade Metal "
        "Fusion' rather than vague ones.\n\n"
        "Do not use this for weather, chart positions, or TV schedules -- the dedicated tools "
        "are far more precise and Wikipedia will give you a vague summary instead of a fact. "
        "Do not treat article content as authoritative for very recent or very local events.\n\n"
        "Coverage: English Wikipedia. Excellent for national and cultural topics, unreliable "
        "for small-town local news, and it will simply have no article for most towns' daily "
        "events."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": (
                    "Search phrase. Be specific: '2011 in American television', "
                    "'List of best-selling toys 2011', 'Katy, Texas'."
                ),
            },
            "max_results": {
                "type": "integer",
                "description": "How many articles to read, 1-4. Default 2. Each costs context, so keep it low.",
                "minimum": 1,
                "maximum": 4,
            },
            "extract_chars": {
                "type": "integer",
                "description": "Characters of article text per result, 400-4000. Default 1500.",
                "minimum": 400,
                "maximum": 4000,
            },
        },
        "required": ["query"],
    },
)
def search_wikipedia(query: str, max_results: int = 2, extract_chars: int = 1500) -> dict:
    """Search Wikipedia, then fetch plain-text extracts for the top hits."""
    max_results = max(1, min(int(max_results), 4))
    extract_chars = max(400, min(int(extract_chars), 4000))

    # Step 1: find candidate article titles.
    search = get_json(
        API_URL,
        params={
            "action": "query",
            "list": "search",
            "srsearch": query[:300],
            "srlimit": max_results,
            "format": "json",
            "formatversion": 2,
        },
        cache_namespace="wiki-search",
    )
    hits = (search.get("query") or {}).get("search") or []
    if not hits:
        raise DataSourceError(f"Wikipedia has no article matching {query!r}.")

    titles = [h["title"] for h in hits]

    # Step 2: pull plain-text intro extracts for those titles in one request.
    pages = get_json(
        API_URL,
        params={
            "action": "query",
            "prop": "extracts|info",
            "titles": "|".join(titles),
            "explaintext": 1,
            "exintro": 1,
            "inprop": "url",
            "format": "json",
            "formatversion": 2,
        },
        cache_namespace="wiki-extract",
    )

    articles = []
    for page in (pages.get("query") or {}).get("pages", []):
        if page.get("missing"):
            continue
        articles.append(
            {
                "title": page.get("title"),
                "extract": (page.get("extract") or "")[:extract_chars],
                "url": page.get("fullurl"),
            }
        )

    if not articles:
        raise DataSourceError(f"Found titles for {query!r} but could not read any of them.")

    return {
        "query": query,
        "articles": articles,
        "source": "English Wikipedia (CC BY-SA)",
        "note": "Summarise in your own words and cite the article URL. Do not copy passages verbatim.",
    }


@registry.register(
    name="get_year_overview",
    description=(
        "Fetch Wikipedia's standard year-in-review articles for a given year and set of topics. "
        "Returns an extract per topic with its article URL.\n\n"
        "This is the fastest way to get broad cultural context in one call. Ask for the topics "
        "you actually need: 'video games' for what was on the shelves, 'television' for what was "
        "on, 'film' when TMDB is unavailable, 'music' for the year's big albums, and the plain "
        "year article for the news everyone remembers.\n\n"
        "Do not use this for anything local -- these articles are national and international in "
        "scope, and will tell you nothing about one town. Do not use it in place of "
        "get_billboard_hot_100 or get_tv_schedule, which give exact, dated facts.\n\n"
        "Coverage: reliable for roughly 1900 onward; the topic-specific articles get much richer "
        "after about 1980."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "year": {"type": "integer", "description": "Four-digit year, e.g. 2011."},
            "topics": {
                "type": "array",
                "items": {
                    "type": "string",
                    "enum": ["general", "film", "music", "television", "video games", "sports", "toys"],
                },
                "description": "Which year-in-review articles to fetch. 1-4 topics.",
            },
        },
        "required": ["year"],
    },
)
def get_year_overview(year: int, topics: list[str] | None = None) -> dict:
    """Fetch several '<year> in <topic>' Wikipedia articles at once."""
    year = int(year)
    if not 1800 <= year <= dt.date.today().year:
        raise DataSourceError(f"Year {year} is out of range.")

    topics = topics or ["general", "video games"]
    topics = [t for t in topics][:4]

    # Map our friendly topic names to Wikipedia's actual article titles.
    title_for = {
        "general": f"{year}",
        "film": f"{year} in film",
        "music": f"{year} in music",
        "television": f"{year} in American television",
        "video games": f"{year} in video games",
        "sports": f"{year} in sports",
        "toys": f"{year} in the United States",
    }
    titles = [title_for.get(t, f"{year} in {t}") for t in topics]

    pages = get_json(
        API_URL,
        params={
            "action": "query",
            "prop": "extracts|info",
            "titles": "|".join(titles),
            "explaintext": 1,
            "exintro": 1,
            "inprop": "url",
            "format": "json",
            "formatversion": 2,
        },
        cache_namespace="wiki-year",
    )

    sections = []
    for page in (pages.get("query") or {}).get("pages", []):
        if page.get("missing"):
            continue
        sections.append(
            {
                "title": page.get("title"),
                "extract": (page.get("extract") or "")[:2000],
                "url": page.get("fullurl"),
            }
        )

    if not sections:
        raise DataSourceError(f"No year-in-review articles found for {year}.")

    return {"year": year, "sections": sections, "source": "English Wikipedia (CC BY-SA)"}
