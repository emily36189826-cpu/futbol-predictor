"""SQLite storage and seed data for Phase 1."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = BASE_DIR / "data" / "futbol.db"
_INITIALIZED_PATHS: set[str] = set()


def get_db_path() -> Path:
    """Return configured SQLite path (env override, /tmp on Vercel, or local data dir)."""
    override = os.getenv("DB_PATH")
    if override:
        return Path(override)
    if os.getenv("VERCEL"):
        return Path("/tmp/futbol.db")
    return DEFAULT_DB_PATH


def _open_connection(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection, ensuring schema and seed data exist."""
    db_path = get_db_path()
    path_key = str(db_path)
    if path_key not in _INITIALIZED_PATHS or not db_path.exists():
        init_db()

    conn = _open_connection(db_path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    """Create tables if needed and seed initial demo fixtures when empty."""
    db_path = get_db_path()
    conn = _open_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS leagues (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                region TEXT NOT NULL,
                source_mode TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS fixtures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                league_id TEXT NOT NULL,
                kickoff_iso TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                home_last_10_json TEXT NOT NULL,
                away_last_10_json TEXT NOT NULL,
                h2h_json TEXT NOT NULL,
                news_json TEXT NOT NULL,
                odds_json TEXT NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (league_id) REFERENCES leagues(id)
            );

            CREATE TABLE IF NOT EXISTS team_cache (
                team_id INTEGER PRIMARY KEY,
                team_name TEXT NOT NULL,
                matches_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS prediction_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                league_name TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                market TEXT NOT NULL,
                selection TEXT NOT NULL,
                model_prob REAL NOT NULL,
                market_odd REAL,
                ev_pct REAL,
                notes TEXT,
                status TEXT NOT NULL DEFAULT 'pending'
            );
            """
        )

        existing = conn.execute("SELECT COUNT(*) FROM leagues").fetchone()[0]
        if existing == 0:
            _seed_demo_data(conn)
        conn.commit()
        _INITIALIZED_PATHS.add(str(db_path))
    finally:
        conn.close()


def _seed_demo_data(conn: sqlite3.Connection) -> None:
    leagues = [
        ("PD", "LaLiga", "España", "auto"),
        ("PL", "Premier League", "Inglaterra", "auto"),
        ("BL1", "Bundesliga", "Alemania", "auto"),
        ("SA", "Serie A", "Italia", "auto"),
        ("CL", "Champions League", "Europa", "auto"),
        ("LIB", "Copa Libertadores", "Sudamérica", "manual"),
        ("CA", "Copa América", "Sudamérica", "manual"),
    ]
    conn.executemany(
        "INSERT INTO leagues (id, name, region, source_mode) VALUES (?, ?, ?, ?)",
        leagues,
    )

    demo_fixtures: list[dict[str, Any]] = [
        {
            "league_id": "PD",
            "kickoff_iso": "2026-11-29 15:00",
            "home_team": "Real Madrid",
            "away_team": "Atlético Madrid",
            "home_last_10": [
                {"opponent": "Sevilla", "goals_for": 3, "goals_against": 1, "is_home": True},
                {"opponent": "Villarreal", "goals_for": 2, "goals_against": 1, "is_home": False},
                {"opponent": "Getafe", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Valencia", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Real Sociedad", "goals_for": 3, "goals_against": 1, "is_home": True},
                {"opponent": "Betis", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Celta", "goals_for": 2, "goals_against": 1, "is_home": False},
                {"opponent": "Osasuna", "goals_for": 4, "goals_against": 0, "is_home": True},
                {"opponent": "Athletic", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Girona", "goals_for": 2, "goals_against": 1, "is_home": True},
            ],
            "away_last_10": [
                {"opponent": "Alavés", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Mallorca", "goals_for": 1, "goals_against": 0, "is_home": False},
                {"opponent": "Barcelona", "goals_for": 1, "goals_against": 2, "is_home": False},
                {"opponent": "Rayo", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Espanyol", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Sevilla", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Las Palmas", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Girona", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Celta", "goals_for": 1, "goals_against": 0, "is_home": False},
                {"opponent": "Villarreal", "goals_for": 2, "goals_against": 2, "is_home": True},
            ],
            "h2h": [
                {"date": "2026-02-08", "home_team_goals": 1, "away_team_goals": 1},
                {"date": "2025-09-29", "home_team_goals": 1, "away_team_goals": 1},
                {"date": "2025-02-04", "home_team_goals": 2, "away_team_goals": 1},
                {"date": "2024-09-24", "home_team_goals": 1, "away_team_goals": 2},
            ],
            "news": [
                {
                    "title": "Real Madrid recupera a su extremo titular tras descanso programado",
                    "impact": "positivo_local",
                    "home_delta": 0.10,
                    "away_delta": 0.0,
                },
                {
                    "title": "Atlético llega con rotación defensiva por acumulación de minutos",
                    "impact": "neutro",
                    "home_delta": 0.05,
                    "away_delta": -0.05,
                },
            ],
            "odds": {
                "home": 1.85,
                "draw": 3.60,
                "away": 4.20,
                "1x": 1.24,
                "x2": 1.95,
                "12": 1.28,
                "over_2_5": 1.82,
                "under_2_5": 1.98,
                "btts_yes": 1.75,
                "btts_no": 2.02,
            },
        },
        {
            "league_id": "PL",
            "kickoff_iso": "2026-11-29 12:30",
            "home_team": "Arsenal",
            "away_team": "Chelsea",
            "home_last_10": [
                {"opponent": "Fulham", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Brighton", "goals_for": 2, "goals_against": 1, "is_home": False},
                {"opponent": "Newcastle", "goals_for": 3, "goals_against": 1, "is_home": True},
                {"opponent": "Aston Villa", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Brentford", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Everton", "goals_for": 3, "goals_against": 0, "is_home": True},
                {"opponent": "Tottenham", "goals_for": 2, "goals_against": 1, "is_home": False},
                {"opponent": "West Ham", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Wolves", "goals_for": 2, "goals_against": 0, "is_home": False},
                {"opponent": "Man United", "goals_for": 2, "goals_against": 1, "is_home": True},
            ],
            "away_last_10": [
                {"opponent": "Bournemouth", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Liverpool", "goals_for": 1, "goals_against": 2, "is_home": False},
                {"opponent": "Crystal Palace", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Forest", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Leicester", "goals_for": 3, "goals_against": 1, "is_home": True},
                {"opponent": "Brighton", "goals_for": 2, "goals_against": 2, "is_home": False},
                {"opponent": "Fulham", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Newcastle", "goals_for": 1, "goals_against": 2, "is_home": False},
                {"opponent": "West Ham", "goals_for": 3, "goals_against": 1, "is_home": True},
                {"opponent": "Everton", "goals_for": 1, "goals_against": 1, "is_home": False},
            ],
            "h2h": [
                {"date": "2026-03-16", "home_team_goals": 2, "away_team_goals": 1},
                {"date": "2025-11-10", "home_team_goals": 1, "away_team_goals": 1},
                {"date": "2025-04-23", "home_team_goals": 3, "away_team_goals": 0},
                {"date": "2024-10-21", "home_team_goals": 2, "away_team_goals": 2},
            ],
            "news": [
                {
                    "title": "Arsenal mantiene su defensa titular invicta en casa los últimos 3 juegos",
                    "impact": "positivo_local",
                    "home_delta": 0.08,
                    "away_delta": -0.05,
                }
            ],
            "odds": {
                "home": 1.72,
                "draw": 3.85,
                "away": 4.75,
                "1x": 1.20,
                "x2": 2.10,
                "12": 1.25,
                "over_2_5": 1.78,
                "under_2_5": 2.04,
                "btts_yes": 1.72,
                "btts_no": 2.08,
            },
        },
        {
            "league_id": "BL1",
            "kickoff_iso": "2026-11-29 14:30",
            "home_team": "Bayern München",
            "away_team": "Borussia Dortmund",
            "home_last_10": [
                {"opponent": "Mainz", "goals_for": 4, "goals_against": 1, "is_home": True},
                {"opponent": "Stuttgart", "goals_for": 2, "goals_against": 1, "is_home": False},
                {"opponent": "Freiburg", "goals_for": 3, "goals_against": 0, "is_home": True},
                {"opponent": "Leverkusen", "goals_for": 2, "goals_against": 2, "is_home": False},
                {"opponent": "Augsburg", "goals_for": 3, "goals_against": 1, "is_home": True},
                {"opponent": "Wolfsburg", "goals_for": 3, "goals_against": 1, "is_home": False},
                {"opponent": "Bremen", "goals_for": 4, "goals_against": 0, "is_home": True},
                {"opponent": "Frankfurt", "goals_for": 2, "goals_against": 2, "is_home": False},
                {"opponent": "Union", "goals_for": 3, "goals_against": 0, "is_home": True},
                {"opponent": "Hoffenheim", "goals_for": 2, "goals_against": 1, "is_home": False},
            ],
            "away_last_10": [
                {"opponent": "Leipzig", "goals_for": 2, "goals_against": 2, "is_home": True},
                {"opponent": "Gladbach", "goals_for": 2, "goals_against": 1, "is_home": False},
                {"opponent": "Bochum", "goals_for": 3, "goals_against": 1, "is_home": True},
                {"opponent": "Stuttgart", "goals_for": 1, "goals_against": 2, "is_home": False},
                {"opponent": "Freiburg", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Mainz", "goals_for": 2, "goals_against": 2, "is_home": False},
                {"opponent": "Augsburg", "goals_for": 3, "goals_against": 1, "is_home": True},
                {"opponent": "Frankfurt", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Wolfsburg", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Union", "goals_for": 1, "goals_against": 1, "is_home": False},
            ],
            "h2h": [
                {"date": "2026-04-12", "home_team_goals": 3, "away_team_goals": 1},
                {"date": "2025-11-30", "home_team_goals": 2, "away_team_goals": 2},
                {"date": "2025-03-30", "home_team_goals": 2, "away_team_goals": 1},
                {"date": "2024-11-04", "home_team_goals": 4, "away_team_goals": 1},
            ],
            "news": [
                {
                    "title": "Der Klassiker con ritmo ofensivo alto: ambos delanteros centros disponibles",
                    "impact": "goles_arriba",
                    "home_delta": 0.12,
                    "away_delta": 0.08,
                }
            ],
            "odds": {
                "home": 1.55,
                "draw": 4.40,
                "away": 5.20,
                "1x": 1.15,
                "x2": 2.38,
                "12": 1.20,
                "over_2_5": 1.52,
                "under_2_5": 2.48,
                "btts_yes": 1.58,
                "btts_no": 2.30,
            },
        },
        {
            "league_id": "SA",
            "kickoff_iso": "2026-11-29 14:45",
            "home_team": "Inter",
            "away_team": "AC Milan",
            "home_last_10": [
                {"opponent": "Roma", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Lazio", "goals_for": 1, "goals_against": 0, "is_home": False},
                {"opponent": "Fiorentina", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Napoli", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Torino", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Bologna", "goals_for": 1, "goals_against": 0, "is_home": True},
                {"opponent": "Atalanta", "goals_for": 2, "goals_against": 1, "is_home": False},
                {"opponent": "Udinese", "goals_for": 3, "goals_against": 1, "is_home": True},
                {"opponent": "Juventus", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Genoa", "goals_for": 2, "goals_against": 0, "is_home": True},
            ],
            "away_last_10": [
                {"opponent": "Juventus", "goals_for": 1, "goals_against": 1, "is_home": True},
                {"opponent": "Bologna", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Torino", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Napoli", "goals_for": 0, "goals_against": 1, "is_home": False},
                {"opponent": "Roma", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Fiorentina", "goals_for": 1, "goals_against": 2, "is_home": False},
                {"opponent": "Lazio", "goals_for": 1, "goals_against": 0, "is_home": True},
                {"opponent": "Atalanta", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Verona", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Empoli", "goals_for": 1, "goals_against": 0, "is_home": False},
            ],
            "h2h": [
                {"date": "2026-04-22", "home_team_goals": 2, "away_team_goals": 0},
                {"date": "2026-01-06", "home_team_goals": 1, "away_team_goals": 1},
                {"date": "2025-09-22", "home_team_goals": 1, "away_team_goals": 2},
                {"date": "2025-04-22", "home_team_goals": 2, "away_team_goals": 1},
            ],
            "news": [
                {
                    "title": "Derby della Madonnina: ambos equipos priorizan orden táctico en mediocampo",
                    "impact": "neutro",
                    "home_delta": 0.0,
                    "away_delta": -0.05,
                }
            ],
            "odds": {
                "home": 1.92,
                "draw": 3.45,
                "away": 4.10,
                "1x": 1.25,
                "x2": 1.88,
                "12": 1.30,
                "over_2_5": 2.08,
                "under_2_5": 1.76,
                "btts_yes": 1.90,
                "btts_no": 1.86,
            },
        },
        {
            "league_id": "LIB",
            "kickoff_iso": "2026-11-29 19:30",
            "home_team": "Flamengo",
            "away_team": "River Plate",
            "home_last_10": [
                {"opponent": "Palmeiras", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Botafogo", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "São Paulo", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Atlético-MG", "goals_for": 2, "goals_against": 1, "is_home": False},
                {"opponent": "Grêmio", "goals_for": 3, "goals_against": 1, "is_home": True},
                {"opponent": "Internacional", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Cruzeiro", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Fluminense", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Bahia", "goals_for": 1, "goals_against": 0, "is_home": False},
                {"opponent": "Fortaleza", "goals_for": 2, "goals_against": 1, "is_home": True},
            ],
            "away_last_10": [
                {"opponent": "Boca Juniors", "goals_for": 1, "goals_against": 0, "is_home": True},
                {"opponent": "Racing", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "Talleres", "goals_for": 2, "goals_against": 0, "is_home": True},
                {"opponent": "Estudiantes", "goals_for": 1, "goals_against": 1, "is_home": False},
                {"opponent": "San Lorenzo", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Independiente", "goals_for": 1, "goals_against": 0, "is_home": False},
                {"opponent": "Vélez", "goals_for": 1, "goals_against": 1, "is_home": True},
                {"opponent": "Rosario Central", "goals_for": 2, "goals_against": 1, "is_home": True},
                {"opponent": "Huracán", "goals_for": 0, "goals_against": 1, "is_home": False},
                {"opponent": "Lanús", "goals_for": 2, "goals_against": 1, "is_home": True},
            ],
            "h2h": [
                {"date": "2019-11-23", "home_team_goals": 2, "away_team_goals": 1},
                {"date": "2018-05-23", "home_team_goals": 0, "away_team_goals": 0},
                {"date": "2018-02-28", "home_team_goals": 2, "away_team_goals": 2},
            ],
            "news": [
                {
                    "title": "Partido cargado manualmente (modo Sudamérica / Flashscore)",
                    "impact": "info",
                    "home_delta": 0.0,
                    "away_delta": 0.0,
                }
            ],
            "odds": {
                "home": 1.98,
                "draw": 3.30,
                "away": 3.90,
                "1x": 1.25,
                "x2": 1.78,
                "12": 1.32,
                "over_2_5": 2.05,
                "under_2_5": 1.78,
                "btts_yes": 1.92,
                "btts_no": 1.85,
            },
        },
    ]

    for item in demo_fixtures:
        conn.execute(
            """
            INSERT INTO fixtures (
                league_id, kickoff_iso, home_team, away_team,
                home_last_10_json, away_last_10_json, h2h_json, news_json, odds_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item["league_id"],
                item["kickoff_iso"],
                item["home_team"],
                item["away_team"],
                json.dumps(item["home_last_10"], ensure_ascii=False),
                json.dumps(item["away_last_10"], ensure_ascii=False),
                json.dumps(item["h2h"], ensure_ascii=False),
                json.dumps(item["news"], ensure_ascii=False),
                json.dumps(item["odds"], ensure_ascii=False),
            ),
        )
