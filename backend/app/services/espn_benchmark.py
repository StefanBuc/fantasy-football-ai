"""Score ESPN's week-specific projected stats under the app's grading rules."""

import math

from app.services.special_teams_data import (
    DST_POINTS_SCORES, DST_YARDS_SCORES, score_dst_events, score_kicker_week,
)

ESPN_SCORING = "nfl_full_ppr_v1"
SCORING_BY_POSITION = {
    "QB": ESPN_SCORING, "RB": ESPN_SCORING, "WR": ESPN_SCORING, "TE": ESPN_SCORING,
    "K": "app_k_v1", "DST": "app_dst_v1",
}
WEIGHTS = {
    "passingYards": 0.04, "passingTouchdowns": 4, "passingInterceptions": -2,
    "rushingYards": 0.1, "rushingTouchdowns": 6,
    "receivingYards": 0.1, "receivingTouchdowns": 6, "receivingReceptions": 1,
    "passing2PtConversions": 2, "rushing2PtConversions": 2, "receiving2PtConversions": 2,
    "lostFumbles": -2, "kickoffReturnTouchdowns": 6, "puntReturnTouchdowns": 6,
}

POINTS_BANDS = tuple(f"defensive{band}PointsAllowed" for band in (
    "0", "1To6", "7To13", "14To17", "18To21", "22To27", "28To34", "35To45", "45Plus",
))
YARDS_BANDS = tuple(f"defensive{band}YardsAllowed" for band in (
    "LessThan100", "100To199", "200To299", "300To349", "350To399",
    "400To449", "450To499", "500To549", "550Plus",
))


def projected_count(stats, key):
    value = float(stats[key])
    if not math.isfinite(value) or value < 0 or isinstance(stats[key], bool):
        raise ValueError("Invalid projected stat")
    return value


def kicker_points(stats):
    # espn-api 0.46 leaves stat 198 (50–59 makes) under its numeric string.
    mid = projected_count(stats, "198") if "198" in stats else None
    long = projected_count(stats, "madeFieldGoalsFrom60Plus") if "madeFieldGoalsFrom60Plus" in stats else None
    if "madeFieldGoalsFrom50Plus" in stats:
        total = projected_count(stats, "madeFieldGoalsFrom50Plus")
        if mid is None and long is None and total > 0:
            raise ValueError("Missing long field goal split")
        if mid is None:
            mid = max(0, total - (long or 0))
        if long is None:
            long = max(0, total - mid)
        if not math.isclose(mid + long, total, abs_tol=1e-6):
            raise ValueError("Inconsistent field goal split")
    if mid is None or long is None:
        raise ValueError("Incomplete field goal split")
    return score_kicker_week(
        projected_count(stats, "madeFieldGoalsFromUnder40"), projected_count(stats, "madeFieldGoalsFrom40To49"),
        mid, long, projected_count(stats, "missedFieldGoals"), projected_count(stats, "madeExtraPoints"),
    )


def expected_band_points(stats, keys, scores):
    # ESPN can omit zero-probability bands. The observed mass must cover a whole game.
    probabilities = [projected_count(stats, key) if key in stats else 0 for key in keys]
    if max(probabilities) > 1 or not math.isclose(sum(probabilities), 1, abs_tol=1e-5):
        raise ValueError("Incomplete projected distribution")
    return sum(probability * score for probability, score in zip(probabilities, scores, strict=True))


def defense_points(stats):
    events = score_dst_events(
        projected_count(stats, "defensiveSacks"), projected_count(stats, "defensiveInterceptions"),
        projected_count(stats, "defensiveFumbles"), projected_count(stats, "defensiveBlockedKicks"),
        projected_count(stats, "defensiveSafeties"), projected_count(stats, "defensivePlusSpecialTeamsTouchdowns"),
    )
    return (events + expected_band_points(stats, POINTS_BANDS, DST_POINTS_SCORES)
            + expected_band_points(stats, YARDS_BANDS, DST_YARDS_SCORES))


def espn_benchmark(player, week):
    # Never use appliedTotal/projected_points: those depend on league scoring.
    # Never substitute the current week, a season average, or actual stats.
    position = getattr(player, "position", "").upper().replace("D/ST", "DST")
    if position not in SCORING_BY_POSITION:
        return {}
    weeks = getattr(player, "stats", None)
    if not isinstance(weeks, dict):
        return {}
    entry = weeks.get(week, weeks.get(str(week), {}))
    stats = entry.get("projected_breakdown") if isinstance(entry, dict) else None
    if not isinstance(stats, dict):
        return {}
    points = app_points(position, stats)
    return {"espn_predicted_points": points, "espn_scoring": SCORING_BY_POSITION[position]} if points is not None else {}


def app_points(position, stats):
    try:
        if position == "K":
            points = kicker_points(stats)
        elif position == "DST":
            points = defense_points(stats)
        else:
            if not any(key in stats for key in ("passingYards", "rushingYards", "receivingYards", "receivingReceptions")):
                return None
            points = sum(weight * float(stats[key]) for key, weight in WEIGHTS.items() if key in stats)
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    return points if math.isfinite(points) else None
