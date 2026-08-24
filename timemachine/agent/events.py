"""
Progress events.

The agent takes 30-90 seconds and makes a dozen tool calls. Showing the user a
spinner for that long feels broken; showing them "looking up the weather in
Katy, Texas..." feels like watching something work. These events are what the
web UI streams over Server-Sent Events.

They're also a genuinely useful debugging trace when a run goes sideways.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

EventKind = Literal["status", "tool_call", "tool_result", "thinking", "done", "error"]


@dataclass
class ProgressEvent:
    """One thing that happened during a run."""

    kind: EventKind
    message: str
    detail: dict[str, Any] = field(default_factory=dict)
    at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# Human-readable phrasing for each tool, used in the progress feed. Falling back
# to the raw tool name would work, but "get_billboard_hot_100" reads like a
# stack trace and "Checking the Billboard charts" reads like a time machine.
TOOL_NARRATION: dict[str, str] = {
    "geocode_place": "Finding {place} on the map",
    "get_historical_weather": "Checking what the weather actually did that day",
    "get_billboard_hot_100": "Pulling the Billboard Hot 100 for that week",
    "find_song_details": "Looking up when that song came out",
    "get_tv_schedule": "Reading the TV listings for that morning",
    "find_tv_show": "Checking whether that show was on the air yet",
    "get_movies_in_theaters": "Seeing what was playing at the cinema",
    "get_sports_results": "Checking the scores from that day",
    "search_wikipedia": "Researching {query}",
    "get_year_overview": "Getting a feel for the year",
    "convert_to_todays_dollars": "Adjusting prices for inflation",
    "find_archived_website": "Digging {domain} out of the web archive",
    "submit_capsule": "Assembling your time capsule",
}


def narrate(tool_name: str, arguments: dict[str, Any]) -> str:
    """Turn a tool call into a sentence a human would want to read."""
    template = TOOL_NARRATION.get(tool_name, f"Running {tool_name}")
    try:
        # Truncate any interpolated value so a long query can't flood the UI.
        safe = {k: str(v)[:60] for k, v in arguments.items()}
        return template.format(**safe)
    except (KeyError, IndexError, ValueError):
        # A missing key just means we fall back to the un-interpolated template.
        return template.split("{")[0].strip() or f"Running {tool_name}"
