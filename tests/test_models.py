"""Input validation and derived values."""

from __future__ import annotations

import datetime as dt

import pytest
from pydantic import ValidationError

from timemachine.models import CapsuleRequest


class TestCapsuleRequest:
    def test_accepts_a_normal_request(self, sample_request):
        assert sample_request.location == "Katy, Texas"
        assert sample_request.age_in_year == 10
        assert sample_request.theme_label == "saturday morning"

    def test_rejects_year_before_birth(self):
        with pytest.raises(ValidationError, match="weren't born"):
            CapsuleRequest(location="Katy, Texas", birthday=dt.date(2001, 3, 14), year=1995)

    def test_rejects_future_year(self):
        with pytest.raises(ValidationError):
            CapsuleRequest(
                location="Katy, Texas",
                birthday=dt.date(2001, 3, 14),
                year=dt.date.today().year + 5,
            )

    def test_rejects_year_before_data_coverage(self):
        with pytest.raises(ValidationError, match="between"):
            CapsuleRequest(location="Katy, Texas", birthday=dt.date(1920, 1, 1), year=1930)

    def test_rejects_future_birthday(self):
        with pytest.raises(ValidationError, match="future"):
            CapsuleRequest(
                location="Katy, Texas",
                birthday=dt.date.today() + dt.timedelta(days=1),
                year=2020,
            )

    def test_rejects_empty_location(self):
        with pytest.raises(ValidationError):
            CapsuleRequest(location="", birthday=dt.date(2001, 3, 14), year=2011)

    def test_custom_theme_requires_text(self):
        with pytest.raises(ValidationError, match="describe one"):
            CapsuleRequest(
                location="Katy, Texas", birthday=dt.date(2001, 3, 14), year=2011, theme="custom"
            )

    def test_cache_key_is_stable_and_distinct(self, sample_request):
        same = CapsuleRequest(**sample_request.model_dump())
        assert same.cache_key() == sample_request.cache_key()

        different = CapsuleRequest(**{**sample_request.model_dump(), "year": 2012})
        assert different.cache_key() != sample_request.cache_key()

    def test_age_uses_birth_year(self):
        request = CapsuleRequest(
            location="Leeds, UK", birthday=dt.date(1988, 12, 30), year=1999
        )
        assert request.age_in_year == 11
