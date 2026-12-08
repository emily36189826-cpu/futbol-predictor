"""FastAPI routes for football match analysis, best bets, and history."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.config import get_settings
from app.db.database import get_connection, is_postgres
from app.models.dixon_coles import goles_esperados
from app.models.poisson import (
    H2HMatchStat,
    TeamMatchStat,
    compute_match_probabilities,
    estimate_expected_goals,
)
from app.services.football_data import FootballDataError
from app.services.sync import get_sync_meta, sync_league

router = APIRouter(prefix="/api", tags=["predictor"])


class MatchStatInput(BaseModel):
    opponent: str = "Rival"
    goals_for: int = Field(ge=0, le=15)
    goals_against: int = Field(ge=0, le=15)
    is_home: bool = True


class H2HInput(BaseModel):
    date: str = ""
    home_team_goals: int = Field(ge=0, le=15)
    away_team_goals: int = Field(ge=0, le=15)


class CustomAnalyzeRequest(BaseModel):
    league_name: str = Field(min_length=2, max_length=80)
    home_team: str = Field(min_length=2, max_length=80)
    away_team: str = Field(min_length=2, max_length=80)
    home_last_10: list[MatchStatInput] = Field(default_factory=list, max_length=10)
    away_last_10: list[MatchStatInput] = Field(default_factory=list, max_length=10)
    h2h_matches: list[H2HInput] = Field(default_factory=list, max_length=10)
    news_impact_home: float = Field(default=0.0, ge=-0.6, le=0.6)
    news_impact_away: float = Field(default=0.0, ge=-0.6, le=0.6)
    news_note: str = ""
    odds: dict[str, float] = Field(default_factory=dict)


class SaveHistoryRequest(BaseModel):
    league_name: str
    home_team: str
    away_team: str
    market: str
    selection: str
    model_prob: float
    market_odd: float | None = None
    ev_pct: float | None = None
    notes: str = ""


class UpdateHistoryStatusRequest(BaseModel):
    status: str = Field(pattern="^(pending|won|lost)$")


class SyncRequest(BaseModel):
    league_id: str = Field(default="ALL", min_length=2, max_length=10)
    max_fixtures: int = Field(default=4, ge=1, le=8)
    days_ahead: int = Field(default=3, ge=1, le=7)


def _summarize_last_10(matches: list[dict[str, Any]]) -> dict[str, Any]:
    if not matches:
        return {"count": 0, "wins": 0, "draws": 0, "losses": 0, "gf": 0, "ga": 0, "form": []}

    wins = draws = losses = gf = ga = 0
    form: list[str] = []
    for m in matches[:10]:
        f_g = int(m["goals_for"])
        a_g = int(m["goals_against"])
        gf += f_g
        ga += a_g
        if f_g > a_g:
            wins += 1
            form.append("G")
        elif f_g == a_g:
            draws += 1
            form.append("E")
        else:
            losses += 1
            form.append("P")

    count = len(matches[:10])
    return {
        "count": count,
        "wins": wins,
        "draws": draws,
        "losses": losses,
        "avg_gf": round(gf / count, 2),
        "avg_ga": round(ga / count, 2),
        "form": form,
    }


def _analyze_fixture_row(row: Any) -> dict[str, Any]:
    home_raw = json.loads(row["home_last_10_json"])
    away_raw = json.loads(row["away_last_10_json"])
    h2h_raw = json.loads(row["h2h_json"])
    news_raw = json.loads(row["news_json"])
    odds_raw = json.loads(row["odds_json"])

    home_stats = [
        TeamMatchStat(
            goals_for=int(m["goals_for"]),
            goals_against=int(m["goals_against"]),
            is_home=bool(m.get("is_home", True)),
        )
        for m in home_raw
    ]
    away_stats = [
        TeamMatchStat(
            goals_for=int(m["goals_for"]),
            goals_against=int(m["goals_against"]),
            is_home=bool(m.get("is_home", False)),
        )
        for m in away_raw
    ]
    h2h_stats = [
        H2HMatchStat(
            home_team_goals=int(m["home_team_goals"]),
            away_team_goals=int(m["away_team_goals"]),
        )
        for m in h2h_raw
    ]

    news_home = sum(float(n.get("home_delta", 0.0)) for n in news_raw)
    news_away = sum(float(n.get("away_delta", 0.0)) for n in news_raw)

    # --- Modelo Dixon-Coles (3 temporadas de datos reales) ---
    dc = goles_esperados(row["league_name"], row["home_team"], row["away_team"])
    if dc is not None:
        lam_home, lam_away = dc
        lam_home = max(0.25, min(4.0, lam_home + news_home))
        lam_away = max(0.25, min(4.0, lam_away + news_away))
    else:
        lam_home, lam_away = estimate_expected_goals(
            home_last_10=home_stats,
            away_last_10=away_stats,
            h2h_matches=h2h_stats,
            news_impact_home=news_home,
            news_impact_away=news_away,
        )
    # --- fin Dixon-Coles ---
    analysis = compute_match_probabilities(lam_home, lam_away, odds=odds_raw)

    return {
        "id": row["id"],
        "league_id": row["league_id"],
        "league_name": row["league_name"],
        "kickoff_iso": row["kickoff_iso"],
        "home_team": row["home_team"],
        "away_team": row["away_team"],
        "is_demo": bool(row["is_demo"]),
        "home_summary": _summarize_last_10(home_raw),
        "away_summary": _summarize_last_10(away_raw),
        "home_last_10": home_raw,
        "away_last_10": away_raw,
        "h2h": h2h_raw,
        "news": news_raw,
        "odds": odds_raw,
        **analysis,
    }


@router.get("/health")
def health() -> dict[str, Any]:
    settings = get_settings()
    meta = get_sync_meta()
    with get_connection() as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM fixtures WHERE is_demo = 0").fetchone()
        live_count = row["cnt"] if isinstance(row, dict) else row[0]
    return {
        "status": "ok",
        "phase": 3,
        "storage": "postgres" if is_postgres() else "sqlite",
        "data_mode": "live" if live_count > 0 else "empty",
        "live_fixtures": live_count,
        "last_sync_at": meta.get("last_sync_at"),
        "odds_requests_remaining": meta.get("odds_requests_remaining"),
        "keys_configured": {
            "football_data": bool(settings.football_data_api_key),
            "the_odds_api": bool(settings.the_odds_api_key),
            "gemini": bool(settings.gemini_api_key),
        },
    }


@router.post("/sync")
def sync_real_data(payload: SyncRequest) -> dict[str, Any]:
    try:
        return sync_league(
            payload.league_id,
            max_fixtures=payload.max_fixtures,
            days_ahead=payload.days_ahead,
        )
    except (FootballDataError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/leagues")
def list_leagues() -> list[dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, name, region, source_mode FROM leagues WHERE active = 1 ORDER BY rowid"
        ).fetchall()
    return [dict(r) for r in rows]


@router.get("/best-bets")
def get_best_bets(
    league_id: str | None = Query(default=None),
    market: str | None = Query(default=None),
    days: int = Query(default=3, ge=1, le=14),
) -> dict[str, Any]:
    today_str = date.today().isoformat()
    end_str = (date.today() + timedelta(days=days + 1)).isoformat()

    query = """
        SELECT f.*, l.name AS league_name
        FROM fixtures f
        JOIN leagues l ON l.id = f.league_id
        WHERE f.is_demo = 0
          AND f.kickoff_iso >= ?
          AND f.kickoff_iso < ?
    """
    params: list[Any] = [today_str, end_str]
    if league_id:
        query += " AND f.league_id = ?"
        params.append(league_id)
    query += " ORDER BY f.kickoff_iso ASC"

    with get_connection() as conn:
        rows = conn.execute(query, params).fetchall()

    fixtures = [_analyze_fixture_row(r) for r in rows]

    best_picks: list[dict[str, Any]] = []
    for fx in fixtures:
        for rec in fx["recommendations"]:
            if market and rec["market"] != market:
                continue
            best_picks.append(
                {
                    "fixture_id": fx["id"],
                    "league_id": fx["league_id"],
                    "league_name": fx["league_name"],
                    "kickoff_iso": fx["kickoff_iso"],
                    "home_team": fx["home_team"],
                    "away_team": fx["away_team"],
                    "is_demo": fx["is_demo"],
                    "expected_goals": fx["expected_goals"],
                    **rec,
                }
            )

    best_picks.sort(
        key=lambda p: (
            p["ev_pct"] if p["ev_pct"] is not None else -999.0,
            p["model_prob"],
        ),
        reverse=True,
    )

    return {
        "best_picks": best_picks[:16],
        "fixtures": [
            {
                "id": fx["id"],
                "league_id": fx["league_id"],
                "league_name": fx["league_name"],
                "kickoff_iso": fx["kickoff_iso"],
                "home_team": fx["home_team"],
                "away_team": fx["away_team"],
                "is_demo": fx["is_demo"],
                "expected_goals": fx["expected_goals"],
                "markets": fx["markets"],
                "recommendations": fx["recommendations"],
                "top_pick": fx["recommendations"][0] if fx["recommendations"] else None,
            }
            for fx in fixtures
        ],
    }


@router.get("/fixtures/{fixture_id}")
def get_fixture_detail(fixture_id: int) -> dict[str, Any]:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT f.*, l.name AS league_name
            FROM fixtures f
            JOIN leagues l ON l.id = f.league_id
            WHERE f.id = ?
            """,
            (fixture_id,),
        ).fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Partido no encontrado")
    return _analyze_fixture_row(row)


@router.post("/analyze-custom")
def analyze_custom_match(payload: CustomAnalyzeRequest) -> dict[str, Any]:
    home_raw = [m.model_dump() for m in payload.home_last_10]
    away_raw = [m.model_dump() for m in payload.away_last_10]
    h2h_raw = [m.model_dump() for m in payload.h2h_matches]

    home_stats = [
        TeamMatchStat(m["goals_for"], m["goals_against"], m["is_home"]) for m in home_raw
    ]
    away_stats = [
        TeamMatchStat(m["goals_for"], m["goals_against"], m["is_home"]) for m in away_raw
    ]
    h2h_stats = [
        H2HMatchStat(m["home_team_goals"], m["away_team_goals"]) for m in h2h_raw
    ]

    # --- Modelo Dixon-Coles (3 temporadas de datos reales) ---
    # Si liga y equipos existen usa sus fuerzas; si no, Poisson de forma.
    dc = goles_esperados(payload.league_name, payload.home_team, payload.away_team)
    if dc is not None:
        lam_home, lam_away = dc
        lam_home = max(0.25, min(4.0, lam_home + payload.news_impact_home))
        lam_away = max(0.25, min(4.0, lam_away + payload.news_impact_away))
    else:
        lam_home, lam_away = estimate_expected_goals(
            home_last_10=home_stats,
            away_last_10=away_stats,
            h2h_matches=h2h_stats,
            news_impact_home=payload.news_impact_home,
            news_impact_away=payload.news_impact_away,
        )
    # --- fin Dixon-Coles ---
    analysis = compute_match_probabilities(lam_home, lam_away, odds=payload.odds)

    return {
        "league_name": payload.league_name,
        "home_team": payload.home_team,
        "away_team": payload.away_team,
        "home_summary": _summarize_last_10(home_raw),
        "away_summary": _summarize_last_10(away_raw),
        "news_note": payload.news_note,
        "model_used": "dixon_coles" if dc is not None else "poisson_forma",
        **analysis,
    }


@router.get("/history")
def get_history() -> dict[str, Any]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT * FROM prediction_history ORDER BY id DESC LIMIT 100"
        ).fetchall()

    items = [dict(r) for r in rows]
    settled = [i for i in items if i["status"] in ("won", "lost")]
    won = sum(1 for i in settled if i["status"] == "won")
    hit_rate = round((won / len(settled)) * 100, 1) if settled else 0.0

    return {
        "stats": {
            "total": len(items),
            "won": won,
            "lost": len(settled) - won,
            "pending": len(items) - len(settled),
            "hit_rate": hit_rate,
        },
        "items": items,
    }


@router.post("/history", status_code=201)
def save_history(payload: SaveHistoryRequest) -> dict[str, Any]:
    with get_connection() as conn:
        new_id = conn.insert_returning_id(
            """
            INSERT INTO prediction_history (
                league_name, home_team, away_team, market, selection,
                model_prob, market_odd, ev_pct, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.league_name,
                payload.home_team,
                payload.away_team,
                payload.market,
                payload.selection,
                payload.model_prob,
                payload.market_odd,
                payload.ev_pct,
                payload.notes,
            ),
        )
    return {"id": new_id, "status": "pending"}


@router.patch("/history/{prediction_id}")
def update_history_status(
    prediction_id: int, payload: UpdateHistoryStatusRequest
) -> dict[str, Any]:
    with get_connection() as conn:
        cur = conn.execute(
            "UPDATE prediction_history SET status = ? WHERE id = ?",
            (payload.status, prediction_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Pronóstico no encontrado")
    return {"id": prediction_id, "status": payload.status}
