"""Client for football-data.org v4 API."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import httpx

BASE_URL = "https://api.football-data.org/v4"
AUTO_LEAGUES = {"PD", "PL", "BL1", "SA", "CL"}


class FootballDataError(Exception):
    """Raised when football-data.org returns an error."""


class FootballDataClient:
    """Thin httpx client for football-data.org v4."""

    def __init__(self, api_key: str, timeout: float = 15.0) -> None:
        self.api_key = api_key
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"X-Auth-Token": self.api_key}

    def _get(self, client: httpx.Client, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        resp = client.get(f"{BASE_URL}{path}", headers=self._headers(), params=params, timeout=self.timeout)
        if resp.status_code == 429:
            raise FootballDataError("Límite de peticiones por minuto alcanzado en football-data.org (10/min). Espera 60s.")
        if resp.status_code in (401, 403):
            raise FootballDataError("Token inválido o competencia no cubierta en football-data.org.")
        if resp.status_code >= 400:
            raise FootballDataError(f"Error HTTP {resp.status_code} en football-data.org.")
        return resp.json()

    def fetch_upcoming_matches(
        self,
        league_code: str | None = "ALL",
        days_ahead: int = 3,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        """Fetch upcoming fixtures for all auto leagues in 1 call, or a single league."""
        today = date.today()
        end_date = today + timedelta(days=days_ahead)

        if league_code and league_code != "ALL":
            if league_code not in AUTO_LEAGUES:
                return []
            path = f"/competitions/{league_code}/matches"
            params = {"dateFrom": today.isoformat(), "dateTo": end_date.isoformat()}
        else:
            path = "/matches"
            params = {
                "competitions": ",".join(sorted(AUTO_LEAGUES)),
                "dateFrom": today.isoformat(),
                "dateTo": end_date.isoformat(),
            }

        with httpx.Client() as client:
            data = self._get(client, path, params=params)

        matches = [
            m
            for m in data.get("matches", [])
            if m.get("status") in ("SCHEDULED", "TIMED")
            and m.get("homeTeam", {}).get("id")
            and m.get("awayTeam", {}).get("id")
        ]
        matches.sort(key=lambda m: m.get("utcDate", ""))
        return matches[:limit]

    def fetch_team_last_10(self, team_id: int) -> list[dict[str, Any]]:
        """Fetch last 10 finished matches normalized from team_id perspective."""
        with httpx.Client() as client:
            data = self._get(
                client,
                f"/teams/{team_id}/matches",
                params={"status": "FINISHED", "limit": 10},
            )

        normalized: list[dict[str, Any]] = []
        raw_matches = sorted(
            data.get("matches", []),
            key=lambda m: m.get("utcDate", ""),
            reverse=True,
        )
        for m in raw_matches[:10]:
            score_ft = m.get("score", {}).get("fullTime", {})
            hg = score_ft.get("home")
            ag = score_ft.get("away")
            if hg is None or ag is None:
                continue

            is_home = m.get("homeTeam", {}).get("id") == team_id
            opponent = (
                m.get("awayTeam", {}).get("shortName") or m.get("awayTeam", {}).get("name", "Rival")
                if is_home
                else m.get("homeTeam", {}).get("shortName") or m.get("homeTeam", {}).get("name", "Rival")
            )
            normalized.append(
                {
                    "date": (m.get("utcDate") or "")[:10],
                    "opponent": opponent,
                    "goals_for": int(hg if is_home else ag),
                    "goals_against": int(ag if is_home else hg),
                    "is_home": is_home,
                }
            )
        return normalized

    def fetch_h2h(self, match_id: int, home_team_id: int, away_team_id: int, limit: int = 6) -> list[dict[str, Any]]:
        """Fetch head-to-head matches normalized to current home vs away teams."""
        with httpx.Client() as client:
            data = self._get(client, f"/matches/{match_id}/head2head", params={"limit": limit})

        normalized: list[dict[str, Any]] = []
        for m in data.get("matches", []):
            if m.get("status") != "FINISHED":
                continue
            score_ft = m.get("score", {}).get("fullTime", {})
            hg = score_ft.get("home")
            ag = score_ft.get("away")
            if hg is None or ag is None:
                continue

            m_home_id = m.get("homeTeam", {}).get("id")
            if m_home_id == home_team_id:
                norm_home, norm_away = int(hg), int(ag)
            elif m_home_id == away_team_id:
                norm_home, norm_away = int(ag), int(hg)
            else:
                continue

            normalized.append(
                {
                    "date": (m.get("utcDate") or "")[:10],
                    "home_team_goals": norm_home,
                    "away_team_goals": norm_away,
                }
            )
        return normalized
