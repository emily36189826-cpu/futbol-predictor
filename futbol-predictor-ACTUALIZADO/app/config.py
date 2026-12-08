"""Application settings loaded from environment / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    football_data_api_key: str
    the_odds_api_key: str
    gemini_api_key: str


def get_settings() -> Settings:
    """Read fresh environment configuration."""
    load_dotenv(BASE_DIR / ".env", override=False)
    return Settings(
        football_data_api_key=os.getenv("FOOTBALL_DATA_API_KEY", "").strip(),
        the_odds_api_key=os.getenv("THE_ODDS_API_KEY", "").strip(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
    )
