"""Tests for the Poisson model and FastAPI endpoints."""

from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient

from app.models.poisson import (
    H2HMatchStat,
    TeamMatchStat,
    compute_match_probabilities,
    estimate_expected_goals,
)


def test_poisson_probabilities_consistency() -> None:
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
    assert len(result["recommendations"]) > 0


def test_api_endpoints(tmp_path: Path) -> None:
    os.environ["DB_PATH"] = str(tmp_path / "test_futbol.db")
    from app.main import app

    with TestClient(app) as client:
        res_health = client.get("/api/health")
        assert res_health.status_code == 200
        assert res_health.json()["status"] == "ok"

        res_index = client.get("/")
        assert res_index.status_code == 200
        assert "Fútbol Predictor" in res_index.text

        res_leagues = client.get("/api/leagues")
        assert res_leagues.status_code == 200
        assert len(res_leagues.json()) >= 5

        res_best = client.get("/api/best-bets")
        assert res_best.status_code == 200
        data_best = res_best.json()
        assert len(data_best["best_picks"]) > 0
        fixture_id = data_best["fixtures"][0]["id"]

        res_detail = client.get(f"/api/fixtures/{fixture_id}")
        assert res_detail.status_code == 200
        assert len(res_detail.json()["home_last_10"]) == 10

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
        assert res_custom.json()["expected_goals"]["home"] > 0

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


def test_odds_matching_and_sync_endpoint(tmp_path: Path, monkeypatch) -> None:
    from app.services.odds_api import match_fixture_odds

    events = [
        {
            "home_team": "Real Madrid CF",
            "away_team": "Atletico Madrid",
            "bookmakers": [
                {
                    "markets": [
                        {
                            "key": "h2h",
                            "outcomes": [
                                {"name": "Real Madrid CF", "price": 1.85},
                                {"name": "Draw", "price": 3.55},
                                {"name": "Atletico Madrid", "price": 4.20},
                            ],
                        },
                        {
                            "key": "totals",
                            "outcomes": [
                                {"name": "Over", "point": 2.5, "price": 1.92},
                                {"name": "Under", "point": 2.5, "price": 1.90},
                            ],
                        },
                    ]
                }
            ],
        }
    ]
    matched = match_fixture_odds("Real Madrid", "Atlético Madrid", events)
    assert matched["home"] == 1.85
    assert matched["draw"] == 3.55
    assert matched["over_2_5"] == 1.92

    os.environ["DB_PATH"] = str(tmp_path / "test_sync.db")
    monkeypatch.setattr(
        "app.api.routes.sync_league",
        lambda league_id, max_fixtures=3: {
            "league_id": league_id,
            "synced_count": 2,
            "upcoming_found": 2,
            "odds_requests_remaining": "498",
            "warnings": [],
        },
    )
    from app.main import app

    with TestClient(app) as client:
        res_sync = client.post("/api/sync", json={"league_id": "PD", "max_fixtures": 2})
        assert res_sync.status_code == 200
        assert res_sync.json()["synced_count"] == 2


def test_vercel_db_path_resolution(monkeypatch) -> None:
    from app.db.database import get_db_path

    monkeypatch.delenv("DB_PATH", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    assert get_db_path() == Path("/tmp/futbol.db")


