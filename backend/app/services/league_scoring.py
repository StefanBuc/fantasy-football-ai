"""Translate point-model forecasts using two scores for the same ESPN stat line."""

from hashlib import sha256
from math import isfinite
from statistics import mean, variance
from types import SimpleNamespace

import requests
from espn_api.football.constant import PLAYER_STATS_MAP

from app.integrations.espn_fantasy import YARDS_PER_GAME_IDS
from app.services.espn_benchmark import app_points
from app.services.performance import logger
from app.services.result_cache import ResultCache
from app.services.special_teams_data import score_dst_week, score_kicker_week


cards = ResultCache(ttl_seconds=900, max_entries=32, name="league_scoring")
LEAGUE_SCORING = "espn_league_v1"
RANGE_NOTE = "Estimated from model errors in app scoring and translated to league points. League coverage has not been calibrated."


def actual_app_points(position, stats):
    # Actual game stat lines are sparse. Require evidence of participation
    # before interpreting omitted events as zero.
    if position == "DST" and "defensivePointsAllowed" in stats and "defensiveYardsAllowed" in stats:
        return score_dst_week(*(stats.get(k, 0) for k in (
            "defensiveSacks", "defensiveInterceptions", "defensiveFumbles", "defensiveBlockedKicks",
            "defensiveSafeties", "defensivePlusSpecialTeamsTouchdowns")),
            stats["defensivePointsAllowed"], stats["defensiveYardsAllowed"])
    if position == "K" and any(stats.get(k) for k in ("attemptedExtraPoints", "attemptedFieldGoals")):
        long = stats.get("madeFieldGoalsFrom60Plus", 0)
        mid = stats.get("198", stats.get("madeFieldGoalsFrom50Plus", 0) - long)
        return score_kicker_week(stats.get("madeFieldGoalsFromUnder40", 0), stats.get("madeFieldGoalsFrom40To49", 0),
                                 mid, long, stats.get("missedFieldGoals", 0), stats.get("madeExtraPoints", 0))
    return app_points(position, stats)


def paired_scores(position, entry, raw=False):
    """Keep scalar scores only, so multi-week trade analysis can reuse compact cards."""
    def score(prefix, scorer):
        total, stats = entry.get(prefix + "points"), entry.get(prefix + "breakdown")
        if not isinstance(total, (int, float)) or isinstance(total, bool) or not isfinite(total) or not stats:
            return None, None
        # espn-api substitutes zero when appliedTotal is missing. Only accept a
        # parsed zero backed by applied stats, or a raw row with explicit zero.
        if total == 0 and not raw and not entry.get(prefix + "points_breakdown"):
            return None, None
        if not isinstance(stats, dict) or any(not isinstance(x, (int, float)) or not isfinite(x) for x in stats.values()):
            return None, None
        return scorer(position, stats), total

    return score("projected_", app_points), score("", actual_app_points)


def card_lines(payload, season, positions):
    result = {}
    for entry in payload.get("players", []):
        player = entry.get("playerPoolEntry", {}).get("player", entry.get("player", entry))
        pid = player.get("id")
        if pid not in positions:
            continue
        weeks = {}
        seen = set()
        for row in player.get("stats", []):
            week, source = row.get("scoringPeriodId"), row.get("statSourceId")
            if (row.get("seasonId") != season or row.get("statSplitTypeId") == 2
                    or not week or source not in (0, 1) or "appliedTotal" not in row):
                continue
            # Several ESPN IDs alias the same name. Prefer the original yardage and reception IDs.
            stats = {}
            for key in sorted(row.get("stats") or {}, key=int):
                if key in YARDS_PER_GAME_IDS:
                    continue
                stats.setdefault(PLAYER_STATS_MAP.get(int(key), key), row["stats"][key])
            prefix = "projected_" if source == 1 else ""
            period = weeks.setdefault(week, {})
            # Competing lines for the same period cannot be attributed reliably.
            period[prefix + "points"] = None if (week, source) in seen else row["appliedTotal"]
            period[prefix + "breakdown"] = stats
            seen.add((week, source))
        result[pid] = {w: paired_scores(positions[pid], entry, raw=True) for w, entry in weeks.items()}
    return result


def scoring_lines(league, sources, season):
    """Read complete cards in batches, reusing the same season data for future trade weeks."""
    positions = {pid: p.position.replace("D/ST", "DST") for pid, p in sources.items()}

    def player_lines(pid, covered=()):
        return {int(w): paired_scores(positions[pid], entry)
                for w, entry in (getattr(sources[pid], "stats", {}) or {}).items()
                if str(w).isdigit() and int(w) > 0 and int(w) not in covered and isinstance(entry, dict)}
    if not sources or not getattr(league, "league_id", None):
        return {pid: player_lines(pid) for pid in sources}
    from app.services.live_scores import LiveLeagueClient
    cookies = league.espn_request.cookies or {}
    client = LiveLeagueClient(league.league_id, season, cookies.get("espn_s2"), cookies.get("SWID"))
    identity = sha256(repr(sorted(cookies.items())).encode()).hexdigest()
    ids = sorted(sources)
    lines = {}
    for start in range(0, len(ids), 200):
        batch = tuple(ids[start:start + 200])
        try:
            data = cards.get_or_create((league.league_id, season, identity, batch),
                lambda: card_lines(client.get_player_card(list(batch), 18), season, positions))
        except (requests.RequestException, ValueError, KeyError, TypeError):
            logger.warning("Extended ESPN scoring lines unavailable")
            data = {}
        for pid in batch:
            covered = data.get(pid, {})
            lines[pid] = player_lines(pid, covered)
            # The roster view can include weeks missing from the extended card.
            # Where present, the raw period also preserves ambiguous or missing totals.
            lines[pid].update(covered)
    return lines


def scoring_fields(lines, week, current_week, points, inactive=False):
    expected = lines[week][0] if week in lines else (None, None)
    previous = [lines[w][1] for w in range(max(1, min(current_week, week) - 16), min(current_week, week))
                if w in lines and lines[w][1][0] is not None]
    scale = 1.0
    if len(previous) >= 4:
        base_var = variance(p[0] for p in previous)
        if base_var > 0:
            # Fit the scoring conversion, shrinking short or nearly flat histories toward unit slope.
            avg_base, avg_league = (mean(p[i] for p in previous) for i in (0, 1))
            covariance_sum = sum((b - avg_base) * (v - avg_league) for b, v in previous)
            scale = max(0.0, (covariance_sum + 16) / (base_var * (len(previous) - 1) + 16))
    reference = expected if expected[0] is not None else None
    if reference is None and previous:
        reference = (mean(p[0] for p in previous), mean(p[1] for p in previous))
    adjusted = (reference[1] + scale * (points - reference[0])
                if reference is not None and points is not None else None)
    return {"league_points": 0.0 if inactive else adjusted,
            "league_base_points": adjusted,
            "league_benchmark": expected[1], "standard_benchmark": expected[0],
            "league_scale": scale,
            "league_sample_size": len(previous),
            "league_variance": variance(p[1] for p in previous) if len(previous) >= 4 else None}


def roster_scoring_fields(league, sources, season, week, projections, players):
    # A newly elevated kicker can have no ESPN stats. The prior kicker's completed
    # games give paired app/league scores under exactly the same league rules.
    sources = dict(sources)
    for p in projections.values():
        if p.kicking_reference_id is not None:
            sources.setdefault(p.kicking_reference_id, SimpleNamespace(position="K", stats={}))
    lines = scoring_lines(league, sources, season)
    current = getattr(league, "current_week", week)
    values = {}
    for player in players:
        projection = projections[player.espn_id]
        inactive = player.is_on_bye or player.availability == "unavailable" or projection.kicker_role == "backup"
        fields = scoring_fields(lines.get(player.espn_id, {}), week, current, projection.predicted_points, inactive)
        if fields["league_points"] is None and projection.kicking_reference_id is not None:
            prior = {w: pair for w, pair in lines.get(projection.kicking_reference_id, {}).items() if w < min(current, week)}
            translated = scoring_fields(prior, week, current, projection.predicted_points)
            for key in ("league_points", "league_base_points", "league_scale", "league_variance", "league_sample_size"):
                fields[key] = translated[key]
        values[player.espn_id] = fields
    return values
