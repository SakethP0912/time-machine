"""
Shared test fixtures.

The whole suite runs offline and without an API key. Anything that would hit
the network or the Anthropic API is faked, so `pytest` is fast, free, and safe
to run in CI.
"""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pytest

# Make the package importable without installing it.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from timemachine.models import Capsule, CapsuleRequest  # noqa: E402


@pytest.fixture
def sample_request() -> CapsuleRequest:
    """The example from the product sketch: Katy, Texas, age 10, 2011."""
    return CapsuleRequest(
        location="Katy, Texas",
        birthday=dt.date(2001, 3, 14),
        year=2011,
        theme="saturday_morning",
        memory="Playing Beyblade with friends",
    )


@pytest.fixture
def sample_capsule() -> Capsule:
    """A minimal but valid capsule, for testing the renderer."""
    return Capsule(
        headline="Saturday, June 11, 2011 - Katy, Texas",
        anchor_date="2011-06-11",
        location_resolved="Katy, Texas, United States",
        age=10,
        scene_setting="It was already ninety-four degrees by nine in the morning.",
        era_style="twenty-tens",
        top_songs=[{"rank": 1, "title": "Rolling in the Deep", "artist": "Adele"}],
        itinerary=[{"time": "7:15 AM", "title": "Up early", "description": "You were awake before anyone else."}],
        citations=[{"label": "Open-Meteo", "url": "https://open-meteo.com/"}],
        gaps=["No local news archive for Katy in 2011."],
    )
