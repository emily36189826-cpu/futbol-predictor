"""Synchronization orchestrator for Phase 2 real data."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import get_settings
from app.db.database import get_connection
from app.services.football_data import AUTO_LEAGUES, FootballDataClient, FootballDataError
from app.services.news_gemini import analyze_news_with_gemini, fetch_rss_headlines
from app.services.odds_api import fetch_league_odds, match_fixture_odds


def _get_cached_team_matches(team_id: int, max_age_hours: int = 12) -> list[dict[str, Any]] | None:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT matches_json, updated_at FROM team_cache WHERE team_id = ?",
            (team_id,),
        ).fetchone()
    if row is None:
        return None
    updated_at = datetime.fromisoformat(row["updated_at"])
    if datetime.now(timezone.utc) - updated_at > timedelta(hours=max_age_hours):
        return None
    return json.loads(row["matches_json"])


def _save_cached_team_matches(team_id: int, team_name: str, matches: list[dict[str, Any]]) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO team_cache (team_id, team_name, matches_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(team_id) DO UPDATE SET
                team_name = excluded.team_name,
                matches_json = excluded.matches_json,
                updated_at = excluded.updated_at
            """,
            (team_id, team_name, json.dumps(matches, ensure_ascii=False), datetime.now(timezone.utc).isoformat()),
        )


def sync_league(league_id: str, max_fixtures: int = 3) -> dict[str, Any]:
    """Sync upcoming fixtures, last 10, H2H, odds, and RSS/Gemini news for one auto league.

    max_fixtures defaults to 3 to stay safely inside football-data.org's 10 req/min free limit
    (1 fixtures call + up to 6 team calls + 3 h2h calls <= 10 calls when cache is cold).
    """
    if league_id not in AUTO_LEAGUES:
        raise ValueError(f"La liga {league_id} usa entrada manual (no API automática).")

    settings = get_settings()
    if not settings.football_data_api_key:
        raise FootballDataError("Falta FOOTBALL_DATA_API_KEY en el archivo .env.")

    fd_client = FootballDataClient(settings.football_data_api_key)
    upcoming = fd_client.fetch_upcoming_matches(league_id, days_ahead=10, limit=max_fixtures)

    odds_events, odds_remaining = fetch_league_odds(settings.the_odds_api_key, league_id)

    synced_fixtures: list[dict[str, Any]] = []
    warnings: list[str] = []

    for m in upcoming:
        match_id = int(m["id"])
        home_obj = m["homeTeam"]
        away_obj = m["awayTeam"]
        home_id = int(home_obj["id"])
        away_id = int(away_obj["id"])
        home_name = home_obj.get("shortName") or home_obj.get("name", "Local")
        away_name = away_obj.get("shortName") or away_obj.get("name", "Visita")
        kickoff = (m.get("utcDate") or "")[:16].replace("T", " ")

        home_last_10 = _get_cached_team_matches(home_id)
        if home_last_10 is None:
            try:
                home_last_10 = fd_client.fetch_team_last_10(home_id)
                _save_cached_team_matches(home_id, home_name, home_last_10)
            except FootballDataError as exc:
                warnings.append(str(exc))
                break

        away_last_10 = _get_cached_team_matches(away_id)
        if away_last_10 is None:
            try:
                away_last_10 = fd_client.fetch_team_last_10(away_id)
                _save_cached_team_matches(away_id, away_name, away_last_10)
            except FootballDataError as exc:
                warnings.append(str(exc))
                break

        try:
            h2h = fd_client.fetch_h2h(match_id, home_id, away_id, limit=6)
        except FootballDataError as exc:
            warnings.append(str(exc))
            h2h = []

        headlines = fetch_rss_headlines(home_name, away_name)
        news = analyze_news_with_gemini(settings.gemini_api_key, home_name, away_name, headlines)
        odds = match_fixture_odds(home_name, away_name, odds_events)

        synced_fixtures.append(
            {
                "league_id": league_id,
                "kickoff_iso": kickoff,
                "home_team": home_name,
                "away_team": away_name,
                "home_last_10": home_last_10,
                "away_last_10": away_last_10,
                "h2h": h2h,
                "news": news,
                "odds": odds,
            }
        )

    if synced_fixtures:
        with get_connection() as conn:
            conn.execute("DELETE FROM fixtures WHERE league_id = ?", (league_id,))
            for fx in synced_fixtures:
                conn.execute(
                    """
                    INSERT INTO fixtures (
                        league_id, kickoff_iso, home_team, away_team,
                        home_last_10_json, away_last_10_json, h2h_json, news_json, odds_json, is_demo
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (
                        fx["league_id"],
                        fx["kickoff_iso"],
                        fx["home_team"],
                        fx["away_team"],
                        json.dumps(fx["home_last_10"], ensure_ascii=False),
                        json.dumps(fx["away_last_10"], ensure_ascii=False),
                        json.dumps(fx["h2h"], ensure_ascii=False),
                        json.dumps(fx["news"], ensure_ascii=False),
                        json.dumps(fx["odds"], ensure_ascii=False),
                    ),
                )

    return {
        "league_id": league_id,
        "synced_count": len(synced_fixtures),
        "upcoming_found": len(upcoming),
        "odds_requests_remaining": odds_remaining,
        "warnings": warnings,
    }
