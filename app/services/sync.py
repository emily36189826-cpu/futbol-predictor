"""Token-saving synchronization orchestrator for Today + Next 3 Days."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.config import get_settings
from app.db.database import get_connection
from app.services.football_data import AUTO_LEAGUES, FootballDataClient, FootballDataError
from app.services.news_gemini import analyze_news_with_gemini, fetch_rss_headlines
from app.services.odds_api import fetch_league_odds, match_fixture_odds


def _get_cached_team_matches(team_id: int, max_age_hours: int = 24) -> list[dict[str, Any]] | None:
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


def _set_meta(key: str, value: str) -> None:
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO sync_meta (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )


def get_sync_meta() -> dict[str, str]:
    with get_connection() as conn:
        rows = conn.execute("SELECT key, value FROM sync_meta").fetchall()
    return {r["key"]: r["value"] for r in rows}


def _existing_fresh_fixtures(min_age_hours: int = 8) -> set[tuple[str, str, str]]:
    """Return (league_id, home_team, away_team) already synced recently to avoid wasting calls."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=min_age_hours)
    fresh: set[tuple[str, str, str]] = set()
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT league_id, home_team, away_team, synced_at FROM fixtures WHERE is_demo = 0"
        ).fetchall()
    for r in rows:
        synced_at = r["synced_at"]
        if not synced_at:
            continue
        try:
            if datetime.fromisoformat(synced_at) >= cutoff:
                fresh.add((r["league_id"], r["home_team"], r["away_team"]))
        except ValueError:
            continue
    return fresh


def sync_league(league_id: str = "ALL", max_fixtures: int = 4, days_ahead: int = 3) -> dict[str, Any]:
    """Sync upcoming matches (today + next 3 days) across all auto leagues or one league.

    Respects football-data.org's 10 req/min limit and caches teams/fixtures to minimize token usage.
    """
    if league_id != "ALL" and league_id not in AUTO_LEAGUES:
        raise ValueError(f"La liga {league_id} usa entrada manual (no API automática).")

    settings = get_settings()
    if not settings.football_data_api_key:
        raise FootballDataError("Falta FOOTBALL_DATA_API_KEY en la configuración.")

    fd_client = FootballDataClient(settings.football_data_api_key)
    upcoming = fd_client.fetch_upcoming_matches(league_id, days_ahead=days_ahead, limit=18)
    calls_used = 1
    max_calls_per_run = 9

    fresh_keys = _existing_fresh_fixtures(min_age_hours=8)
    candidates = []
    for m in upcoming:
        comp_code = m.get("competition", {}).get("code") or league_id
        if comp_code not in AUTO_LEAGUES:
            continue
        h_name = m["homeTeam"].get("shortName") or m["homeTeam"].get("name", "Local")
        a_name = m["awayTeam"].get("shortName") or m["awayTeam"].get("name", "Visita")
        if (comp_code, h_name, a_name) in fresh_keys:
            continue
        candidates.append((comp_code, m))

    selected = candidates[:max_fixtures]
    needed_leagues = {comp for comp, _ in selected}

    odds_by_league: dict[str, list[dict[str, Any]]] = {}
    odds_remaining: str | None = None
    for comp in needed_leagues:
        events, rem = fetch_league_odds(settings.the_odds_api_key, comp)
        odds_by_league[comp] = events
        if rem is not None:
            odds_remaining = rem

    synced_fixtures: list[dict[str, Any]] = []
    warnings: list[str] = []
    now_iso = datetime.now(timezone.utc).isoformat()

    for comp_code, m in selected:
        match_id = int(m["id"])
        home_obj = m["homeTeam"]
        away_obj = m["awayTeam"]
        home_id = int(home_obj["id"])
        away_id = int(away_obj["id"])
        home_name = home_obj.get("shortName") or home_obj.get("name", "Local")
        away_name = away_obj.get("shortName") or away_obj.get("name", "Visita")
        home_full = home_obj.get("name", home_name)
        away_full = away_obj.get("name", away_name)
        kickoff = (m.get("utcDate") or "")[:16].replace("T", " ")

        home_last_10 = _get_cached_team_matches(home_id)
        if home_last_10 is None:
            if calls_used >= max_calls_per_run:
                warnings.append("Límite por minuto preventivo alcanzado; pulsa de nuevo en 60s para completar más partidos.")
                break
            try:
                home_last_10 = fd_client.fetch_team_last_10(home_id)
                calls_used += 1
                _save_cached_team_matches(home_id, home_name, home_last_10)
            except FootballDataError as exc:
                warnings.append(str(exc))
                break

        away_last_10 = _get_cached_team_matches(away_id)
        if away_last_10 is None:
            if calls_used >= max_calls_per_run:
                warnings.append("Límite por minuto preventivo alcanzado; pulsa de nuevo en 60s para completar más partidos.")
                break
            try:
                away_last_10 = fd_client.fetch_team_last_10(away_id)
                calls_used += 1
                _save_cached_team_matches(away_id, away_name, away_last_10)
            except FootballDataError as exc:
                warnings.append(str(exc))
                break

        h2h: list[dict[str, Any]] = []
        if calls_used < max_calls_per_run:
            try:
                h2h = fd_client.fetch_h2h(match_id, home_id, away_id, limit=6)
                calls_used += 1
            except FootballDataError as exc:
                warnings.append(str(exc))

        headlines = fetch_rss_headlines(home_full, away_full)
        news = analyze_news_with_gemini(settings.gemini_api_key, home_name, away_name, headlines)
        odds = match_fixture_odds(
            home_name,
            away_name,
            odds_by_league.get(comp_code, []),
            home_aliases=[home_full],
            away_aliases=[away_full],
        )

        synced_fixtures.append(
            {
                "league_id": comp_code,
                "kickoff_iso": kickoff,
                "home_team": home_name,
                "away_team": away_name,
                "home_last_10": home_last_10,
                "away_last_10": away_last_10,
                "h2h": h2h,
                "news": news,
                "odds": odds,
                "synced_at": now_iso,
            }
        )

    yesterday_str = (date.today() - timedelta(days=1)).isoformat()
    with get_connection() as conn:
        conn.execute("DELETE FROM fixtures WHERE is_demo = 1 OR kickoff_iso < ?", (yesterday_str,))
        for fx in synced_fixtures:
            conn.execute(
                "DELETE FROM fixtures WHERE league_id = ? AND home_team = ? AND away_team = ?",
                (fx["league_id"], fx["home_team"], fx["away_team"]),
            )
            conn.execute(
                """
                INSERT INTO fixtures (
                    league_id, kickoff_iso, home_team, away_team,
                    home_last_10_json, away_last_10_json, h2h_json, news_json, odds_json, is_demo, synced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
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
                    fx["synced_at"],
                ),
            )

    _set_meta("last_sync_at", now_iso)
    if odds_remaining is not None:
        _set_meta("odds_requests_remaining", odds_remaining)

    return {
        "league_id": league_id,
        "synced_count": len(synced_fixtures),
        "upcoming_found": len(upcoming),
        "pending_to_sync": max(0, len(candidates) - len(synced_fixtures)),
        "odds_requests_remaining": odds_remaining,
        "warnings": warnings,
    }
