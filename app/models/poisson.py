"""Poisson-based football match prediction model.

Uses recent team form (up to last 10 matches), head-to-head (H2H) history,
and optional news/injury impact adjustments to estimate expected goals
and probabilities across 1X2, Double Chance, Over/Under 2.5, and BTTS markets.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


MAX_GOALS = 8
DEFAULT_LEAGUE_AVG_HOME = 1.48
DEFAULT_LEAGUE_AVG_AWAY = 1.16


@dataclass(frozen=True)
class TeamMatchStat:
    """Single historical match from a team's perspective."""

    goals_for: int
    goals_against: int
    is_home: bool = True


@dataclass(frozen=True)
class H2HMatchStat:
    """Direct head-to-head match normalized to the current fixture's teams."""

    home_team_goals: int
    away_team_goals: int


def _poisson_pmf(k: int, lam: float) -> float:
    """Probability mass function P(X = k) for Poisson(lam)."""
    return (math.exp(-lam) * (lam**k)) / math.factorial(k)


def _weighted_team_rates(
    matches: list[TeamMatchStat],
    target_is_home: bool,
    prior_for: float,
    prior_against: float,
) -> tuple[float, float]:
    """Compute shrunk weighted goals-for and goals-against per match.

    Gives modest extra weight to matches in the same venue (home/away) and
    to the most recent 5 matches, then applies Bayesian shrinkage toward
    league priors so small samples remain stable.
    """
    if not matches:
        return prior_for, prior_against

    recent = matches[:10]
    total_w = 0.0
    sum_gf = 0.0
    sum_ga = 0.0

    for idx, m in enumerate(recent):
        recency_w = 1.25 if idx < 5 else 1.0
        venue_w = 1.20 if m.is_home == target_is_home else 0.90
        w = recency_w * venue_w
        total_w += w
        sum_gf += w * m.goals_for
        sum_ga += w * m.goals_against

    # Shrinkage equivalent to 3 prior pseudo-matches
    prior_strength = 3.0
    avg_gf = (sum_gf + prior_strength * prior_for) / (total_w + prior_strength)
    avg_ga = (sum_ga + prior_strength * prior_against) / (total_w + prior_strength)
    return avg_gf, avg_ga


def estimate_expected_goals(
    home_last_10: list[TeamMatchStat],
    away_last_10: list[TeamMatchStat],
    h2h_matches: list[H2HMatchStat] | None = None,
    news_impact_home: float = 0.0,
    news_impact_away: float = 0.0,
    league_avg_home: float = DEFAULT_LEAGUE_AVG_HOME,
    league_avg_away: float = DEFAULT_LEAGUE_AVG_AWAY,
) -> tuple[float, float]:
    """Estimate expected goals (lambda_home, lambda_away) for a fixture."""
    home_gf, home_ga = _weighted_team_rates(
        home_last_10, target_is_home=True, prior_for=league_avg_home, prior_against=league_avg_away
    )
    away_gf, away_ga = _weighted_team_rates(
        away_last_10, target_is_home=False, prior_for=league_avg_away, prior_against=league_avg_home
    )

    # Relative attack & defense strength model
    league_avg_total = (league_avg_home + league_avg_away) / 2.0
    home_attack = home_gf / league_avg_total
    home_defense = home_ga / league_avg_total
    away_attack = away_gf / league_avg_total
    away_defense = away_ga / league_avg_total

    lam_home = league_avg_home * home_attack * away_defense
    lam_away = league_avg_away * away_attack * home_defense

    # Blend with direct H2H history (up to 20% weight when >= 4 matches)
    if h2h_matches:
        h2h_sample = h2h_matches[:10]
        h2h_home_avg = sum(m.home_team_goals for m in h2h_sample) / len(h2h_sample)
        h2h_away_avg = sum(m.away_team_goals for m in h2h_sample) / len(h2h_sample)
        h2h_weight = min(0.20, 0.05 * len(h2h_sample))
        lam_home = (1.0 - h2h_weight) * lam_home + h2h_weight * h2h_home_avg
        lam_away = (1.0 - h2h_weight) * lam_away + h2h_weight * h2h_away_avg

    # Apply news/injury adjustment (clamped to realistic bounds)
    lam_home = max(0.25, min(4.0, lam_home + news_impact_home))
    lam_away = max(0.25, min(4.0, lam_away + news_impact_away))

    return round(lam_home, 3), round(lam_away, 3)


def compute_match_probabilities(
    lam_home: float,
    lam_away: float,
    odds: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compute scoreline matrix, 4 core markets, and ranked betting options."""
    home_probs = [_poisson_pmf(i, lam_home) for i in range(MAX_GOALS + 1)]
    away_probs = [_poisson_pmf(j, lam_away) for j in range(MAX_GOALS + 1)]

    matrix: list[list[float]] = []
    total_mass = 0.0
    for i in range(MAX_GOALS + 1):
        row = []
        for j in range(MAX_GOALS + 1):
            p = home_probs[i] * away_probs[j]
            row.append(p)
            total_mass += p
        matrix.append(row)

    # Normalize matrix so probabilities across 0..MAX_GOALS sum to 1.0
    p_home = 0.0
    p_draw = 0.0
    p_away = 0.0
    p_over_25 = 0.0
    p_over_15 = 0.0
    p_under_35 = 0.0
    p_btts_yes = 0.0
    score_candidates: list[tuple[str, float]] = []

    for i in range(MAX_GOALS + 1):
        for j in range(MAX_GOALS + 1):
            p = matrix[i][j] / total_mass
            score_candidates.append((f"{i}-{j}", p))
            if i > j:
                p_home += p
            elif i == j:
                p_draw += p
            else:
                p_away += p

            if i + j >= 3:
                p_over_25 += p
            if i + j >= 2:
                p_over_15 += p
            if i + j <= 3:
                p_under_35 += p
            if i >= 1 and j >= 1:
                p_btts_yes += p

    p_under_25 = 1.0 - p_over_25
    p_btts_no = 1.0 - p_btts_yes
    p_1x = p_home + p_draw
    p_x2 = p_draw + p_away
    p_12 = p_home + p_away

    score_candidates.sort(key=lambda item: item[1], reverse=True)
    top_scores = [
        {"score": score, "probability": round(prob * 100, 1)}
        for score, prob in score_candidates[:3]
    ]

    markets = {
        "1x2": {
            "home_win": round(p_home * 100, 1),
            "draw": round(p_draw * 100, 1),
            "away_win": round(p_away * 100, 1),
        },
        "double_chance": {
            "1X": round(p_1x * 100, 1),
            "X2": round(p_x2 * 100, 1),
            "12": round(p_12 * 100, 1),
        },
        "totals": {
            "over_2_5": round(p_over_25 * 100, 1),
            "under_2_5": round(p_under_25 * 100, 1),
            "over_1_5": round(p_over_15 * 100, 1),
            "under_3_5": round(p_under_35 * 100, 1),
        },
        "btts": {
            "yes": round(p_btts_yes * 100, 1),
            "no": round(p_btts_no * 100, 1),
        },
    }

    recommendations = _evaluate_recommendations(
        probs={
            "home": ("1X2", "Gana Local (1)", p_home),
            "draw": ("1X2", "Empate (X)", p_draw),
            "away": ("1X2", "Gana Visita (2)", p_away),
            "1x": ("Doble Oportunidad", "Local o Empate (1X)", p_1x),
            "x2": ("Doble Oportunidad", "Empate o Visita (X2)", p_x2),
            "12": ("Doble Oportunidad", "Cualquier Ganador (12)", p_12),
            "over_2_5": ("Goles", "Más de 2.5 goles", p_over_25),
            "under_2_5": ("Goles", "Menos de 2.5 goles", p_under_25),
            "btts_yes": ("Ambos Anotan", "Ambos equipos anotan: Sí", p_btts_yes),
            "btts_no": ("Ambos Anotan", "Ambos equipos anotan: No", p_btts_no),
        },
        odds=odds or {},
    )

    return {
        "expected_goals": {"home": lam_home, "away": lam_away},
        "markets": markets,
        "top_scores": top_scores,
        "recommendations": recommendations,
    }


def _evaluate_recommendations(
    probs: dict[str, tuple[str, str, float]],
    odds: dict[str, float],
) -> list[dict[str, Any]]:
    """Return 2 complementary, non-contradictory picks: 1 Result + 1 Goals/BTTS."""
    result_keys = ("home", "draw", "away", "1x", "x2", "12")
    goals_keys = ("over_2_5", "under_2_5", "btts_yes", "btts_no")

    p_home = probs["home"][2]
    p_away = probs["away"][2]
    clear_favorite = max(p_home, p_away) >= 0.50

    def build_candidate(key: str) -> dict[str, Any] | None:
        market_group, label, prob = probs[key]
        if prob <= 0.01:
            return None
        fair_odd = round(1.0 / prob, 2)
        market_odd = odds.get(key)
        has_odd = market_odd is not None and market_odd > 1.01

        if has_odd:
            implied_prob = 1.0 / float(market_odd)
            edge = prob - implied_prob
            ev = prob * float(market_odd) - 1.0
            score = ev * 100.0 + (prob * 20.0)
        else:
            implied_prob = None
            edge = None
            ev = None
            if key == "12":
                # Avoid noisy "12" pick when no market odd proves positive value
                return None
            if key in ("1x", "x2") and clear_favorite:
                # Let clear 1X2 favorites win when there is no Double Chance odd
                score = prob * 65.0
            elif key in ("home", "away") and clear_favorite:
                score = prob * 100.0 + 15.0
            else:
                score = prob * 100.0

        return {
            "key": key,
            "market": market_group,
            "selection": label,
            "model_prob": round(prob * 100, 1),
            "fair_odd": fair_odd,
            "market_odd": round(float(market_odd), 2) if has_odd else None,
            "implied_prob": round(implied_prob * 100, 1) if implied_prob is not None else None,
            "edge_pct": round(edge * 100, 1) if edge is not None else None,
            "ev_pct": round(ev * 100, 1) if ev is not None else None,
            "confidence": _confidence_label(prob, ev),
            "_score": score,
        }

    def pick_best(keys: tuple[str, ...]) -> dict[str, Any] | None:
        items = [c for k in keys if (c := build_candidate(k)) is not None]
        if not items:
            return None
        viable = [c for c in items if c["model_prob"] >= 38.0]
        pool = viable if viable else items
        pool.sort(key=lambda item: item["_score"], reverse=True)
        winner = pool[0]
        winner.pop("_score", None)
        return winner

    picks: list[dict[str, Any]] = []
    best_result = pick_best(result_keys)
    best_goals = pick_best(goals_keys)
    if best_result:
        picks.append(best_result)
    if best_goals:
        picks.append(best_goals)
    return picks


def _confidence_label(prob: float, ev: float | None) -> str:
    """Human-readable confidence badge combining probability and value."""
    if ev is not None:
        if ev >= 0.06 and prob >= 0.55:
            return "Alta (Value+)"
        if ev >= 0.02 and prob >= 0.45:
            return "Media-Alta (Value)"
        if prob >= 0.65 and ev > -0.03:
            return "Sólida"
        if ev < 0:
            return "Sin valor"
        return "Moderada"

    if prob >= 0.68:
        return "Alta"
    if prob >= 0.54:
        return "Media-Alta"
    return "Moderada"
