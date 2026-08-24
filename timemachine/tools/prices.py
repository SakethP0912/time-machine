"""
What things cost.

Two halves:

  * The maths -- inflation adjustment -- is done HERE, in Python, from a local
    table of official CPI figures. Language models are unreliable at arithmetic
    and this is a number people will actually check. Doing it in code means the
    "$1.29 then is $1.80 today" line is always right.
  * The facts -- what a comic book or a movie ticket actually cost in 1987 --
    come from Wikipedia via the reference tools. The model researches the
    historical price, then calls this tool to convert it.

CPI-U annual averages come from the U.S. Bureau of Labor Statistics and are
public domain. They ship with the project so this works offline and never needs
a key.
"""

from __future__ import annotations

import datetime as dt
import json
from functools import lru_cache
from pathlib import Path

from ..config import PACKAGE_DIR
from ..errors import DataSourceError
from .base import registry

CPI_PATH: Path = PACKAGE_DIR / "data" / "cpi_us.json"


@lru_cache(maxsize=1)
def _cpi_table() -> dict:
    """Load and cache the CPI table from disk (read once per process)."""
    try:
        return json.loads(CPI_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DataSourceError(f"Could not load the CPI table: {exc}") from exc


@registry.register(
    name="convert_to_todays_dollars",
    description=(
        "Convert a US dollar amount from a past year into its equivalent in today's dollars, "
        "using official Consumer Price Index data. Returns the original amount, the converted "
        "amount, the multiplier, and the total percentage increase.\n\n"
        "Use this for EVERY historical price you put in the capsule. Research the actual "
        "historical price first (search_wikipedia is good for things like the price of a cinema "
        "ticket, a gallon of petrol, or a comic book in a given year), then run it through this "
        "tool. Do not do this arithmetic yourself -- inflation maths is exactly the kind of "
        "calculation that looks right and is wrong, and a reader will check it.\n\n"
        "Do not use this for currencies other than US dollars, and do not use it to look prices "
        "up -- it only converts a figure you already have.\n\n"
        "Coverage: 1940 to the most recent completed year, US CPI-U (1982-84 = 100), from the "
        "Bureau of Labor Statistics."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "amount": {
                "type": "number",
                "description": "The historical price in US dollars. e.g. 1.25 for $1.25.",
            },
            "from_year": {
                "type": "integer",
                "description": "The year that price was paid, four digits. e.g. 1987.",
            },
            "item": {
                "type": "string",
                "description": "What was bought, for the label. e.g. 'a movie ticket'. Optional.",
            },
        },
        "required": ["amount", "from_year"],
    },
)
def convert_to_todays_dollars(amount: float, from_year: int, item: str = "") -> dict:
    """Adjust a dollar amount for inflation using CPI-U annual averages."""
    table = _cpi_table()
    index = table["index"]
    latest_year = int(table["_latest_year"])

    try:
        amount = float(amount)
        from_year = int(from_year)
    except (TypeError, ValueError) as exc:
        raise DataSourceError("amount must be a number and from_year a four-digit year.") from exc

    if amount < 0:
        raise DataSourceError("Amount cannot be negative.")

    from_key = str(from_year)
    if from_key not in index:
        available = f"{min(index)}-{max(index)}"
        raise DataSourceError(f"No CPI data for {from_year}. Available years: {available}.")

    then_cpi = index[from_key]
    now_cpi = index[str(latest_year)]
    multiplier = now_cpi / then_cpi
    converted = amount * multiplier

    return {
        "item": item or "that",
        "then": {"year": from_year, "amount_usd": round(amount, 2), "formatted": f"${amount:,.2f}"},
        "now": {
            "year": latest_year,
            "amount_usd": round(converted, 2),
            "formatted": f"${converted:,.2f}",
        },
        "multiplier": round(multiplier, 2),
        "percent_increase": round((multiplier - 1) * 100, 1),
        "plain_english": (
            f"{item or 'That'} cost ${amount:,.2f} in {from_year}, "
            f"which is about ${converted:,.2f} in {latest_year} money "
            f"({multiplier:.1f}x)."
        ),
        "source": "U.S. Bureau of Labor Statistics, CPI-U annual averages",
        "source_url": "https://www.bls.gov/cpi/",
    }
