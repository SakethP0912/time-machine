"""
Rendering.

The capsule page displays text that came from the open internet and from a
language model. These tests exist to prove none of it can become markup or a
clickable script URL.
"""

from __future__ import annotations

import pytest

from timemachine.models import Capsule
from timemachine.render.capsule import ERA_THEMES, _safe_url, render_capsule_html


class TestSafeUrl:
    @pytest.mark.parametrize("url", ["https://x.test/a", "http://x.test/a"])
    def test_allows_plain_web_links(self, url):
        assert _safe_url(url) == url

    @pytest.mark.parametrize(
        "url",
        [
            "javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "vbscript:msgbox",
            "file:///etc/passwd",
            "",
            "not a url at all",
        ],
    )
    def test_rejects_everything_else(self, url):
        assert _safe_url(url) == ""


class TestRendering:
    def test_renders_a_complete_document(self, sample_capsule):
        html = render_capsule_html(sample_capsule)
        assert html.startswith("<!DOCTYPE html>")
        assert "Rolling in the Deep" in html
        assert "Content-Security-Policy" in html

    def test_escapes_html_in_content(self):
        """A model-supplied <script> tag must render as text, not execute."""
        capsule = Capsule(
            headline="<script>alert('xss')</script>",
            anchor_date="2011-06-11",
            scene_setting="<img src=x onerror=alert(1)>",
            itinerary=[{"time": "8:00", "title": "t", "description": "d"}],
            citations=[],
        )
        html = render_capsule_html(capsule)
        # The tags are escaped into text, so the browser renders them literally
        # rather than executing them. That is the guarantee -- not that the
        # substring disappears.
        assert "<script>alert" not in html
        assert "&lt;script&gt;" in html
        assert "<img src=x" not in html
        assert "&lt;img src=x" in html

    def test_drops_dangerous_link_urls(self):
        capsule = Capsule(
            headline="h",
            anchor_date="2011-06-11",
            scene_setting="s",
            itinerary=[{"time": "8:00", "title": "t", "description": "d"}],
            citations=[{"label": "Sketchy", "url": "javascript:alert(1)"}],
        )
        html = render_capsule_html(capsule)
        assert "javascript:" not in html
        assert "Sketchy" in html  # the label still shows, just not as a link

    def test_every_era_has_a_complete_theme(self):
        required = {"bg", "panel", "ink", "accent", "soft", "font"}
        for era, theme in ERA_THEMES.items():
            assert required <= set(theme), f"{era} theme is missing keys"

    def test_unknown_era_falls_back(self, sample_capsule):
        sample_capsule.era_style = "not-a-real-era"
        assert render_capsule_html(sample_capsule).startswith("<!DOCTYPE html>")

    def test_empty_sections_are_omitted(self):
        """A capsule with no songs shouldn't render an empty 'What was playing'."""
        capsule = Capsule(
            headline="h",
            anchor_date="2011-06-11",
            scene_setting="s",
            itinerary=[{"time": "8:00", "title": "t", "description": "d"}],
            citations=[],
        )
        assert "What was playing" not in render_capsule_html(capsule)
