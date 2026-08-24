"""
Inflation maths.

This runs in Python rather than in the model precisely so it can be tested, and
these numbers are checkable against any public inflation calculator.
"""

from __future__ import annotations

import pytest

from timemachine.errors import DataSourceError
from timemachine.tools.prices import convert_to_todays_dollars


class TestInflation:
    def test_converts_a_known_amount(self):
        """$1.00 in 2011 (CPI 224.9) -> 2025 (CPI 321.9) is about $1.43."""
        result = convert_to_todays_dollars(amount=1.00, from_year=2011, item="a candy bar")
        assert 1.40 <= result["now"]["amount_usd"] <= 1.46
        assert result["multiplier"] == pytest.approx(1.43, abs=0.02)

    def test_older_years_move_more(self):
        """A dollar in 1970 is worth far more today than a dollar in 2011."""
        old = convert_to_todays_dollars(amount=1.0, from_year=1970)
        recent = convert_to_todays_dollars(amount=1.0, from_year=2011)
        assert old["multiplier"] > recent["multiplier"] * 4

    def test_formats_for_display(self):
        result = convert_to_todays_dollars(amount=1.25, from_year=1987, item="a comic book")
        assert result["then"]["formatted"] == "$1.25"
        assert result["now"]["formatted"].startswith("$")
        assert "comic book" in result["plain_english"]

    def test_rejects_uncovered_year(self):
        with pytest.raises(DataSourceError, match="No CPI data"):
            convert_to_todays_dollars(amount=1.0, from_year=1850)

    def test_rejects_negative_amount(self):
        with pytest.raises(DataSourceError):
            convert_to_todays_dollars(amount=-5.0, from_year=2000)

    def test_current_year_is_a_no_op(self):
        from timemachine.tools.prices import _cpi_table

        latest = _cpi_table()["_latest_year"]
        result = convert_to_todays_dollars(amount=10.0, from_year=latest)
        assert result["multiplier"] == 1.0
