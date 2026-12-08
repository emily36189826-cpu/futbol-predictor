"""RSS sports news reader and optional Gemini context analyzer."""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote_plus

import httpx

GEMINI_MODELS = (
    "gemini-3.1-flash-lite",
    "gemini-flash-latest",
    "gemini-3-flash-preview",
)
GEMINI_ENDPOINT_TMPL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def fetch_rss_headlines(home_team: str, away_team: str, limit: int = 5, timeout: float = 10.0) -> list[str]:
    """Fetch recent Spanish/global football news headlines via Google News RSS."""
    query = quote_plus(f'"{home_team}" "{away_team}" OR "{home_team}" lesión OR "{away_team}" lesión')
    url = f"https://news.google.com/rss/search?q={query}&hl=es-419&gl=US&ceid=US:es-419"

    try:
        with httpx.Client(follow_redirects=True) as client:
            resp = client.get(url, timeout=timeout)
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.text)
    except Exception:
        return []

    titles: list[str] = []
    for item in root.findall("./channel/item"):
        title_el = item.find("title")
        if title_el is not None and title_el.text:
            titles.append(title_el.text.strip())
        if len(titles) >= limit:
            break
    return titles


def analyze_news_with_gemini(
    api_key: str,
    home_team: str,
    away_team: str,
    headlines: list[str],
    timeout: float = 12.0,
) -> list[dict[str, Any]]:
    """Use Gemini to summarize injury/form news into structured context deltas."""
    if not headlines:
        return []

    if not api_key:
        return [{"title": h, "impact": "rss", "home_delta": 0.0, "away_delta": 0.0} for h in headlines[:3]]

    prompt = (
        f"Analiza estos titulares recientes para el partido {home_team} (Local) vs {away_team} (Visita).\n"
        f"Titulares:\n- " + "\n- ".join(headlines) + "\n\n"
        "Devuelve un JSON con:\n"
        '- "summary": resumen breve en español (máximo 18 palabras) sobre bajas o contexto relevante.\n'
        '- "impact": uno de "positivo_local", "positivo_visita", "goles_arriba", "neutro".\n'
        '- "home_delta": número entre -0.20 y 0.15 según bajas/refuerzos del local (0.0 si no hay dato claro).\n'
        '- "away_delta": número entre -0.20 y 0.15 según bajas/refuerzos de la visita (0.0 si no hay dato claro).'
    )

    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
    }

    try:
        parsed: dict[str, Any] | None = None
        with httpx.Client() as client:
            for model in GEMINI_MODELS:
                resp = client.post(
                    GEMINI_ENDPOINT_TMPL.format(model=model),
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json=body,
                    timeout=timeout,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
                    parsed = json.loads(raw_text)
                    break
        if parsed is None:
            raise RuntimeError("Todos los modelos Gemini fallaron o están ocupados.")
        home_delta = max(-0.20, min(0.15, float(parsed.get("home_delta", 0.0))))
        away_delta = max(-0.20, min(0.15, float(parsed.get("away_delta", 0.0))))
        summary = str(parsed.get("summary") or headlines[0])
        impact = str(parsed.get("impact") or "neutro")

        items = [
            {
                "title": f"[Gemini IA] {summary}",
                "impact": impact,
                "home_delta": round(home_delta, 2),
                "away_delta": round(away_delta, 2),
            }
        ]
        for h in headlines[:2]:
            items.append({"title": h, "impact": "rss", "home_delta": 0.0, "away_delta": 0.0})
        return items
    except Exception:
        return [{"title": h, "impact": "rss", "home_delta": 0.0, "away_delta": 0.0} for h in headlines[:3]]
