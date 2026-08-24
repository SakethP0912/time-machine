"""
Typed data models for everything that crosses a boundary.

Pydantic does three jobs here:
  1. Validates and coerces user input at the edge (the web form / CLI args), so
     nothing downstream has to re-check that the year is a number.
  2. Gives the agent a precise output schema to fill in, which is what turns a
     chatty essay into structured data we can render reliably.
  3. Documents the shape of the app better than any comment could.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .config import settings
from .security import clean_freetext, clean_place

# The four themes from the product sketch, plus "custom" so free text works too.
ThemeName = Literal[
    "saturday_morning",
    "summer_vacation",
    "middle_school",
    "school_night",
    "holiday_break",
    "birthday",
    "custom",
]


# ==========================================================================
# INPUT
# ==========================================================================


class CapsuleRequest(BaseModel):
    """
    What the user submits: location, birthday, theme, year.

    Everything else the app needs (their age that year, a concrete calendar
    date, the era's visual style) is derived from these four.
    """

    location: str = Field(
        ...,
        min_length=2,
        max_length=120,
        description="Where they were. City + state/country, e.g. 'Katy, Texas'.",
    )
    birthday: dt.date = Field(
        ...,
        description="Their date of birth. Used only to compute their age in the target year.",
    )
    year: int = Field(
        ...,
        description="The year to travel back to.",
    )
    theme: ThemeName = Field(
        default="saturday_morning",
        description="Which slice of that year to reconstruct.",
    )
    custom_theme: str = Field(
        default="",
        max_length=200,
        description="Free-text theme, used when theme == 'custom'.",
    )
    memory: str = Field(
        default="",
        max_length=400,
        description="Optional: a specific memory to build the capsule around.",
    )
    exact_date: dt.date | None = Field(
        default=None,
        description=(
            "Optional: pin the capsule to one exact day. Leave this out and a plausible "
            "date is chosen from the theme -- a real Saturday for 'saturday morning', a "
            "day in the school break for 'summer vacation', and so on. Set it when you "
            "remember the actual date."
        ),
    )

    # ---- validators ------------------------------------------------------

    @field_validator("location")
    @classmethod
    def _clean_location(cls, v: str) -> str:
        """Strip anything that isn't plausibly part of a place name."""
        cleaned = clean_place(v)
        if len(cleaned) < 2:
            raise ValueError("Location must be a real place name, e.g. 'Katy, Texas'")
        return cleaned

    @field_validator("custom_theme", "memory")
    @classmethod
    def _clean_text(cls, v: str) -> str:
        """Normalise free text and defang prompt-injection markers."""
        return clean_freetext(v)

    @field_validator("year")
    @classmethod
    def _check_year(cls, v: int) -> int:
        """Keep the year inside the range our data sources actually cover."""
        if not settings.min_year <= v <= settings.max_year:
            raise ValueError(
                f"Year must be between {settings.min_year} and {settings.max_year} "
                f"(historical data thins out badly before {settings.min_year})"
            )
        if v > dt.date.today().year:
            raise ValueError("This is a time machine, not a crystal ball -- pick a past year.")
        return v

    @field_validator("birthday")
    @classmethod
    def _check_birthday(cls, v: dt.date) -> dt.date:
        """Sanity-check the birthday against the calendar."""
        if v > dt.date.today():
            raise ValueError("Birthday cannot be in the future")
        if v.year < 1900:
            raise ValueError("Birthday must be after 1900")
        return v

    @model_validator(mode="after")
    def _check_consistency(self) -> "CapsuleRequest":
        """Cross-field checks that need more than one value to evaluate."""
        if self.year < self.birthday.year:
            raise ValueError(
                f"You weren't born until {self.birthday.year} -- pick {self.birthday.year} or later."
            )
        if self.theme == "custom" and not self.custom_theme:
            raise ValueError("Choose a theme, or pick 'custom' and describe one.")
        if self.exact_date is not None and self.exact_date.year != self.year:
            raise ValueError(
                f"The exact date you gave is in {self.exact_date.year}, but you asked for {self.year}."
            )
        return self

    # ---- derived values --------------------------------------------------

    @property
    def age_in_year(self) -> int:
        """
        How old they were during the target year.

        Uses their birthday within that year, so someone born in December is
        correctly reported as the younger age for most of it.
        """
        return self.year - self.birthday.year

    @property
    def theme_label(self) -> str:
        """Human-readable theme string for prompts and headings."""
        if self.theme == "custom":
            return self.custom_theme
        return self.theme.replace("_", " ")

    def cache_key(self) -> str:
        """Stable identity for this request, used to reuse a generated capsule."""
        return "|".join(
            [
                self.location.lower(),
                self.birthday.isoformat(),
                str(self.year),
                self.theme,
                self.custom_theme.lower(),
                self.memory.lower(),
                self.exact_date.isoformat() if self.exact_date else "",
            ]
        )


# ==========================================================================
# OUTPUT
#
# This is the schema the agent is required to fill in. Each section maps
# one-to-one to a block on the rendered capsule page.
# ==========================================================================


class Citation(BaseModel):
    """Where a fact came from. Every section carries its own list."""

    label: str = Field(..., max_length=160, description="Human-readable source name.")
    url: str = Field(default="", max_length=500, description="Link to the source.")


class ChartEntry(BaseModel):
    """One row of a music chart."""

    rank: int
    title: str = Field(..., max_length=200)
    artist: str = Field(..., max_length=200)


class MediaItem(BaseModel):
    """A movie, a TV show, a game, a toy -- anything with a name and a note."""

    title: str = Field(..., max_length=200)
    detail: str = Field(default="", max_length=400, description="One line of context.")
    url: str = Field(default="", max_length=500)


class PriceItem(BaseModel):
    """
    One 'what things cost' row.

    then_price is the historical figure; now_equivalent is that figure adjusted
    to today's dollars. The adjustment is computed in Python from CPI data, not
    guessed by the model.
    """

    item: str = Field(..., max_length=120)
    then_price: str = Field(..., max_length=40)
    now_equivalent: str = Field(default="", max_length=40)
    note: str = Field(default="", max_length=200)


class ItineraryBeat(BaseModel):
    """One moment in the generated 'day in your life' timeline."""

    time: str = Field(..., max_length=30, description="e.g. '7:15 AM'")
    title: str = Field(..., max_length=120)
    description: str = Field(..., max_length=800)


class WeatherSnapshot(BaseModel):
    """The actual recorded weather for the anchor date."""

    date: str = ""
    high_f: float | None = None
    low_f: float | None = None
    precipitation_in: float | None = None
    conditions: str = ""
    summary: str = Field(default="", max_length=400)


class Capsule(BaseModel):
    """
    The finished time capsule -- the agent's complete structured output.

    Section names mirror the product sketch: your time capsule, what was
    playing, what everyone was talking about, what things cost, your Saturday
    adventure.
    """

    # --- header ---
    headline: str = Field(..., max_length=160, description="A one-line title for the capsule.")
    anchor_date: str = Field(..., description="The specific date reconstructed (YYYY-MM-DD).")
    location_resolved: str = Field(default="", max_length=200)
    age: int = 0
    scene_setting: str = Field(
        ...,
        max_length=2000,
        description="2-3 paragraphs putting the reader back in that moment.",
    )

    # --- your time capsule ---
    weather: WeatherSnapshot = Field(default_factory=WeatherSnapshot)
    local_news: list[MediaItem] = Field(default_factory=list)

    # --- what was playing ---
    top_songs: list[ChartEntry] = Field(default_factory=list)
    movies_in_theaters: list[MediaItem] = Field(default_factory=list)
    tv_that_morning: list[MediaItem] = Field(default_factory=list)

    # --- what everyone was talking about ---
    headlines: list[MediaItem] = Field(default_factory=list)
    toys_and_games: list[MediaItem] = Field(default_factory=list)
    sports: list[MediaItem] = Field(default_factory=list)

    # --- what things cost ---
    prices: list[PriceItem] = Field(default_factory=list)

    # --- your adventure ---
    itinerary: list[ItineraryBeat] = Field(default_factory=list)

    # --- provenance ---
    citations: list[Citation] = Field(default_factory=list)
    gaps: list[str] = Field(
        default_factory=list,
        description="Things the agent could NOT verify. Honesty beats a pretty gap-free page.",
    )

    # --- metadata filled in by the app, not the model ---
    generated_at: str = ""
    era_style: str = "modern"
    request_echo: dict = Field(default_factory=dict)
