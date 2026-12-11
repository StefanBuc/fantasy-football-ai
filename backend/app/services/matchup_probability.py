"""Pregame approximation; these probabilities have not been calibrated on outcomes."""

from math import isfinite, sqrt
from statistics import NormalDist
import sqlite3

import pandas as pd

from app.services.lineup_optimizer import BENCH_SLOTS
from app.services.prediction_history import prediction_history, utc_now, ensure_matchup_scoring_column
from app.services.league_scoring import LEAGUE_SCORING
from app.services.performance import logger


# Conservative standard deviations for players without enough usable history.
# These are explicit heuristic defaults, not fitted uncertainty estimates.
FALLBACK_STD = {"QB": 8.0, "RB": 9.0, "WR": 9.0, "TE": 7.0, "K": 5.0, "DST": 7.0}
METHOD_NOTE = (
    "Pregame estimate from projected starters and historical scoring variability. "
    "Uses a normal approximation with independent player scores and heuristic "
    "defaults for limited history. Not yet validated against actual matchup outcomes; "
    "excludes live ESPN scores."
)


def _variance(player, history: pd.DataFrame, season: int, week: int) -> float:
    league_variance = getattr(player, "league_variance", None)
    fallback = FALLBACK_STD.get(player.position.replace("D/ST", "DST"), 9.0) ** 2
    if league_variance is not None:
        # Stabilize a short league history just as we do for standard scoring.
        # Convert the position prior to the league's scoring units first.
        n = getattr(player, "league_sample_size", 0)
        scale = getattr(player, "league_scale", 1.0)
        return (n * league_variance + 4 * fallback * scale ** 2) / (n + 4)
    required = {"player_id", "season", "week", "fantasy_points_ppr"}
    if not player.player_id or not required.issubset(history.columns):
        return fallback
    prior = history[
        (history["player_id"].astype(str) == str(player.player_id))
        & ((history["season"] < season)
           | ((history["season"] == season) & (history["week"] < week)))
    ].sort_values(["season", "week"]).tail(16)
    points = pd.to_numeric(prior["fantasy_points_ppr"], errors="coerce").dropna()
    points = points[points.map(lambda value: isfinite(value))]
    if len(points) < 4:
        return fallback
    # Shrink short histories toward the position default, avoiding false precision.
    return max(4.0, (len(points) * float(points.var()) + 4 * fallback) / (len(points) + 4))


def estimate_win_chance(home, away, history: pd.DataFrame) -> dict:
    totals = []
    variances = []
    starter_variances = {}
    now = utc_now()
    for team in (home, away):
        starters = [player for player in team.players if player.lineup_slot not in BENCH_SLOTS]
        complete = bool(starters)
        total = variance = 0.0
        for player in starters:
            if player.is_on_bye:
                continue
            saved = getattr(player, "prediction_saved", False)
            kickoff = getattr(player, "kickoff_at", None)
            points = player.pregame_predicted_points if saved else player.predicted_points
            inactive = player.availability == "unavailable" and not (saved and points)
            player_variance = 0.0 if inactive else _variance(player, history, team.season, team.week)
            if getattr(player, "espn_id", None) is not None:
                starter_variances[player.espn_id] = player_variance
            if not saved and kickoff and kickoff <= now:
                complete = False
            elif inactive:
                continue
            elif points is None or not isfinite(points) or (not saved and player.status != "projected"):
                complete = False
            else:
                total += points
                variance += player_variance
        totals.append(total if complete else None)
        variances.append(variance)
    if None in totals:
        return {"home_win_pct": None, "away_win_pct": None, "starter_variances": starter_variances,
                "win_probability_note": "Win chance unavailable: a starting lineup or pregame projection is missing."}
    difference = totals[0] - totals[1]
    variance = sum(variances)
    if variance > 0:
        probability = NormalDist().cdf(difference / sqrt(variance))
    else:
        probability = 0.5 if difference == 0 else float(difference > 0)
    home_pct = round(probability * 100, 1)
    return {"home_win_pct": home_pct, "away_win_pct": round(100 - home_pct, 1),
            "starter_variances": starter_variances, "win_probability_note": METHOD_NOTE}


def matchup_snapshot(league_id, home, away, chance):
    """Keep the last complete matchup seen before the first starter kicks off."""
    # ESPN's team schedule gives opponents without a home/away designation.
    # Use the same stored row for scheduler captures and either display order.
    sides = sorted((home, away), key=lambda team: team.team_id)
    home_index = 0 if sides[0] is home else 1
    key = (league_id, home.season, home.week, sides[0].team_id, sides[1].team_id)
    starters = [[p for p in team.players if p.lineup_slot not in BENCH_SLOTS and not p.is_on_bye]
                for team in sides]
    kickoffs = [p.kickoff_at for side in starters for p in side]
    cutoff = min(kickoffs) if kickoffs and all(kickoffs) else None
    try:
        with prediction_history.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS matchup_pregame (
                league_id INTEGER, season INTEGER, week INTEGER, team1 INTEGER, team2 INTEGER,
                cutoff TEXT NOT NULL, observed TEXT NOT NULL, points1 REAL, points2 REAL,
                pct1 REAL, pct2 REAL, PRIMARY KEY(league_id,season,week,team1,team2))""")
            ensure_matchup_scoring_column(db, "matchup_pregame")
            db.execute("BEGIN IMMEDIATE")
            now = utc_now()
            if cutoff and now < cutoff and chance["home_win_pct"] is not None:
                totals = [sum((p.pregame_predicted_points if p.prediction_saved else
                               0 if p.availability == "unavailable" else p.predicted_points) or 0 for p in side)
                          for side in starters]
                db.execute("""INSERT INTO matchup_pregame VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(league_id,season,week,team1,team2) DO UPDATE SET
                    cutoff=excluded.cutoff,observed=excluded.observed,points1=excluded.points1,
                    points2=excluded.points2,pct1=excluded.pct1,pct2=excluded.pct2,scoring_basis=excluded.scoring_basis
                    WHERE excluded.observed < matchup_pregame.cutoff AND excluded.observed >= matchup_pregame.observed""",
                    (*key, cutoff.isoformat(), now.isoformat(), *totals,
                     *(chance["home_win_pct" if team is home else "away_win_pct"] for team in sides), LEAGUE_SCORING))
            row = db.execute("""SELECT points1,points2,pct1,pct2,scoring_basis,cutoff FROM matchup_pregame
                WHERE league_id=? AND season=? AND week=? AND team1=? AND team2=?""", key).fetchone()
            if row is None:
                return None
            away_index = 1 - home_index
            return {"home_points": row[home_index], "away_points": row[away_index],
                    "home_win_pct": row[2 + home_index], "away_win_pct": row[2 + away_index], "scoring_basis": row[4],
                    "first_kickoff": row[5]}
    except (OSError, sqlite3.Error):
        logger.warning("Pregame matchup snapshot unavailable")
        return None
