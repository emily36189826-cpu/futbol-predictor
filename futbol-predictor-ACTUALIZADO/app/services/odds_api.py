"""Client for The Odds API v4 with team alias normalization."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

import httpx

ODDS_BASE_URL = "https://api.the-odds-api.com/v4"

LEAGUE_SPORT_KEYS: dict[str, str] = {
    "PD": "soccer_spain_la_liga",
    "PL": "soccer_epl",
    "BL1": "soccer_germany_bundesliga",
    "SA": "soccer_italy_serie_a",
    "CL": "soccer_uefa_champions_league",
}

TEAM_ALIASES: dict[str, str] = {
    "barca": "barcelona",
    "fc barcelona": "barcelona",
    "atleti": "atletico madrid",
    "atletico": "atletico madrid",
    "club atletico de madrid": "atletico madrid",
    "deportivo alaves": "alaves",
    "rcd espanyol de barcelona": "espanyol",
    "athletic": "athletic bilbao",
    "athletic club": "athletic bilbao",
    "real betis balompie": "real betis",
    "betis": "real betis",
    "celta": "celta vigo",
    "rc celta de vigo": "celta vigo",
    "man united": "manchester united",
    "man utd": "manchester united",
    "man city": "manchester city",
    "spurs": "tottenham hotspur",
    "tottenham": "tottenham hotspur",
    "wolves": "wolverhampton wanderers",
    "nottingham": "nottingham forest",
    "west ham": "west ham united",
    "newcastle": "newcastle united",
    "bayern": "bayern munich",
    "bayern munchen": "bayern munich",
    "fc bayern munchen": "bayern munich",
    "bvb": "borussia dortmund",
    "dortmund": "borussia dortmund",
    "leverkusen": "bayer leverkusen",
    "gladbach": "borussia monchengladbach",
    "inter": "inter milan",
    "fc internazionale milano": "inter milan",
    "milan": "ac milan",
    "psg": "paris saint germain",
}


def _norm_team(name: str) -> str:
    ascii_text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    cleaned = ascii_text.lower()
    cleaned = re.sub(r"[^a-z0-9]+", " ", cleaned)
    cleaned = " ".join(cleaned.split())
    if cleaned in TEAM_ALIASES:
        return TEAM_ALIASES[cleaned]
    cleaned = re.sub(r"\b(fc|cf|ac|sc|afc|sv|bv|ud|sd|cd|rcd|ss|as|us|rc|club|de)\b", " ", cleaned)
    cleaned = " ".join(cleaned.split())
    return TEAM_ALIASES.get(cleaned, cleaned)


def _team_similarity(a: str, b: str) -> float:
    na, nb = _norm_team(a), _norm_team(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if min(len(na), len(nb)) >= 4 and (na in nb or nb in na):
        return 0.90
    return SequenceMatcher(None, na, nb).ratio()


def _best_name_similarity(candidates: list[str], target: str) -> float:
    return max((_team_similarity(c, target) for c in candidates if c), default=0.0)


def fetch_league_odds(api_key: str, league_code: str, timeout: float = 15.0) -> tuple[list[dict[str, Any]], str | None]:
    """Fetch decimal h2h + totals odds for a league. Returns (events, remaining_quota)."""
    sport_key = LEAGUE_SPORT_KEYS.get(league_code)
    if not sport_key or not api_key:
        return [], None

    url = f"{ODDS_BASE_URL}/sports/{sport_key}/odds/"
    params = {
        "apiKey": api_key,
        "regions": "eu",
        "markets": "h2h,totals",
        "oddsFormat": "decimal",
    }
    with httpx.Client() as client:
        resp = client.get(url, params=params, timeout=timeout)

    remaining = resp.headers.get("x-requests-remaining")
    if resp.status_code >= 400:
        return [], remaining
    return resp.json(), remaining


def match_fixture_odds(
    home_team: str,
    away_team: str,
    events: list[dict[str, Any]],
    home_aliases: list[str] | None = None,
    away_aliases: list[str] | None = None,
) -> dict[str, float]:
    """Match a football-data fixture against The Odds API events and extract best decimal odds."""
    home_names = [home_team, *(home_aliases or [])]
    away_names = [away_team, *(away_aliases or [])]

    best_event: dict[str, Any] | None = None
    best_score = 0.0

    for ev in events:
        ev_home = ev.get("home_team", "")
        ev_away = ev.get("away_team", "")
        score = (_best_name_similarity(home_names, ev_home) + _best_name_similarity(away_names, ev_away)) / 2.0
        if score > best_score:
            best_score = score
            best_event = ev

    if not best_event or best_score < 0.55:
        return {}

    odds: dict[str, float] = {}
    ev_home = best_event.get("home_team", "")
    ev_away = best_event.get("away_team", "")

    for bookmaker in best_event.get("bookmakers", []):
        for market in bookmaker.get("markets", []):
            key = market.get("key")
            if key == "h2h":
                for out in market.get("outcomes", []):
                    name = out.get("name", "")
                    price = float(out.get("price", 0))
                    if price <= 1.01:
                        continue
                    if name == "Draw":
                        odds["draw"] = max(odds.get("draw", 0.0), price)
                    elif _team_similarity(name, ev_home) >= _team_similarity(name, ev_away):
                        odds["home"] = max(odds.get("home", 0.0), price)
                    else:
                        odds["away"] = max(odds.get("away", 0.0), price)
            elif key == "totals":
                for out in market.get("outcomes", []):
                    if out.get("point") != 2.5:
                        continue
                    price = float(out.get("price", 0))
                    if price <= 1.01:
                        continue
                    if out.get("name") == "Over":
                        odds["over_2_5"] = max(odds.get("over_2_5", 0.0), price)
                    elif out.get("name") == "Under":
                        odds["under_2_5"] = max(odds.get("under_2_5", 0.0), price)

    return {k: round(v, 2) for k, v in odds.items()}
