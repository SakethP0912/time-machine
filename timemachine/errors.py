"""
Custom exception types.

Having distinct types (instead of raising bare Exception everywhere) lets the
agent loop and the web server react differently to "this data source is down"
versus "the user gave me a bad year" versus "the model misbehaved".
"""

from __future__ import annotations


class TimeMachineError(Exception):
    """Base class -- catch this to catch anything this project raises."""


class ConfigError(TimeMachineError):
    """Something is wrong with settings or a missing API key."""


class ValidationError(TimeMachineError):
    """The user's input didn't pass validation. Safe to show to the user."""


class SecurityError(TimeMachineError):
    """A request was blocked by a security guard (SSRF, bad host, oversized body)."""


class DataSourceError(TimeMachineError):
    """
    An upstream data source failed.

    This is expected and recoverable -- the agent is told about it and simply
    works with whatever other sources did succeed.
    """


class AgentError(TimeMachineError):
    """The agent loop hit a limit or the model produced something unusable."""


class BudgetExceeded(AgentError):
    """A run hit its turn / tool-call / wall-clock ceiling."""
