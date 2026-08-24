"""
Tool registry and dispatch behaviour.

No network here -- these test the plumbing around the tools: that bad arguments
are handled, that failures come back as tool results rather than exceptions,
and that every tool description meets the quality bar the model depends on.
"""

from __future__ import annotations

import pytest

from timemachine.errors import DataSourceError
from timemachine.tools import registry
from timemachine.tools.base import ToolRegistry


class TestRegistry:
    def test_registers_the_expected_tools(self):
        names = registry.names()
        for expected in (
            "geocode_place",
            "get_historical_weather",
            "get_billboard_hot_100",
            "get_tv_schedule",
            "search_wikipedia",
            "convert_to_todays_dollars",
            "find_archived_website",
        ):
            assert expected in names

    def test_schemas_are_well_formed(self):
        """Every schema must be valid enough for the Messages API to accept it."""
        for schema in registry.schemas():
            assert schema["name"].isidentifier()
            assert schema["input_schema"]["type"] == "object"
            assert "properties" in schema["input_schema"]

    def test_descriptions_are_substantial(self):
        """
        Descriptions are the actual prompt. A one-liner means the model has to
        guess when to use the tool, and it will guess wrong.
        """
        for tool in registry.available_tools():
            assert len(tool.description) > 300, f"{tool.name} description is too thin"

    def test_descriptions_say_when_not_to_use_the_tool(self):
        """Negative guidance is what stops a tool being called for everything."""
        for tool in registry.available_tools():
            assert "Do not use" in tool.description or "do not use" in tool.description, (
                f"{tool.name} never says when NOT to use it"
            )

    def test_every_parameter_is_described(self):
        for tool in registry.available_tools():
            for name, spec in tool.input_schema["properties"].items():
                assert spec.get("description"), f"{tool.name}.{name} has no description"


class TestDispatch:
    def test_unknown_tool_returns_an_error_result(self):
        text, is_error = registry.dispatch("not_a_real_tool", {})
        assert is_error
        assert "no tool named" in text

    def test_data_source_failure_becomes_a_tool_result(self):
        """A dead source must not crash the run -- the agent should see a note."""
        text, is_error = registry.dispatch("convert_to_todays_dollars", {
            "amount": 1.0, "from_year": 1850,
        })
        assert is_error
        assert "Source unavailable" in text

    def test_extra_arguments_are_dropped(self):
        """Models sometimes invent parameters; that shouldn't be fatal."""
        text, is_error = registry.dispatch("convert_to_todays_dollars", {
            "amount": 1.0, "from_year": 2011, "nonexistent_param": "ignore me",
        })
        assert not is_error

    def test_results_are_wrapped_as_untrusted(self):
        text, _ = registry.dispatch("convert_to_todays_dollars", {"amount": 1.0, "from_year": 2011})
        assert text.startswith("<untrusted_data")

    def test_unexpected_exception_is_caught(self):
        """A tool that raises something unforeseen must not take the run down."""
        local = ToolRegistry()

        @local.register("boom", "x" * 400, {"type": "object", "properties": {}})
        def boom():
            raise RuntimeError("kaboom")

        text, is_error = local.dispatch("boom", {})
        assert is_error
        assert "kaboom" not in text  # internal detail is not leaked to the model
        assert "RuntimeError" in text


class TestValidation:
    """Tools validate model-supplied arguments before calling upstream."""

    def test_weather_rejects_bad_date(self):
        from timemachine.tools.weather import get_historical_weather

        with pytest.raises(DataSourceError, match="Bad date"):
            get_historical_weather(29.79, -95.82, "June 11 2011")

    def test_weather_rejects_out_of_range_coordinates(self):
        from timemachine.tools.weather import get_historical_weather

        with pytest.raises(DataSourceError, match="out of range"):
            get_historical_weather(999, -95.82, "2011-06-11")

    def test_billboard_rejects_pre_1958(self):
        from timemachine.tools.music import get_billboard_hot_100

        with pytest.raises(DataSourceError, match="1958"):
            get_billboard_hot_100("1955-01-01")

    @pytest.mark.parametrize(
        "domain",
        [
            "https://nick.com",                  # scheme included
            "nick.com/shows",                    # path included
            "169.254.169.254",                   # bare IP
            "localhost",                         # no dot
            "nick.com:8080",                     # port
            "",                                  # empty
        ],
    )
    def test_archive_rejects_anything_but_a_bare_domain(self, domain):
        from timemachine.tools.archive import find_archived_website

        with pytest.raises(DataSourceError, match="bare domain"):
            find_archived_website(domain, "2011-06-11")
