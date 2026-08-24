"""
Central configuration for the Time Machine.

Everything tunable lives here so you never have to hunt through the codebase
to change a timeout, a model name, or a safety limit.

Values come from environment variables (loaded from a `.env` file if present).
Secrets are ONLY ever read from the environment -- they are never written to
disk, never logged, and never sent to the browser.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# --------------------------------------------------------------------------
# .env loading
#
# python-dotenv is optional. If it isn't installed we just read the real
# environment, which is what you want in production/containers anyway.
# --------------------------------------------------------------------------
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover - convenience only
    pass


# Project root = the directory that contains the `timemachine` package.
PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parent


def _env_str(name: str, default: str = "") -> str:
    """Read a string env var, trimming whitespace people paste in by accident."""
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int) -> int:
    """Read an int env var, falling back to the default if it's missing or junk."""
    raw = os.environ.get(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    """Read a boolean env var. Accepts 1/true/yes/on (case-insensitive)."""
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """
    Immutable snapshot of every setting the app uses.

    Frozen (immutable) on purpose: config that can be mutated at runtime is a
    classic source of "works on my machine" bugs and of security settings
    getting quietly turned off.
    """

    # ---- Anthropic (the ONLY paid key this project needs) ----------------
    anthropic_api_key: str = field(default_factory=lambda: _env_str("ANTHROPIC_API_KEY"))
    model: str = field(default_factory=lambda: _env_str("TM_MODEL", "claude-sonnet-5"))

    # ---- Optional free-tier keys -----------------------------------------
    # Every one of these is optional. If it's missing, the tool that needs it
    # reports "not configured" to the agent and the agent routes around it.
    tmdb_api_key: str = field(default_factory=lambda: _env_str("TMDB_API_KEY"))
    sportsdb_api_key: str = field(default_factory=lambda: _env_str("SPORTSDB_API_KEY", "3"))

    # ---- Agent safety limits ---------------------------------------------
    # These three together guarantee a run terminates. A tool-use loop with no
    # ceiling is the #1 way to accidentally spend real money.
    max_turns: int = field(default_factory=lambda: _env_int("TM_MAX_TURNS", 24))
    max_tool_calls: int = field(default_factory=lambda: _env_int("TM_MAX_TOOL_CALLS", 40))
    run_deadline_seconds: int = field(default_factory=lambda: _env_int("TM_RUN_DEADLINE", 300))
    max_output_tokens: int = field(default_factory=lambda: _env_int("TM_MAX_OUTPUT_TOKENS", 8000))

    # Hard cap on how much text a single tool may hand back to the model.
    # Stops a chatty API from blowing up the context window (and the bill).
    max_tool_result_chars: int = field(
        default_factory=lambda: _env_int("TM_MAX_TOOL_RESULT_CHARS", 12000)
    )

    # ---- Outbound HTTP ----------------------------------------------------
    http_timeout_seconds: int = field(default_factory=lambda: _env_int("TM_HTTP_TIMEOUT", 15))
    http_retries: int = field(default_factory=lambda: _env_int("TM_HTTP_RETRIES", 2))
    # Refuse to download a response bigger than this. Prevents a hostile or
    # broken endpoint from exhausting memory.
    http_max_bytes: int = field(default_factory=lambda: _env_int("TM_HTTP_MAX_BYTES", 4_000_000))
    # Sent on every outbound request. Several free APIs (MusicBrainz especially)
    # will block you without a real, identifying User-Agent.
    user_agent: str = field(
        default_factory=lambda: _env_str(
            "TM_USER_AGENT",
            "TimeMachine/1.0 (personal learning project; +https://github.com/)",
        )
    )

    # ---- Cache -------------------------------------------------------------
    # Historical facts do not change, so caching is nearly free accuracy and a
    # big cost saver when you re-run the same capsule.
    cache_enabled: bool = field(default_factory=lambda: _env_bool("TM_CACHE_ENABLED", True))
    cache_dir: Path = field(
        default_factory=lambda: Path(_env_str("TM_CACHE_DIR", str(PROJECT_ROOT / ".cache")))
    )
    cache_ttl_seconds: int = field(default_factory=lambda: _env_int("TM_CACHE_TTL", 60 * 60 * 24 * 30))

    # ---- Server ------------------------------------------------------------
    # Binds to loopback by default. This is a personal tool holding your API
    # key; do not expose it to a network without putting auth in front of it.
    host: str = field(default_factory=lambda: _env_str("TM_HOST", "127.0.0.1"))
    port: int = field(default_factory=lambda: _env_int("TM_PORT", 8000))
    # Per-IP rate limit for the expensive /api/generate endpoint.
    rate_limit_requests: int = field(default_factory=lambda: _env_int("TM_RATE_LIMIT", 10))
    rate_limit_window_seconds: int = field(default_factory=lambda: _env_int("TM_RATE_WINDOW", 3600))
    # How many capsules may be generated at the same time, process-wide.
    max_concurrent_runs: int = field(default_factory=lambda: _env_int("TM_MAX_CONCURRENT", 2))

    # ---- Output ------------------------------------------------------------
    output_dir: Path = field(
        default_factory=lambda: Path(_env_str("TM_OUTPUT_DIR", str(PROJECT_ROOT / "output")))
    )
    log_level: str = field(default_factory=lambda: _env_str("TM_LOG_LEVEL", "INFO").upper())

    # ---- Input validation bounds -------------------------------------------
    # Open-Meteo's archive starts in 1940 and the Billboard data starts in 1958,
    # so years before ~1940 produce a very thin capsule.
    min_year: int = 1940
    max_year: int = 2030

    @property
    def has_anthropic_key(self) -> bool:
        """True if an Anthropic key is present and at least plausibly shaped."""
        return self.anthropic_api_key.startswith("sk-ant-") and len(self.anthropic_api_key) > 20

    @property
    def has_tmdb(self) -> bool:
        return bool(self.tmdb_api_key)


# One shared instance. Import this, don't build your own.
settings = Settings()
