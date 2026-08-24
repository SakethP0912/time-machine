"""
Rendering a Capsule into a standalone, shareable HTML page.

Two things matter here.

Security: every value in a capsule ultimately traces back to the open internet
or to a language model, so nothing is trusted. Jinja2 runs with autoescape ON,
which HTML-escapes every interpolated value automatically, and link URLs are
additionally checked to be http(s) before being emitted -- that stops a
`javascript:` URL from ever becoming a clickable link.

Feel: the page is skinned by era. A 1987 capsule and a 2011 capsule should not
look the same, and the CSS variables below are what make a rendered capsule feel
like an artefact from that year rather than a printout about it.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..models import Capsule

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"

# Per-era palettes. Each is (background, panel, ink, accent, accent-soft, font stack).
ERA_THEMES: dict[str, dict[str, str]] = {
    "midcentury": {
        "bg": "#f2ece1", "panel": "#fffaf0", "ink": "#2e2a24", "accent": "#a8442a",
        "soft": "#c9b79c", "font": "Georgia, 'Times New Roman', serif",
    },
    "sixties": {
        "bg": "#fdf3d8", "panel": "#fffdf5", "ink": "#33271b", "accent": "#d2691e",
        "soft": "#e3c88b", "font": "Georgia, serif",
    },
    "seventies": {
        "bg": "#f6e7cd", "panel": "#fff8ea", "ink": "#3b2a17", "accent": "#b8621b",
        "soft": "#d9a441", "font": "'Palatino Linotype', Palatino, Georgia, serif",
    },
    "eighties": {
        "bg": "#140b26", "panel": "#1f1136", "ink": "#f3e9ff", "accent": "#ff3d9a",
        "soft": "#39d0ff", "font": "'Trebuchet MS', 'Segoe UI', sans-serif",
    },
    "nineties": {
        "bg": "#0f1c2e", "panel": "#17293f", "ink": "#eaf4ff", "accent": "#ffd23f",
        "soft": "#4ecdc4", "font": "'Comic Sans MS', 'Trebuchet MS', sans-serif",
    },
    "y2k": {
        "bg": "#e8eef7", "panel": "#ffffff", "ink": "#16222f", "accent": "#0066cc",
        "soft": "#8fc4f0", "font": "Verdana, Tahoma, sans-serif",
    },
    "twenty-tens": {
        "bg": "#f4f6f8", "panel": "#ffffff", "ink": "#1c2530", "accent": "#e8543f",
        "soft": "#5b9bd5", "font": "'Helvetica Neue', Helvetica, Arial, sans-serif",
    },
    "modern": {
        "bg": "#0d1117", "panel": "#161b22", "ink": "#e6edf3", "accent": "#f0883e",
        "soft": "#58a6ff", "font": "-apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif",
    },
}


def _safe_url(value: str) -> str:
    """
    Return the URL only if it's a plain http(s) link, otherwise an empty string.

    Templates check for emptiness and render plain text instead of a link. This
    is what prevents `javascript:` and `data:` URLs -- which a model could
    produce, or a poisoned source could suggest -- from becoming clickable.
    """
    if not value:
        return ""
    try:
        parsed = urlparse(value)
    except ValueError:
        return ""
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return value


def _build_environment() -> Environment:
    """Create the Jinja environment with escaping switched on."""
    env = Environment(
        loader=FileSystemLoader(TEMPLATE_DIR),
        # autoescape is the single most important line in this file.
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["safe_url"] = _safe_url
    return env


_env = _build_environment()


def render_capsule_html(capsule: Capsule) -> str:
    """Render a Capsule into a complete, self-contained HTML document."""
    theme = ERA_THEMES.get(capsule.era_style, ERA_THEMES["modern"])
    template = _env.get_template("capsule.html")
    return template.render(c=capsule, theme=theme)


def render_index_html(**context) -> str:
    """Render the homepage form."""
    return _env.get_template("index.html").render(**context)
