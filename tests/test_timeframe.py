"""
Theme -> date resolution.

Two properties matter: the date must be plausible for the theme, and the same
request must always produce the same date.
"""

from __future__ import annotations

import datetime as dt

from timemachine.models import CapsuleRequest
from timemachine.timeframe import era_style, nearest_saturday, resolve_anchor_date


def _request(**overrides) -> CapsuleRequest:
    base = {"location": "Katy, Texas", "birthday": dt.date(2001, 3, 14), "year": 2011}
    return CapsuleRequest(**{**base, **overrides})


class TestAnchorDate:
    def test_saturday_theme_lands_on_a_saturday(self):
        for year in (1985, 1999, 2011, 2019):
            date = resolve_anchor_date(_request(year=year, birthday=dt.date(1980, 1, 1)))
            assert date.weekday() == 5, f"{date} is not a Saturday"

    def test_summer_theme_lands_in_summer(self):
        date = resolve_anchor_date(_request(theme="summer_vacation"))
        assert date.month in (6, 7, 8)

    def test_school_theme_avoids_weekends(self):
        date = resolve_anchor_date(_request(theme="middle_school"))
        assert date.weekday() < 5
        assert date.month not in (6, 7, 8, 12)

    def test_birthday_theme_uses_their_birthday(self):
        date = resolve_anchor_date(_request(theme="birthday"))
        assert (date.month, date.day) == (3, 14)

    def test_leap_day_birthday_does_not_crash(self):
        date = resolve_anchor_date(
            _request(theme="birthday", birthday=dt.date(2000, 2, 29), year=2011)
        )
        assert date.year == 2011

    def test_is_deterministic(self):
        request = _request()
        assert resolve_anchor_date(request) == resolve_anchor_date(request)

    def test_different_inputs_give_different_dates(self):
        a = resolve_anchor_date(_request(location="Katy, Texas"))
        b = resolve_anchor_date(_request(location="Leeds, UK"))
        assert a != b

    def test_never_returns_a_date_too_recent_for_the_archive(self):
        this_year = dt.date.today().year
        date = resolve_anchor_date(_request(year=this_year, birthday=dt.date(1990, 1, 1)))
        assert date <= dt.date.today() - dt.timedelta(days=9)


class TestHelpers:
    def test_nearest_saturday_snaps_backwards(self):
        # 2011-06-15 was a Wednesday; the chart week began Saturday the 11th.
        assert nearest_saturday(dt.date(2011, 6, 15)) == dt.date(2011, 6, 11)

    def test_nearest_saturday_is_idempotent(self):
        saturday = dt.date(2011, 6, 11)
        assert nearest_saturday(saturday) == saturday

    def test_era_style_maps_decades(self):
        assert era_style(1987) == "eighties"
        assert era_style(1996) == "nineties"
        assert era_style(2011) == "twenty-tens"


class TestExactDatePin:
    """An explicitly pinned date overrides the theme's date selection."""

    def test_pinned_date_wins(self):
        request = _request(exact_date=dt.date(2011, 6, 11))
        assert resolve_anchor_date(request) == dt.date(2011, 6, 11)

    def test_pinned_date_ignores_the_theme(self):
        """A Tuesday pin stays a Tuesday even under the 'Saturday morning' theme."""
        request = _request(theme="saturday_morning", exact_date=dt.date(2011, 6, 14))
        assert resolve_anchor_date(request).weekday() == 1

    def test_pinned_date_must_match_the_year(self):
        import pytest
        from pydantic import ValidationError

        with pytest.raises(ValidationError, match="but you asked for"):
            _request(year=2011, exact_date=dt.date(2012, 6, 11))

    def test_pinned_date_still_clamped_away_from_today(self):
        today = dt.date.today()
        request = _request(year=today.year, birthday=dt.date(1990, 1, 1), exact_date=today)
        assert resolve_anchor_date(request) < today

    def test_pin_changes_the_cache_key(self):
        assert _request(exact_date=dt.date(2011, 6, 11)).cache_key() != _request().cache_key()
