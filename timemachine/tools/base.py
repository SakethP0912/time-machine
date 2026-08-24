"""
The tool registry.

Every data source in this project registers itself here with three things:

  * a JSON Schema describing its inputs,
  * a description written FOR THE MODEL, and
  * a Python function that does the work.

The descriptions are the real prompt engineering. The model never sees the code
-- only the name, the description, and the schema. Four things every description
in this project does deliberately:

  1. Says what the tool RETURNS, not just what it does.
  2. Says when NOT to use it, so the model doesn't reach for it reflexively.
  3. States coverage limits, so the model can plan around gaps instead of
     inventing data to fill them.
  4. Describes each parameter's exact format, so it doesn't have to guess.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any, Callable

from ..config import settings
from ..errors import DataSourceError, SecurityError
from ..logging_setup import get_logger
from ..security import sanitize_external_text, wrap_untrusted

log = get_logger(__name__)


@dataclass(frozen=True)
class Tool:
    """One registered tool: schema for the model, callable for us."""

    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[..., Any]
    # If False, the tool is registered but hidden from the model -- used for
    # optional sources whose API key isn't configured.
    available: bool = True

    def to_anthropic_schema(self) -> dict[str, Any]:
        """The exact dict shape the Anthropic Messages API expects."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


class ToolRegistry:
    """Holds every tool and dispatches calls to them safely."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(
        self,
        name: str,
        description: str,
        input_schema: dict[str, Any],
        available: bool = True,
    ) -> Callable:
        """Decorator: attach a Python function to a tool definition."""

        def decorator(func: Callable) -> Callable:
            self._tools[name] = Tool(name, description, input_schema, func, available)
            return func

        return decorator

    def available_tools(self) -> list[Tool]:
        """Only the tools that are actually usable right now."""
        return [t for t in self._tools.values() if t.available]

    def schemas(self) -> list[dict[str, Any]]:
        """Tool schemas to hand to the Anthropic API."""
        return [t.to_anthropic_schema() for t in self.available_tools()]

    def names(self) -> list[str]:
        return [t.name for t in self.available_tools()]

    def dispatch(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        """
        Run a tool the model asked for.

        Returns (result_text, is_error). We return errors as normal tool results
        rather than raising, because a failed data source is not a failed run --
        the agent should see "this source is unavailable", note the gap, and
        carry on with the sources that did work.

        Every layer of this is defensive on purpose: the tool name and the
        arguments both come from model output, which is not trusted input.
        """
        tool = self._tools.get(name)
        if tool is None or not tool.available:
            return f"Error: no tool named {name!r} is available.", True

        # Drop any argument the function doesn't accept. Models occasionally
        # invent extra keys; this turns a TypeError into a no-op.
        signature = inspect.signature(tool.handler)
        accepted = {k: v for k, v in arguments.items() if k in signature.parameters}

        try:
            raw = tool.handler(**accepted)
        except (DataSourceError, SecurityError) as exc:
            # Expected, recoverable failures -- tell the model plainly.
            log.info("tool %s unavailable: %s", name, exc)
            return f"Source unavailable: {exc}. Note this as a gap and continue.", True
        except TypeError as exc:
            return f"Error: bad arguments for {name}: {exc}", True
        except Exception as exc:  # noqa: BLE001 - last line of defence
            log.exception("tool %s crashed", name)
            return f"Error: {name} failed unexpectedly ({type(exc).__name__}).", True

        # Everything a tool returns came from the open internet, so it gets
        # sanitised, size-capped, and wrapped in an untrusted-data envelope
        # before the model ever sees it.
        text = raw if isinstance(raw, str) else _to_text(raw)
        text = sanitize_external_text(text, settings.max_tool_result_chars)
        return wrap_untrusted(name, text), False


def _to_text(value: Any) -> str:
    """Render a tool's Python return value as compact, readable JSON."""
    import json

    return json.dumps(value, indent=1, ensure_ascii=False, default=str)


# The single shared registry. Tool modules import this and decorate against it.
registry = ToolRegistry()
