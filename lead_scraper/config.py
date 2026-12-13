"""Settings from environment variables (see .env.example).

Nothing is read at import time: call ``load_settings()``. Secrets are only
ever held in this object and never printed (``Settings.describe`` reports
whether each one is set, not its value, and ``repr`` leaves the API key out).

A ``.env`` file is read with python-dotenv when it is installed; the file never
changes ``os.environ``, and real environment variables win over it. Numeric
settings are validated: an invalid value raises ``SettingsError`` naming the
variable and the accepted range.

Public demo mode (``LEAD_SCRAPER_PUBLIC_DEMO=1``) is for a shared, public
instance such as Streamlit Community Cloud: every integration variable is
ignored, so no API key, Google Sheet or credentials file can be used, and the
dashboard applies the ``DEMO_*`` limits below. Unset, nothing changes.
"""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# Groq retires models over time; check https://console.groq.com/docs/models and override with GROQ_MODEL.
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_GROQ_MIN_INTERVAL = 2.5  # seconds between calls (free tier: ~30 requests/minute)
DEFAULT_GROQ_TIMEOUT = 30.0  # seconds per request
DEFAULT_GROQ_MAX_DRAFTS = 50  # leads drafted by AI per run (each lead costs two completions)
MAX_RESULTS_CAP = 100  # upper bound offered by the dashboard's results slider

PUBLIC_DEMO_ENV = "LEAD_SCRAPER_PUBLIC_DEMO"
DEMO_MAX_RESULTS = 25  # per-page OSM control and total synthetic-sample cap in the public demo
DEMO_RUN_COOLDOWN_SECONDS = 5.0  # pause between runs of one browser session in the public demo
DEMO_DISABLED = "disabled in the public demo"
_TRUE_WORDS = frozenset({"1", "true", "yes", "on"})

MIN_INTERVAL_RANGE = (0.0, 60.0)
TIMEOUT_RANGE = (1.0, 120.0)
MAX_DRAFTS_RANGE = (1, 1000)


class SettingsError(ValueError):
    """An environment variable has an invalid value (the message names it; it is never a secret)."""


def is_enabled(value: object) -> bool:
    """True for 1 / true / yes / on (any case, surrounding spaces ignored); False for anything else, including None."""
    return value is not None and str(value).strip().casefold() in _TRUE_WORDS


@dataclass(frozen=True)
class Settings:
    groq_api_key: str = field(default="", repr=False)
    groq_model: str = DEFAULT_GROQ_MODEL
    groq_min_interval: float = DEFAULT_GROQ_MIN_INTERVAL
    groq_timeout: float = DEFAULT_GROQ_TIMEOUT
    groq_max_drafts: int = DEFAULT_GROQ_MAX_DRAFTS
    google_credentials_path: str = "credentials/service_account.json"
    google_sheet_name: str = ""
    sender_company: str = "our team"
    public_demo: bool = False

    @property
    def max_results_cap(self) -> int:
        """Public OSM pages are capped at 25 within 500/search; sample runs cap at 25; local slider caps at 100."""
        return DEMO_MAX_RESULTS if self.public_demo else MAX_RESULTS_CAP

    @property
    def run_cooldown_seconds(self) -> float:
        """Pause a dashboard session must wait between runs (none outside the public demo)."""
        return DEMO_RUN_COOLDOWN_SECONDS if self.public_demo else 0.0

    @property
    def groq_ready(self) -> bool:
        return bool(self.groq_api_key)

    @property
    def sheets_ready(self) -> bool:
        return bool(self.google_sheet_name) and Path(self.google_credentials_path).is_file()

    def describe(self) -> dict[str, str]:
        """Safe-to-display status of every integration (never the secret values)."""
        if self.public_demo:
            return {
                "Public demo mode": "on (packaged OSM snapshot, optional synthetic sample, template drafts)",
                "CSV upload": DEMO_DISABLED,
                "Groq AI enrichment": DEMO_DISABLED,
                "Google Sheets": DEMO_DISABLED,
            }
        return {
            "Groq AI enrichment": (
                f"configured ({self.groq_model}; up to {self.groq_max_drafts} drafts per run)"
                if self.groq_ready
                else "not configured"
            ),
            "Google Sheets": "configured" if self.sheets_ready else "not configured",
        }


def _number(env: Mapping[str, str], name: str, default: float, bounds: tuple[float, float]) -> float:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    low, high = bounds
    try:
        value = float(raw)
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or not low <= value <= high:
        raise SettingsError(f"{name} must be a number from {low:g} to {high:g} (got {raw!r})")
    return value


def _whole_number(env: Mapping[str, str], name: str, default: int, bounds: tuple[int, int]) -> int:
    value = _number(env, name, default, (float(bounds[0]), float(bounds[1])))
    if value != int(value):
        raise SettingsError(f"{name} must be a whole number from {bounds[0]} to {bounds[1]}")
    return int(value)


def read_dotenv(path: str | Path | None) -> dict[str, str]:
    """Values from a .env file, without touching os.environ ({} when there is no file or no python-dotenv)."""
    if not path or not Path(path).is_file():
        return {}
    try:
        from dotenv import dotenv_values  # optional dependency, only when a .env exists
    except ImportError:
        logger.warning("found %s but python-dotenv is not installed, so it was not read (pip install python-dotenv)", path)
        return {}
    return {key: value for key, value in dotenv_values(path).items() if value is not None}


def load_settings(
    env: Mapping[str, str] | None = None, *, dotenv_path: str | Path | None = ".env", public_demo: bool = False
) -> Settings:
    """Read settings from ``env`` (default: the .env file at ``dotenv_path``, overridden by os.environ).

    ``public_demo=True`` (or a true ``LEAD_SCRAPER_PUBLIC_DEMO`` in ``env``) returns demo settings that
    ignore every integration variable, so a public instance cannot use a key or sheet present on the host.
    """
    if env is None:
        env = {**read_dotenv(dotenv_path), **os.environ}
    if public_demo or is_enabled(env.get(PUBLIC_DEMO_ENV)):
        return Settings(public_demo=True)
    get = env.get
    return Settings(
        groq_api_key=(get("GROQ_API_KEY") or "").strip(),
        groq_model=(get("GROQ_MODEL") or DEFAULT_GROQ_MODEL).strip(),
        groq_min_interval=_number(env, "GROQ_MIN_INTERVAL_SECONDS", DEFAULT_GROQ_MIN_INTERVAL, MIN_INTERVAL_RANGE),
        groq_timeout=_number(env, "GROQ_TIMEOUT_SECONDS", DEFAULT_GROQ_TIMEOUT, TIMEOUT_RANGE),
        groq_max_drafts=_whole_number(env, "GROQ_MAX_DRAFTS_PER_RUN", DEFAULT_GROQ_MAX_DRAFTS, MAX_DRAFTS_RANGE),
        google_credentials_path=(get("GOOGLE_SHEETS_CREDENTIALS_PATH") or "credentials/service_account.json").strip(),
        google_sheet_name=(get("GOOGLE_SHEET_NAME") or "").strip(),
        sender_company=(get("SENDER_COMPANY") or "our team").strip(),
    )
