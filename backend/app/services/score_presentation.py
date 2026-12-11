"""Enrich projections without changing the cached model results."""

from datetime import datetime
import sqlite3

from app.services.prediction_history import prediction_history, game_times, normalize_team, utc_now, frozen_player
from app.services.projection_ranges import estimate_range
from app.services.performance import logger
from app.services.league_scoring import RANGE_NOTE
from app.services.game_conditions import scheduled_conditions
from app.services.injury_reports import injury_types


def _practice_squad(service, season, week, players):
    candidates = {p["player_id"] for p in players if p.get("player_id")
                  and p.get("predicted_points") is None and not p.get("is_on_bye")}
    if not candidates:
        return set()
    roster = getattr(getattr(service, "data", None), "weekly_rosters", None)
    if roster is None or not {"season", "week", "player_id", "team", "status"}.issubset(roster.columns):
        return set()
    rows = roster[(roster.season == season) & (roster.week == week) & roster.player_id.isin(candidates)]
    # Conflicting entries can occur around a roster move. Only use an unambiguous designation.
    confirmed = rows[~rows.player_id.duplicated(keep=False) & (rows.status == "DEV")]
    return {(row.player_id, normalize_team(row.team)) for row in confirmed.itertuples()}


def prediction_display(service, season, week, scope, players, schedule=None, current_week=None):
    if not players:
        return []
    schedule = schedule if schedule is not None else getattr(getattr(service, "data", None), "schedule", None)
    games = game_times(schedule, season, week)
    contexts = {team: scheduled_conditions(game[2]) for team, game in games.items()}
    practice_squad = _practice_squad(service, season, week, players)
    try:
        saved = prediction_history.week_records(season, week, scope)
    except (OSError, sqlite3.Error):
        logger.warning("Saved pregame predictions unavailable for display")
        saved = {}
    injuries = injury_types(season) if week == current_week and any(p.get("availability") == "questionable" for p in players) else {}
    results = []
    for player in players:
        item = dict(player)
        if item.get("availability") == "questionable":
            item["injury_type"] = injuries.get(item.get("espn_id"))
        position = item["position"].replace("D/ST", "DST")
        frozen = frozen_player(saved, position, item.get("player_id"), item.get("team"), item.get("espn_id"))
        league_scored = "league_points" in item
        if league_scored and frozen and frozen.get("league_points") is None:
            frozen = None
        team = normalize_team(item.get("team"))
        if (league_scored and item.get("predicted_points") is None and not item.get("is_on_bye")
                and item.get("roster_designation") != "Starting kicker"
                and (item.get("player_id"), team) in practice_squad and item.get("league_benchmark") in (None, 0)):
            item.update(roster_designation="Practice squad", availability="unavailable", league_points=0.0,
                        adjustment_reason="Projected for zero points while listed on the NFL practice squad.")
        game = games.get(team)
        if game and not item.get("is_on_bye"):
            item["game_context"] = contexts[team]
        kickoff = frozen["kickoff"] if frozen else game[1].isoformat() if game else None
        item.update(estimate_range(item.get("predicted_points"), position,
                                  item.get("projection_method"), getattr(service, "model_hashes", {})))
        if league_scored:
            base, converted = item.get("predicted_points"), item["league_points"]
            for field in ("floor_points", "ceiling_points"):
                bound = item.get(field)
                item[field] = converted + (bound - base) * item["league_scale"] if bound is not None and converted is not None else None
            if item["floor_points"] is not None:
                item["range_note"] = RANGE_NOTE
            item["predicted_points"] = converted
            item["base_predicted_points"] = item["league_base_points"]
            if converted is None and base is not None:
                for field in ("status", "projection_status"):
                    if field in item:
                        item[field] = "skipped"
                item["projection_reason"] = item["reason"] = "ESPN scoring inputs are unavailable for this player."
        if item.get("is_on_bye") or item.get("availability") == "unavailable":
            item.update(floor_points=None, ceiling_points=None,
                        range_note="Range unavailable for a bye or confirmed unavailable player.")
        if frozen and kickoff and datetime.fromisoformat(kickoff) <= utc_now():
            item.update({name: frozen.get(name) for name in ("floor_points", "ceiling_points", "range_note", "range_revision")})
        item.update(kickoff_at=kickoff, prediction_saved=frozen is not None,
                    pregame_predicted_points=frozen["predicted_points"] if frozen else None)
        results.append(item)
    return results
