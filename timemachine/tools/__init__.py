"""
Tool package.

Importing this module registers every tool with the shared registry. The import
order below is also the rough order the agent is nudged to use them in:

    geo         -> where are we, exactly?
    weather     -> what did that day feel like?
    music       -> what was on the radio?
    television  -> what was on TV that morning?
    movies      -> what was in cinemas? (optional TMDB key)
    sports      -> what was the town watching? (optional free key)
    reference   -> everything else, via Wikipedia
    prices      -> what did it cost, in today's money?
    archive     -> what did the web look like?
"""

from . import archive, geo, movies, music, prices, reference, sports, television, weather  # noqa: F401
from .base import Tool, ToolRegistry, registry

__all__ = ["registry", "Tool", "ToolRegistry"]
