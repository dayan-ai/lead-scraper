"""Settings from environment variables (see .env.example).

Nothing is read at import time: call ``load_settings()``. Secrets are only
ever held in this object and never printed (``Settings.describe`` reports
whether each one is set, not its value).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Groq retires models over time; check https://console.groq.com/docs/models and override with GROQ_MODEL.
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_GROQ_MIN_INTERVAL = 2.5  # seconds between calls (free tier: ~30 requests/minute)
MAX_RESULTS_CAP = 100  # upper bound offered by the dashboard's results slider


def _float(value: str | None, default: float) -> float:
    try:
        return float(value) if value not in (None, "") else default
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    groq_api_key: str = ""
    groq_model: str = DEFAULT_GROQ_MODEL
    groq_min_interval: float = DEFAULT_GROQ_MIN_INTERVAL
    google_credentials_path: str = "credentials/service_account.json"
    google_sheet_name: str = ""
    sender_company: str = "our team"

    @property
    def groq_ready(self) -> bool:
        return bool(self.groq_api_key)

    @property
    def sheets_ready(self) -> bool:
        return bool(self.google_sheet_name) and Path(self.google_credentials_path).is_file()

    def describe(self) -> dict[str, str]:
        """Safe-to-display status of every integration (never the secret values)."""
        return {
            "Groq AI enrichment": f"configured ({self.groq_model})" if self.groq_ready else "not configured",
            "Google Sheets": "configured" if self.sheets_ready else "not configured",
        }


def load_settings(env: dict[str, str] | None = None, *, dotenv_path: str | Path | None = ".env") -> Settings:
    """Read settings from ``env`` (default: os.environ, after loading ``dotenv_path`` if present)."""
    if env is None:
        if dotenv_path and Path(dotenv_path).is_file():
            from dotenv import load_dotenv  # optional dependency, only when a .env exists

            load_dotenv(dotenv_path, override=False)
        env = dict(os.environ)
    get = env.get
    return Settings(
        groq_api_key=(get("GROQ_API_KEY") or "").strip(),
        groq_model=(get("GROQ_MODEL") or DEFAULT_GROQ_MODEL).strip(),
        groq_min_interval=max(0.0, _float(get("GROQ_MIN_INTERVAL_SECONDS"), DEFAULT_GROQ_MIN_INTERVAL)),
        google_credentials_path=(get("GOOGLE_SHEETS_CREDENTIALS_PATH") or "credentials/service_account.json").strip(),
        google_sheet_name=(get("GOOGLE_SHEET_NAME") or "").strip(),
        sender_company=(get("SENDER_COMPANY") or "our team").strip(),
    )
