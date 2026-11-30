"""Unified SQLite / PostgreSQL storage layer without demo fixtures."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = BASE_DIR / "data" / "futbol.db"
_INITIALIZED_TARGETS: set[str] = set()


def get_postgres_url() -> str | None:
    """Return Postgres connection URL if configured (Neon / Supabase / Vercel)."""
    url = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or ""
    url = url.strip()
    return url if url else None


def get_db_path() -> Path:
    """Return configured SQLite path (env override, /tmp on Vercel, or local data dir)."""
    override = os.getenv("DB_PATH")
    if override:
        return Path(override)
    if os.getenv("VERCEL"):
        return Path("/tmp/futbol.db")
    return DEFAULT_DB_PATH


def is_postgres() -> bool:
    return get_postgres_url() is not None


class DBConnection:
    """Thin database wrapper providing uniform ?-placeholder queries across SQLite and Postgres."""

    def __init__(self, raw_conn: Any, postgres: bool) -> None:
        self._conn = raw_conn
        self.postgres = postgres

    def _adapt_sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.postgres else sql

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> Any:
        adapted = self._adapt_sql(sql)
        if self.postgres:
            cur = self._conn.cursor()
            cur.execute(adapted, tuple(params))
            return cur
        return self._conn.execute(adapted, tuple(params))

    def executemany(self, sql: str, seq_of_params: list[tuple[Any, ...]]) -> None:
        adapted = self._adapt_sql(sql)
        if self.postgres:
            cur = self._conn.cursor()
            cur.executemany(adapted, seq_of_params)
            return
        self._conn.executemany(adapted, seq_of_params)

    def insert_returning_id(self, sql: str, params: tuple[Any, ...] | list[Any]) -> int:
        if self.postgres:
            cur = self.execute(f"{sql.rstrip(';')} RETURNING id", params)
            row = cur.fetchone()
            return int(row["id"])
        cur = self.execute(sql, params)
        return int(cur.lastrowid)


def _open_raw_connection() -> tuple[Any, bool, str]:
    pg_url = get_postgres_url()
    if pg_url:
        import psycopg
        from psycopg.rows import dict_row

        conn = psycopg.connect(pg_url, row_factory=dict_row)
        return conn, True, pg_url

    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    return conn, False, str(db_path)


@contextmanager
def get_connection() -> Iterator[DBConnection]:
    """Yield a wrapped DB connection, ensuring schema and leagues exist."""
    target_key = get_postgres_url() or str(get_db_path())
    needs_file = (not is_postgres()) and (not get_db_path().exists())
    if target_key not in _INITIALIZED_TARGETS or needs_file:
        init_db()

    raw_conn, pg, _ = _open_raw_connection()
    db = DBConnection(raw_conn, pg)
    try:
        yield db
        raw_conn.commit()
    except Exception:
        raw_conn.rollback()
        raise
    finally:
        raw_conn.close()


def init_db() -> None:
    """Create tables if needed, seed leagues catalog, and remove legacy demo fixtures."""
    raw_conn, pg, target_key = _open_raw_connection()
    db = DBConnection(raw_conn, pg)
    id_col = "SERIAL PRIMARY KEY" if pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    now_expr = "CURRENT_TIMESTAMP" if pg else "(datetime('now'))"

    try:
        statements = [
            """
            CREATE TABLE IF NOT EXISTS leagues (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                region TEXT NOT NULL,
                source_mode TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1
            )
            """,
            f"""
            CREATE TABLE IF NOT EXISTS fixtures (
                id {id_col},
                league_id TEXT NOT NULL,
                kickoff_iso TEXT NOT NULL,
                home_team TEXT NOT NULL,
                away_team TEXT NOT NULL,
                home_last_10_json TEXT NOT NULL,
                away_last_10_json TEXT NOT NULL,
                h2h_json TEXT NOT NULL,
                news_json TEXT NOT NULL,
                odds_json TEXT NOT NULL,
                is_demo INTEGER NOT NULL DEFAULT 0,
                synced_at TEXT NOT NULL DEFAULT ''
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS team_cache (
                team_id INTEGER PRIMARY KEY,
                team_name TEXT NOT NULL,
                matches_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS sync_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """,
            f"""
            CREATE TABLE IF NOT EXISTS prediction_history (
                id {id_col},
                created_at TEXT NOT NULL DEFAULT {now_expr},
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
            )
            """,
        ]

        for stmt in statements:
            db.execute(stmt)

        # Ensure synced_at column exists on pre-existing SQLite databases
        if not pg:
            cols = {r["name"] for r in db.execute("PRAGMA table_info(fixtures)").fetchall()}
            if "synced_at" not in cols:
                db.execute("ALTER TABLE fixtures ADD COLUMN synced_at TEXT NOT NULL DEFAULT ''")

        # Remove any legacy demo fixtures as requested
        db.execute("DELETE FROM fixtures WHERE is_demo = 1")

        existing = db.execute("SELECT COUNT(*) AS cnt FROM leagues").fetchone()
        cnt = existing["cnt"] if isinstance(existing, dict) else existing[0]
        if cnt == 0:
            _seed_leagues(db)

        raw_conn.commit()
        _INITIALIZED_TARGETS.add(target_key)
    finally:
        raw_conn.close()


def _seed_leagues(db: DBConnection) -> None:
    leagues = [
        ("PD", "LaLiga", "España", "auto"),
        ("PL", "Premier League", "Inglaterra", "auto"),
        ("BL1", "Bundesliga", "Alemania", "auto"),
        ("SA", "Serie A", "Italia", "auto"),
        ("CL", "Champions League", "Europa", "auto"),
        ("LIB", "Copa Libertadores", "Sudamérica", "manual"),
        ("CA", "Copa América", "Sudamérica", "manual"),
    ]
    db.executemany(
        "INSERT INTO leagues (id, name, region, source_mode) VALUES (?, ?, ?, ?)",
        leagues,
    )
