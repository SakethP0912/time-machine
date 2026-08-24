"""
Geocoding: turning "Katy, Texas" into coordinates.

Almost nothing else works without this. The weather archive needs lat/long, and
knowing the country lets the TV and chart tools pick the right region.

Source: Open-Meteo's geocoding API. Keyless, generous, no attribution required.
"""

from __future__ import annotations

from ..errors import DataSourceError
from ..http import get_json
from ..security import clean_place
from .base import registry

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"


@registry.register(
    name="geocode_place",
    description=(
        "Convert a place name into geographic coordinates. Returns latitude, longitude, "
        "the officially recognised name, the state/region, the country, the population, "
        "and the local timezone.\n\n"
        "Call this FIRST, before any other location-dependent tool -- get_historical_weather "
        "needs the coordinates this returns, and the population tells you whether you are "
        "dealing with a small town (where local detail will be thin) or a major city.\n\n"
        "Do not use this for a country or a whole state; it is built for cities, towns, and "
        "neighbourhoods. If the first result looks wrong, check the alternatives array -- "
        "many place names are duplicated across states and countries.\n\n"
        "Coverage: worldwide, based on the GeoNames database. Very small or recently renamed "
        "places may be missing."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "place": {
                "type": "string",
                "description": (
                    "City or town, ideally with its state or country for disambiguation. "
                    "Examples: 'Katy, Texas', 'Portland, Maine', 'Leeds, UK'. "
                    "Do not include a street address or ZIP code."
                ),
            }
        },
        "required": ["place"],
    },
)
def geocode_place(place: str) -> dict:
    """Look up coordinates for a place name. Cached forever -- towns don't move."""
    place = clean_place(place)
    data = get_json(
        GEOCODE_URL,
        params={"name": place, "count": 5, "language": "en", "format": "json"},
        cache_namespace="geocode",
    )

    results = data.get("results") or []
    if not results:
        raise DataSourceError(
            f"No place found matching {place!r}. Try adding the state or country."
        )

    best = results[0]
    return {
        "name": best.get("name"),
        "region": best.get("admin1"),
        "country": best.get("country"),
        "country_code": best.get("country_code"),
        "latitude": round(best["latitude"], 4),
        "longitude": round(best["longitude"], 4),
        "population": best.get("population"),
        "timezone": best.get("timezone"),
        "alternatives": [
            f"{r.get('name')}, {r.get('admin1')}, {r.get('country')}" for r in results[1:4]
        ],
    }
