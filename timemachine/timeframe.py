"""
Turning "2011, Saturday morning" into an actual calendar date.

This is the quiet piece of logic that makes the whole thing work. Almost every
good data source (weather archives, TV schedules, Billboard charts, newspaper
front pages) answers questions about ONE SPECIFIC DAY. A theme like "summer
vacation" has to become a real date before any of them can help.

Two properties matter here:

  * Plausibility -- "Saturday morning" must land on an actual Saturday in that
    year, and "summer vacation" must land in the school break, not in March.
  * Determinism -- the same inputs must always produce the same date, so a
    re-run gives the same capsule and the cache actually hits. We seed the RNG
    from the request itself rather than from the clock.
"""

from __future__ import annotations

import calendar
import datetime as dt
import hashlib
import random

from .models import CapsuleRequest

# Weekday constants (Python: Monday = 0 ... Sunday = 6)
SATURDAY = 5
SUNDAY = 6


def _seeded_rng(request: CapsuleRequest) -> random.Random:
    """
    Build a random number generator seeded from the request itself.

    Same request -> same seed -> same "random" date, every time. This gives the
    variety of a random pick with the reproducibility of a fixed one.
    """
    digest = hashlib.sha256(request.cache_key().encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def _all_dates_in(year: int, months: tuple[int, ...], weekdays: tuple[int, ...] | None = None) -> list[dt.date]:
    """List every date in the given months of the year, optionally filtered by weekday."""
    out: list[dt.date] = []
    for month in months:
        days_in_month = calendar.monthrange(year, month)[1]
        for day in range(1, days_in_month + 1):
            date = dt.date(year, month, day)
            if weekdays is None or date.weekday() in weekdays:
                out.append(date)
    return out


def resolve_anchor_date(request: CapsuleRequest) -> dt.date:
    """
    Pick the single concrete date this capsule reconstructs.

    Theme -> rules:
      saturday_morning : any Saturday in the year
      summer_vacation  : a weekday in late June / July / early August
      middle_school    : a school-day weekday in Sep-Nov or Feb-Apr
      school_night     : a Sunday-Thursday evening during term time
      holiday_break    : late December
      birthday         : their actual birthday that year
      custom           : any day of the year

    If the user pinned an exact date, that wins over all of it -- someone who
    remembers the actual day should get the actual day.

    If the year is the current year we clamp to at least a week ago, because the
    weather archive lags real time by several days.
    """
    # An explicitly pinned date short-circuits everything below.
    if request.exact_date is not None:
        return _clamp_to_past(request.exact_date)

    year = request.year

    if request.theme == "birthday":
        # Handle a Feb-29 birthday in a non-leap year by sliding to Mar 1.
        try:
            candidate = dt.date(year, request.birthday.month, request.birthday.day)
        except ValueError:
            candidate = dt.date(year, 3, 1)
        return _clamp_to_past(candidate)

    rng = _seeded_rng(request)

    if request.theme == "saturday_morning":
        pool = _all_dates_in(year, tuple(range(1, 13)), (SATURDAY,))
    elif request.theme == "summer_vacation":
        # Mid-June through mid-August, the real shape of a US school summer.
        pool = [d for d in _all_dates_in(year, (6, 7, 8)) if not (d.month == 6 and d.day < 10) and not (d.month == 8 and d.day > 20)]
    elif request.theme == "middle_school":
        # Term-time weekdays, avoiding the winter holidays entirely.
        pool = [d for d in _all_dates_in(year, (2, 3, 4, 9, 10, 11)) if d.weekday() < 5]
    elif request.theme == "school_night":
        pool = [d for d in _all_dates_in(year, (1, 2, 3, 4, 9, 10, 11)) if d.weekday() in (SUNDAY, 0, 1, 2, 3)]
    elif request.theme == "holiday_break":
        pool = _all_dates_in(year, (12,))
        pool = [d for d in pool if d.day >= 18]
    else:  # custom -- anything goes
        pool = _all_dates_in(year, tuple(range(1, 13)))

    if not pool:  # defensive: should be unreachable
        pool = [dt.date(year, 6, 15)]

    return _clamp_to_past(rng.choice(pool))


def _clamp_to_past(candidate: dt.date) -> dt.date:
    """
    Make sure the date is comfortably in the past.

    Open-Meteo's archive lags about 5 days behind real time, so we pull anything
    too recent back to 10 days ago and keep the whole pipeline in known-good
    territory.
    """
    cutoff = dt.date.today() - dt.timedelta(days=10)
    return min(candidate, cutoff)


def nearest_saturday(date: dt.date) -> dt.date:
    """
    Snap a date back to the Saturday on or before it.

    Billboard publishes weekly charts dated to a Saturday, so a Tuesday lookup
    has to walk backwards to find the chart that was current that day.
    """
    return date - dt.timedelta(days=(date.weekday() - SATURDAY) % 7)


def era_style(year: int) -> str:
    """
    Map a year to a visual era, used to skin the rendered capsule page.

    Purely cosmetic, but it's a big part of why the output feels like a
    time machine instead of a report.
    """
    if year < 1960:
        return "midcentury"
    if year < 1970:
        return "sixties"
    if year < 1980:
        return "seventies"
    if year < 1990:
        return "eighties"
    if year < 2000:
        return "nineties"
    if year < 2010:
        return "y2k"
    if year < 2020:
        return "twenty-tens"
    return "modern"


def describe_timeframe(request: CapsuleRequest, anchor: dt.date) -> str:
    """A single sentence describing the target moment, used in prompts."""
    return (
        f"{anchor.strftime('%A, %B %-d, %Y')} in {request.location} -- "
        f"a '{request.theme_label}' when they were {request.age_in_year} years old"
    )
