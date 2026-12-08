"""Tests for the Poisson model, odds alias matching, DB, and FastAPI endpoints."""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from app.models.poisson import (
    H2HMatchStat,
    TeamMatchStat,
    compute_match_probabilities,
    estimate_expected_goals,
)


def test_poisson_two_complementary_picks() -> None:
    home_last_10 = [TeamMatchStat(2, 1, True) for _ in range(10)]
    away_last_10 = [TeamMatchStat(1, 2, False) for _ in range(10)]
    h2h = [H2HMatchStat(2, 0), H2HMatchStat(1, 1)]

    lam_h, lam_a = estimate_expected_goals(home_last_10, away_last_10, h2h)
    assert lam_h > lam_a

    result = compute_match_probabilities(
        lam_h,
        lam_a,
        odds={"home": 1.90, "draw": 3.50, "away": 4.20, "over_2_5": 1.95},
    )
    m = result["markets"]
    assert 99.5 <= (m["1x2"]["home_win"] + m["1x2"]["draw"] + m["1x2"]["away_win"]) <= 100.5
    assert 99.5 <= (m["totals"]["over_2_5"] + m["totals"]["under_2_5"]) <= 100.5
    assert 99.5 <= (m["btts"]["yes"] + m["btts"]["no"]) <= 100.5
    assert len(result["top_scores"]) == 3

    # Exactly 2 complementary picks: 1 Result + 1 Goals/BTTS
    recs = result["recommendations"]
    assert len(recs) == 2
    assert recs[0]["market"] in ("1X2", "Doble Oportunidad")
    assert recs[1]["market"] in ("Goles", "Ambos Anotan")


def test_even_match_without_odds_avoids_noisy_12() -> None:
    even_stats = [TeamMatchStat(1, 1, True) for _ in range(10)]
    lam_h, lam_a = estimate_expected_goals(even_stats, even_stats)
    result = compute_match_probabilities(lam_h, lam_a, odds=None)
    keys = [r["key"] for r in result["recommendations"]]
    assert "12" not in keys
    assert len(keys) == 2


def test_api_endpoints_without_demos(tmp_path: Path) -> None:
    os.environ["DB_PATH"] = str(tmp_path / "test_futbol.db")
    from app.db.database import get_connection
    from app.main import app

    with TestClient(app) as client:
        res_health = client.get("/api/health")
        assert res_health.status_code == 200
        assert res_health.json()["data_mode"] == "empty"

        res_index = client.get("/")
        assert res_index.status_code == 200
        assert "Fútbol Predictor" in res_index.text

        res_leagues = client.get("/api/leagues")
        assert res_leagues.status_code == 200
        assert len(res_leagues.json()) >= 5

        res_best_empty = client.get("/api/best-bets")
        assert res_best_empty.status_code == 200
        assert res_best_empty.json()["fixtures"] == []

        # Insert 1 real fixture for today and verify best-bets & detail
        today_kickoff = f"{date.today().isoformat()} 20:00"
        with get_connection() as conn:
            fx_id = conn.insert_returning_id(
                """
                INSERT INTO fixtures (
                    league_id, kickoff_iso, home_team, away_team,
                    home_last_10_json, away_last_10_json, h2h_json, news_json, odds_json, is_demo, synced_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    "PD",
                    today_kickoff,
                    "Barça",
                    "Atleti",
                    json.dumps([{"opponent": "Rival", "goals_for": 2, "goals_against": 1, "is_home": True}]),
                    json.dumps([{"opponent": "Rival", "goals_for": 1, "goals_against": 1, "is_home": False}]),
                    json.dumps([{"date": "2026-01-10", "home_team_goals": 2, "away_team_goals": 1}]),
                    json.dumps([]),
                    json.dumps({"home": 1.85, "over_2_5": 1.90}),
                    "2026-11-30T18:00:00+00:00",
                ),
            )

        res_best = client.get("/api/best-bets")
        assert res_best.status_code == 200
        assert len(res_best.json()["best_picks"]) == 2
        assert len(res_best.json()["fixtures"]) == 1

        res_detail = client.get(f"/api/fixtures/{fx_id}")
        assert res_detail.status_code == 200
        assert res_detail.json()["home_team"] == "Barça"

        res_custom = client.post(
            "/api/analyze-custom",
            json={
                "league_name": "Copa Libertadores",
                "home_team": "Palmeiras",
                "away_team": "Boca Juniors",
                "home_last_10": [{"goals_for": 2, "goals_against": 0, "is_home": True}],
                "away_last_10": [{"goals_for": 1, "goals_against": 1, "is_home": False}],
                "h2h_matches": [{"home_team_goals": 1, "away_team_goals": 1}],
                "odds": {"home": 1.85},
            },
        )
        assert res_custom.status_code == 200
        assert len(res_custom.json()["recommendations"]) == 2

        res_save = client.post(
            "/api/history",
            json={
                "league_name": "Copa Libertadores",
                "home_team": "Palmeiras",
                "away_team": "Boca Juniors",
                "market": "1X2",
                "selection": "Gana Local (1)",
                "model_prob": 55.2,
                "market_odd": 1.85,
                "ev_pct": 2.1,
            },
        )
        assert res_save.status_code == 201
        pred_id = res_save.json()["id"]

        res_patch = client.patch(f"/api/history/{pred_id}", json={"status": "won"})
        assert res_patch.status_code == 200

        res_hist = client.get("/api/history")
        assert res_hist.status_code == 200
        assert res_hist.json()["stats"]["won"] == 1


def test_odds_alias_matching_and_sync_endpoint(tmp_path: Path, monkeypatch) -> None:
    from app.services.odds_api import match_fixture_odds

    events = [
        {
            "home_team": "FC Barcelona",
            "away_team": "Atlético Madrid",
            "bookmakers": [
                {
                    "markets": [
                        {
                            "key": "h2h",
                            "outcomes": [
                                {"name": "FC Barcelona", "price": 1.78},
                                {"name": "Draw", "price": 3.80},
                                {"name": "Atlético Madrid", "price": 4.40},
                            ],
                        },
                        {
                            "key": "totals",
                            "outcomes": [
                                {"name": "Over", "point": 2.5, "price": 1.72},
                                {"name": "Under", "point": 2.5, "price": 2.10},
                            ],
                        },
                    ]
                }
            ],
        }
    ]
    matched = match_fixture_odds(
        "Barça",
        "Atleti",
        events,
        home_aliases=["FC Barcelona"],
        away_aliases=["Club Atlético de Madrid"],
    )
    assert matched["home"] == 1.78
    assert matched["away"] == 4.40
    assert matched["over_2_5"] == 1.72

    os.environ["DB_PATH"] = str(tmp_path / "test_sync.db")
    monkeypatch.setattr(
        "app.api.routes.sync_league",
        lambda league_id, max_fixtures=4, days_ahead=3: {
            "league_id": league_id,
            "synced_count": 3,
            "upcoming_found": 5,
            "pending_to_sync": 2,
            "odds_requests_remaining": "495",
            "warnings": [],
        },
    )
    from app.main import app

    with TestClient(app) as client:
        res_sync = client.post("/api/sync", json={"league_id": "ALL", "max_fixtures": 4, "days_ahead": 3})
        assert res_sync.status_code == 200
        assert res_sync.json()["synced_count"] == 3


def test_vercel_db_path_resolution(monkeypatch) -> None:
    from app.db.database import get_db_path, is_postgres

    monkeypatch.delenv("DB_PATH", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_URL", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    assert get_db_path() == Path("/tmp/futbol.db")
    assert is_postgres() is False
