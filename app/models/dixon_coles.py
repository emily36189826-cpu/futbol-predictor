"""Fuerzas de ataque/defensa por equipo (modelo Dixon-Coles).

Sustituye al cálculo de goles esperados basado en "últimos 10 partidos":
en vez de mirar solo la forma reciente, usa la fuerza ofensiva y defensiva
que cada equipo ha demostrado a lo largo de 3 temporadas completas.

Si un equipo o una liga no están en las fortalezas, devuelve None y la app
usa automáticamente el modelo Poisson original (sin romperse).
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parent / "data"

# Liga de la app -> clave del archivo de fortalezas
LIGA_ALIAS = {
    "laliga": "laliga",
    "la liga": "laliga",
    "la liga ea sports": "laliga",
    "pd": "laliga",
    "premier league": "premier_league",
    "premier": "premier_league",
    "epl": "premier_league",
    "pl": "premier_league",
    "bundesliga": "bundesliga",
    "bl1": "bundesliga",
    "serie a": "serie_a",
    "sa": "serie_a",
    "ligue 1": "ligue_1",
    "ligue1": "ligue_1",
    "f1": "ligue_1",
    "champions league": "europa",
    "champions": "europa",
    "uefa champions league": "europa",
    "cl": "europa",
}

# Nombre "humano" (el que escribe el usuario) -> nombre interno de los datos
EQUIPO_ALIAS = {
    # LaLiga
    "athletic bilbao": "Ath Bilbao", "athletic club": "Ath Bilbao",
    "atletico madrid": "Ath Madrid", "atletico de madrid": "Ath Madrid",
    "real betis": "Betis", "betis": "Betis",
    "celta vigo": "Celta", "rc celta": "Celta", "celta de vigo": "Celta",
    "espanyol": "Espanol", "rcd espanyol": "Espanol",
    "real sociedad": "Sociedad",
    "rayo vallecano": "Vallecano",
    "real valladolid": "Valladolid",
    "deportivo alaves": "Alaves", "alaves": "Alaves",
    "ud almeria": "Almeria", "almeria": "Almeria",
    "cadiz cf": "Cadiz", "cadiz": "Cadiz",
    "elche cf": "Elche", "elche": "Elche",
    "getafe cf": "Getafe", "getafe": "Getafe",
    "girona fc": "Girona", "girona": "Girona",
    "granada cf": "Granada", "granada": "Granada",
    "ud las palmas": "Las Palmas", "las palmas": "Las Palmas",
    "leganes": "Leganes", "rcd mallorca": "Mallorca", "mallorca": "Mallorca",
    "ca osasuna": "Osasuna", "osasuna": "Osasuna",
    "sevilla fc": "Sevilla", "sevilla": "Sevilla",
    "valencia cf": "Valencia", "valencia": "Valencia",
    "villarreal cf": "Villarreal", "villarreal": "Villarreal",
    "real madrid": "Real Madrid", "fc barcelona": "Barcelona", "barcelona": "Barcelona",
    "barça": "Barcelona", "barca": "Barcelona", "fcb": "Barcelona",
    # Premier League
    "manchester united": "Man United", "man united": "Man United", "man utd": "Man United",
    "manchester city": "Man City", "man city": "Man City",
    "newcastle united": "Newcastle", "newcastle": "Newcastle",
    "nottingham forest": "Nott'm Forest", "nottm forest": "Nott'm Forest",
    "tottenham hotspur": "Tottenham", "tottenham": "Tottenham",
    "west ham united": "West Ham", "west ham": "West Ham",
    "brighton & hove albion": "Brighton", "brighton": "Brighton",
    "wolverhampton": "Wolves", "wolves": "Wolves",
    "leicester city": "Leicester", "leicester": "Leicester",
    "leeds united": "Leeds", "leeds": "Leeds",
    "sheffield united": "Sheffield United",
    "ipswich town": "Ipswich", "ipswich": "Ipswich",
    "afc bournemouth": "Bournemouth", "bournemouth": "Bournemouth",
    "crystal palace": "Crystal Palace", "fulham": "Fulham",
    "everton": "Everton", "aston villa": "Aston Villa",
    "arsenal": "Arsenal", "chelsea": "Chelsea", "liverpool": "Liverpool",
    "burnley": "Burnley", "southampton": "Southampton", "brentford": "Brentford",
    "luton": "Luton", "luton town": "Luton",
    # Bundesliga
    "bayern munich": "Bayern Munich", "bayern de munich": "Bayern Munich",
    "bayern": "Bayern Munich",
    "borussia dortmund": "Dortmund", "dortmund": "Dortmund", "bvb": "Dortmund",
    "bayer leverkusen": "Leverkusen", "leverkusen": "Leverkusen",
    "rb leipzig": "RB Leipzig", "leipzig": "RB Leipzig",
    "eintracht frankfurt": "Ein Frankfurt", "frankfurt": "Ein Frankfurt",
    "borussia monchengladbach": "M'gladbach", "gladbach": "M'gladbach",
    "monchengladbach": "M'gladbach",
    "vfl wolfsburg": "Wolfsburg", "wolfsburg": "Wolfsburg",
    "union berlin": "Union Berlin", "hertha berlin": "Hertha",
    "sc freiburg": "Freiburg", "freiburg": "Freiburg",
    "tsg hoffenheim": "Hoffenheim", "hoffenheim": "Hoffenheim",
    "mainz 05": "Mainz", "mainz": "Mainz",
    "fc augsburg": "Augsburg", "augsburg": "Augsburg",
    "werder bremen": "Werder Bremen", "bremen": "Werder Bremen",
    "vfb stuttgart": "Stuttgart", "stuttgart": "Stuttgart",
    "bochum": "Bochum", "heidenheim": "Heidenheim",
    "1. fc koln": "Koln", "koln": "Koln", "cologne": "Koln",
    "darmstadt": "Darmstadt", "st pauli": "St Pauli",
    "holstein kiel": "Holstein Kiel",
    # Serie A
    "inter milan": "Inter", "internazionale": "Inter", "inter": "Inter",
    "ac milan": "Milan", "milan": "Milan",
    "juventus": "Juventus", "juve": "Juventus",
    "ssc napoli": "Napoli", "napoli": "Napoli",
    "as roma": "Roma", "roma": "Roma",
    "ss lazio": "Lazio", "lazio": "Lazio",
    "atalanta": "Atalanta", "fiorentina": "Fiorentina",
    "bologna": "Bologna", "torino": "Torino",
    "udinese": "Udinese", "sassuolo": "Sassuolo",
    "genoa": "Genoa", "cagliari": "Cagliari", "lecce": "Lecce",
    "empoli": "Empoli", "hellas verona": "Verona", "verona": "Verona",
    "monza": "Monza", "como": "Como", "parma": "Parma", "venezia": "Venezia",
    "salernitana": "Salernitana", "frosinone": "Frosinone",
    # Ligue 1
    "paris saint-germain": "Paris SG", "paris saint germain": "Paris SG",
    "paris sg": "Paris SG", "psg": "Paris SG",
    "olympique marseille": "Marseille", "marseille": "Marseille",
    "olympique lyonnais": "Lyon", "lyon": "Lyon",
    "as monaco": "Monaco", "monaco": "Monaco",
    "lille": "Lille", "losc": "Lille",
    "ogc nice": "Nice", "nice": "Nice",
    "rc lens": "Lens", "lens": "Lens",
    "rennes": "Rennes", "strasbourg": "Strasbourg",
    "montpellier": "Montpellier", "toulouse": "Toulouse",
    "nantes": "Nantes", "reims": "Reims", "brest": "Brest",
    "auxerre": "Auxerre", "angers": "Angers", "le havre": "Le Havre",
    "saint-etienne": "St Etienne", "st etienne": "St Etienne",
    "metz": "Metz", "lorient": "Lorient", "clermont": "Clermont",
}


def _norm(texto: str) -> str:
    """Normaliza: minúsculas, sin tildes, sin espacios extra."""
    t = (texto or "").strip().lower()
    for a, b in (("á", "a"), ("é", "e"), ("í", "i"), ("ó", "o"), ("ú", "u"), ("ñ", "n")):
        t = t.replace(a, b)
    return " ".join(t.split())


@lru_cache(maxsize=1)
def _cargar() -> dict[str, dict[str, Any]]:
    """Carga todas las fortalezas (una sola vez, se cachea)."""
    ligas: dict[str, dict[str, Any]] = {}
    if not DATA_DIR.is_dir():
        return ligas
    for ruta in sorted(DATA_DIR.glob("fortalezas_*.json")):
        try:
            data = json.loads(ruta.read_text(encoding="utf-8"))
        except Exception:
            continue
        if "equipos" in data:
            clave = data.get("liga") or ruta.stem.replace("fortalezas_", "")
            ligas.setdefault(clave, data)
        else:
            for clave, liga in data.items():
                if isinstance(liga, dict) and "equipos" in liga:
                    ligas.setdefault(clave, liga)
    return ligas


def _equipo(nombre: str, liga: dict[str, Any]) -> str | None:
    """Traduce el nombre del usuario al nombre interno."""
    ataque = liga["ataque"]
    if nombre in ataque:
        return nombre
    clave = _norm(nombre)
    alias = EQUIPO_ALIAS.get(clave)
    if alias and alias in ataque:
        return alias
    # Último intento: coincidencia exacta ignorando tildes/mayúsculas
    for interno in ataque:
        if _norm(interno) == clave:
            return interno
    return None


def goles_esperados(
    liga_name: str, local: str, visita: str
) -> tuple[float, float] | None:
    """Devuelve (xG local, xG visita) o None si no hay datos.

    Es la misma fórmula validada en el backtest:
        xG_local = exp(ataque[local] + defensa[visita] + ventaja_local)
        xG_visita = exp(ataque[visita] + defensa[local])
    """
    ligas = _cargar()
    clave_liga = LIGA_ALIAS.get(_norm(liga_name))
    if not clave_liga:
        return None
    liga = ligas.get(clave_liga)
    if not liga:
        return None

    eq_local = _equipo(local, liga)
    eq_visita = _equipo(visita, liga)
    # Si CUALQUIERA de los dos equipos no está en la base, NO predecimos.
    # Devolvemos None para que la app use la forma real del equipo.
    # Así nunca inventamos xG para equipos desconocidos (Sabah FK, Viking...).
    if not eq_local or not eq_visita:
        return None

    att, dfn = liga["ataque"], liga["defensa"]
    h = float(liga["ventaja_local"])

    lam_local = math.exp(att[eq_local] + dfn[eq_visita] + h)
    lam_visita = math.exp(att[eq_visita] + dfn[eq_local])

    return round(lam_local, 3), round(lam_visita, 3)


def equipos_disponibles(liga_name: str) -> list[str]:
    """Lista de equipos con datos para una liga (útil para depurar)."""
    ligas = _cargar()
    clave = LIGA_ALIAS.get(_norm(liga_name))
    if not clave or clave not in ligas:
        return []
    return sorted(ligas[clave]["equipos"])
