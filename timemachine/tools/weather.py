"""
Historical weather for one specific day.

This is the single most powerful "you are there" detail in the whole capsule.
"It was 94 degrees and it rained in the afternoon" turns a generic summary into
a day someone actually lived through.

Source: Open-Meteo's ERA5 reanalysis archive. Keyless, worldwide, back to 1940.
"""

from __future__ import annotations

import datetime as dt

from ..errors import DataSourceError
from ..http import get_json
from .base import registry

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

# WMO weather interpretation codes -> plain English.
# The API returns a numeric code; a bare "code 61" means nothing to a reader.
WMO_CODES: dict[int, str] = {
    0: "clear sky",
    1: "mainly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "foggy",
    48: "freezing fog",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    56: "freezing drizzle",
    57: "heavy freezing drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    66: "freezing rain",
    67: "heavy freezing rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light rain showers",
    81: "rain showers",
    82: "violent rain showers",
    85: "light snow showers",
    86: "heavy snow showers",
    95: "thunderstorm",
    96: "thunderstorm with hail",
    99: "thunderstorm with heavy hail",
}


@registry.register(
    name="get_historical_weather",
    description=(
        "Look up the actual recorded weather for one specific past day at one specific "
        "location. Returns the high and low temperature in Fahrenheit, total precipitation "
        "in inches, and a plain-English sky condition for that day.\n\n"
        "Use this early -- real weather is what makes a reconstructed day feel concrete "
        "rather than generic, and it should shape the itinerary you write (nobody rides "
        "their bike to the pool in a thunderstorm).\n\n"
        "Do not use this to ask about a whole month, season, or year; it answers for exactly "
        "one date. Do not use it for today or the future -- this is a historical archive and "
        "the most recent few days are always missing.\n\n"
        "Coverage: worldwide, 1940 to roughly one week ago. The data is reanalysis on a "
        "9-25km grid, so it describes the area around a town rather than one street corner."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "latitude": {
                "type": "number",
                "description": "Decimal degrees, -90 to 90. Get this from geocode_place.",
            },
            "longitude": {
                "type": "number",
                "description": "Decimal degrees, -180 to 180. Get this from geocode_place.",
            },
            "date": {
                "type": "string",
                "description": "The exact day, ISO 8601 format: YYYY-MM-DD. Example: 2011-06-11",
            },
        },
        "required": ["latitude", "longitude", "date"],
    },
)
def get_historical_weather(latitude: float, longitude: float, date: str) -> dict:
    """Fetch one day of archived weather and translate it into readable English."""
    # Validate the inputs ourselves -- these came from model output, and a bad
    # value here would otherwise surface as a confusing upstream 400.
    try:
        day = dt.date.fromisoformat(date)
    except ValueError as exc:
        raise DataSourceError(f"Bad date {date!r}; expected YYYY-MM-DD.") from exc

    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise DataSourceError("Coordinates out of range.")

    if day > dt.date.today() - dt.timedelta(days=5):
        raise DataSourceError(
            "The weather archive lags about 5 days behind today. Pick an earlier date."
        )
    if day.year < 1940:
        raise DataSourceError("The weather archive starts in 1940.")

    data = get_json(
        ARCHIVE_URL,
        params={
            "latitude": latitude,
            "longitude": longitude,
            "start_date": date,
            "end_date": date,
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code",
            "temperature_unit": "fahrenheit",
            "precipitation_unit": "inch",
            "timezone": "auto",
        },
        cache_namespace="weather",
    )

    daily = data.get("daily") or {}
    if not daily.get("time"):
        raise DataSourceError(f"No weather data recorded for {date} at that location.")

    def first(key: str):
        """Pull the first (and only) value from a daily array, tolerating nulls."""
        values = daily.get(key) or [None]
        return values[0]

    code = first("weather_code")
    conditions = WMO_CODES.get(int(code), "unknown conditions") if code is not None else "unknown"
    high, low = first("temperature_2m_max"), first("temperature_2m_min")
    precip = first("precipitation_sum")

    return {
        "date": date,
        "weekday": day.strftime("%A"),
        "high_f": high,
        "low_f": low,
        "precipitation_in": precip,
        "conditions": conditions,
        "summary": _describe(high, low, precip, conditions),
        "source": "Open-Meteo ERA5 reanalysis archive (open-meteo.com)",
    }


def _describe(high, low, precip, conditions: str) -> str:
    """Compose a one-sentence human summary from the raw numbers."""
    parts = []
    if high is not None and low is not None:
        parts.append(f"High {high:.0f}°F, low {low:.0f}°F")
    parts.append(conditions.capitalize())
    if precip:
        if precip >= 0.5:
            parts.append(f"a wet day -- {precip:.2f} inches of rain")
        elif precip > 0.01:
            parts.append(f"a trace of rain ({precip:.2f} in)")
    else:
        parts.append("dry")
    return ", ".join(parts) + "."
