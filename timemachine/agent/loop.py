"""
The agent loop.

This is the heart of the project, and it is deliberately hand-rolled rather than
pulled from a framework -- the whole point is to see the mechanism.

The loop is only about fifteen lines of real logic:

    send the conversation to the model
    if it returned tool_use blocks:
        run each tool, append the results, go around again
    if it called submit_capsule:
        we're done
    if it just talked:
        nudge it and go around again

Everything else in this file is guardrails. Three independent ceilings (turns,
tool calls, wall-clock) guarantee the loop terminates even if the model gets
confused, because an agent loop with no ceiling is the classic way to spend real
money by accident.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from typing import Any, Callable, Iterator

import anthropic

from ..config import settings
from ..errors import AgentError, BudgetExceeded, ConfigError
from ..logging_setup import get_logger
from ..models import Capsule, CapsuleRequest
from ..timeframe import era_style, resolve_anchor_date
from ..tools import registry
from .events import ProgressEvent, narrate
from .prompts import SUBMIT_CAPSULE_TOOL, SYSTEM_PROMPT, build_user_message

log = get_logger(__name__)

# Type alias for the callback the caller passes in to receive progress events.
EventSink = Callable[[ProgressEvent], None]


class TimeMachineAgent:
    """Runs one capsule generation from start to finish."""

    def __init__(
        self,
        client: anthropic.Anthropic | None = None,
        *,
        max_turns: int | None = None,
        max_tool_calls: int | None = None,
        deadline_seconds: int | None = None,
    ) -> None:
        if client is None:
            if not settings.has_anthropic_key:
                raise ConfigError(
                    "ANTHROPIC_API_KEY is missing or malformed. Copy .env.example to .env "
                    "and paste your key from https://console.anthropic.com/settings/keys"
                )
            client = anthropic.Anthropic(
                api_key=settings.anthropic_api_key,
                timeout=90.0,
                max_retries=3,  # the SDK retries transient 429s and 5xxs for us
            )
        self.client = client

        # Budgets default to the global settings but can be tightened per run --
        # handy for a cheap smoke test, and it keeps `settings` immutable.
        self.max_turns = max_turns or settings.max_turns
        self.max_tool_calls = max_tool_calls or settings.max_tool_calls
        self.deadline_seconds = deadline_seconds or settings.run_deadline_seconds

        # Tool schemas sent to the model: every data source, plus the submission
        # tool that ends the run.
        self.tool_schemas = registry.schemas() + [SUBMIT_CAPSULE_TOOL]

        # Running totals, exposed after a run for cost reporting.
        self.input_tokens = 0
        self.output_tokens = 0
        self.tool_calls_made = 0

    # ----------------------------------------------------------------------
    # Public API
    # ----------------------------------------------------------------------

    def run(self, request: CapsuleRequest, on_event: EventSink | None = None) -> Capsule:
        """
        Generate a capsule. Blocks until finished.

        Args:
            request: The validated user request.
            on_event: Optional callback receiving ProgressEvents as they happen.

        Returns:
            A fully populated Capsule.

        Raises:
            BudgetExceeded: the run hit a turn / tool-call / time ceiling.
            AgentError: the model produced something we could not use.
        """
        emit = on_event or (lambda _event: None)
        deadline = time.monotonic() + self.deadline_seconds

        anchor = resolve_anchor_date(request)
        emit(
            ProgressEvent(
                "status",
                f"Travelling to {anchor.strftime('%A, %B %d, %Y')} in {request.location}",
                {"anchor_date": anchor.isoformat(), "age": request.age_in_year},
            )
        )

        messages: list[dict[str, Any]] = [
            {"role": "user", "content": build_user_message(request, anchor)}
        ]

        for turn in range(self.max_turns):
            self._check_budget(deadline, turn)

            response = self._call_model(messages)

            # The assistant's full reply (text + tool_use blocks) always goes
            # back into the history verbatim. Editing it desynchronises the
            # tool_use / tool_result pairing and the API will reject the next call.
            messages.append({"role": "assistant", "content": response.content})

            # Surface any prose the model wrote alongside its tool calls -- it's
            # often a useful one-line explanation of what it's about to do.
            for block in response.content:
                if block.type == "text" and block.text.strip():
                    emit(ProgressEvent("thinking", block.text.strip()[:300]))

            tool_uses = [b for b in response.content if b.type == "tool_use"]

            # --- the model is done talking and made no tool calls ------------
            if not tool_uses:
                if response.stop_reason == "end_turn":
                    # It finished without submitting. Nudge it once rather than
                    # failing -- this usually recovers on the next turn.
                    emit(ProgressEvent("status", "Asking for the finished capsule"))
                    messages.append(
                        {
                            "role": "user",
                            "content": (
                                "You haven't called submit_capsule yet. If you have enough "
                                "material, call it now with what you found and list anything "
                                "unverified in `gaps`. If you're missing something essential, "
                                "make one or two more tool calls first."
                            ),
                        }
                    )
                    continue
                raise AgentError(f"Model stopped unexpectedly: {response.stop_reason}")

            # --- run the requested tools -------------------------------------
            tool_results: list[dict[str, Any]] = []
            for use in tool_uses:
                # submit_capsule is special: it ends the run rather than
                # producing a result to feed back in.
                if use.name == "submit_capsule":
                    emit(ProgressEvent("status", "Assembling your time capsule"))
                    capsule = self._build_capsule(use.input, request, anchor)
                    emit(
                        ProgressEvent(
                            "done",
                            "Capsule ready",
                            {
                                "tool_calls": self.tool_calls_made,
                                "turns": turn + 1,
                                "input_tokens": self.input_tokens,
                                "output_tokens": self.output_tokens,
                            },
                        )
                    )
                    return capsule

                self.tool_calls_made += 1
                if self.tool_calls_made > self.max_tool_calls:
                    raise BudgetExceeded(
                        f"Hit the {self.max_tool_calls}-tool-call ceiling. "
                        "Raise TM_MAX_TOOL_CALLS if this is legitimate."
                    )

                emit(ProgressEvent("tool_call", narrate(use.name, use.input), {"tool": use.name}))
                result_text, is_error = registry.dispatch(use.name, use.input)
                emit(
                    ProgressEvent(
                        "tool_result",
                        "no luck there" if is_error else "got it",
                        {"tool": use.name, "error": is_error},
                    )
                )

                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": use.id,
                        "content": result_text,
                        "is_error": is_error,
                    }
                )

            # Every tool_use block must get a matching tool_result in the very
            # next user turn, or the API rejects the request.
            messages.append({"role": "user", "content": tool_results})

        raise BudgetExceeded(
            f"Hit the {self.max_turns}-turn ceiling without a finished capsule."
        )

    # ----------------------------------------------------------------------
    # Internals
    # ----------------------------------------------------------------------

    def _call_model(self, messages: list[dict[str, Any]]):
        """One round-trip to the Messages API, with token accounting."""
        try:
            response = self.client.messages.create(
                model=settings.model,
                max_tokens=settings.max_output_tokens,
                system=SYSTEM_PROMPT,
                tools=self.tool_schemas,
                messages=messages,
            )
        except anthropic.APIStatusError as exc:
            # Surface the useful part of an API error without echoing anything
            # that might contain the key.
            raise AgentError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise AgentError(f"Could not reach the Anthropic API: {exc}") from exc

        self.input_tokens += response.usage.input_tokens
        self.output_tokens += response.usage.output_tokens
        return response

    def _check_budget(self, deadline: float, turn: int) -> None:
        """Enforce the wall-clock ceiling. The other two are checked inline."""
        if time.monotonic() > deadline:
            raise BudgetExceeded(
                f"Run exceeded {self.deadline_seconds}s after {turn} turns."
            )

    def _build_capsule(
        self, tool_input: dict[str, Any], request: CapsuleRequest, anchor: dt.date
    ) -> Capsule:
        """
        Validate the model's submission against the Capsule schema.

        The API validates the top-level shape, but not our extra constraints
        (string lengths, nested types). Pydantic does the rest. If validation
        fails we retry once with only the required fields, so a single bad
        optional section can't throw away an otherwise good run.
        """
        payload = dict(tool_input)
        payload.setdefault("anchor_date", anchor.isoformat())
        payload["age"] = request.age_in_year
        payload["generated_at"] = dt.datetime.now().isoformat(timespec="seconds")
        payload["era_style"] = era_style(request.year)
        payload["request_echo"] = {
            "location": request.location,
            "year": request.year,
            "theme": request.theme_label,
            "age": request.age_in_year,
        }

        try:
            return Capsule.model_validate(payload)
        except Exception as exc:  # pydantic ValidationError
            log.warning("Capsule failed validation, retrying with core fields only: %s", exc)
            core = {
                key: payload.get(key)
                for key in ("headline", "anchor_date", "scene_setting", "age", "generated_at", "era_style", "request_echo")
            }
            core["gaps"] = list(payload.get("gaps") or []) + [
                "Some sections were dropped because they did not match the expected format."
            ]
            try:
                return Capsule.model_validate(core)
            except Exception as inner:
                raise AgentError(f"Model returned an unusable capsule: {inner}") from inner


def generate_capsule(
    request: CapsuleRequest, on_event: EventSink | None = None
) -> tuple[Capsule, dict[str, int]]:
    """
    Convenience wrapper: run the agent and return the capsule plus usage stats.

    This is the function the CLI and the web server both call.
    """
    agent = TimeMachineAgent()
    capsule = agent.run(request, on_event)
    usage = {
        "input_tokens": agent.input_tokens,
        "output_tokens": agent.output_tokens,
        "tool_calls": agent.tool_calls_made,
    }
    return capsule, usage
