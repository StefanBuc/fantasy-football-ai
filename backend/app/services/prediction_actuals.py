"""Reconcile saved forecasts with published stats, without loading inference data."""

from datetime import datetime, timedelta
from functools import cached_property
import math

import pandas as pd

from app.services.NFL_data import NFLData
from app.services.prediction_history import game_times, normalize_team, utc_now
from app.services.special_teams_data import load_special_teams_weekly
from app.services.nfl_schedule import load_schedules
from app.services.kicker_identity import kicker_name_ids, normalize_kicker_name


def next_morning(kickoff):
    kickoff = pd.Timestamp(kickoff)
    eastern_date = kickoff.tz_convert("America/New_York").date() + timedelta(days=1)
    morning = pd.Timestamp(f"{eastern_date} 08:00").tz_localize("America/New_York").tz_convert("UTC")
    return max(kickoff + timedelta(hours=12), morning).to_pydatetime()


def reconcile(history, season, scope, schedule, weekly, special, now=None, automatic=False, kicker_ids=None):
    now = now or utc_now()
    rows = history.rows(season, scope)
    games_by_week = {week: game_times(schedule, season, week) for week in {row["week"] for row in rows}}
    actuals = {}
    duplicates = set()

    def add(key, points):
        try:
            points = float(points)
        except (TypeError, ValueError):
            return
        if not math.isfinite(points):
            return
        if key in actuals:
            duplicates.add(key)
        actuals[key] = points

    if weekly is not None and not weekly.empty:
        regular = weekly[weekly.season_type == "REG"] if "season_type" in weekly else weekly
        for item in regular.to_dict("records"):
            if item.get("position") not in {"QB", "RB", "WR", "TE"}:
                continue
            add((item["position"], int(item["season"]), int(item["week"]), str(item["player_id"]),
                 normalize_team(item.get("recent_team", item.get("team")))), item.get("fantasy_points_ppr"))
    for position, frame in special.items():
        for item in frame.to_dict("records"):
            entity_id = normalize_team(item["entity_id"]) if position == "DST" else str(item["entity_id"])
            add((position, int(item["season"]), int(item["week"]), entity_id, normalize_team(item["team"])),
                item.get("fantasy_points"))

    results = []
    changed = 0
    for row in rows:
        if row.get("league_espn_id") is not None:
            continue
        game = games_by_week[row["week"]].get(row["team"])
        if not game:
            continue
        opponent, kickoff, source = game
        # Wait until the following day and require published game scores. This is
        # deliberately not live scoring: incomplete games/stat feeds stay pending.
        if opponent != row["opponent_team"] or now < kickoff + timedelta(hours=12):
            continue
        if automatic and now < next_morning(kickoff):
            continue
        if any(datetime.fromisoformat(row[key]) >= kickoff for key in ("recorded_at", "generated_at")):
            continue
        if any(pd.isna(source.get(key)) for key in ("home_score", "away_score", "result")):
            continue
        player_id = row["player_id"]
        if row["position"] == "K" and player_id.startswith("TEAM:"):
            if normalize_team(player_id) != row["team"]:
                continue
            player_id = (kicker_ids or {}).get(normalize_kicker_name(row["player_name"]))
            if not player_id:
                continue
        key = (row["position"], season, row["week"], player_id, row["team"])
        if key in duplicates or key not in actuals:
            continue  # Missing stats are not evidence of a zero-point game.
        points = actuals[key]
        changed += row["actual_points"] != points
        results.append(((scope, season, row["week"], row["position"], row["player_id"]), points))
    history.update_actuals(results)
    return {"updated_count": changed, "checked_count": len(results)}


class SeasonResults:
    """One set of published results for all histories checked in a single run."""
    def __init__(self, season):
        self.season = season

    @cached_property
    def schedule(self):
        return load_schedules([self.season])

    @cached_property
    def data(self):
        return NFLData([self.season])

    @cached_property
    def weekly(self):
        return self.data._load_weekly_player_data()

    @cached_property
    def special(self):
        return load_special_teams_weekly([self.season])

    @cached_property
    def kicker_ids(self):
        self.data.load_player_ids()
        return kicker_name_ids(self.data.ids.rename(columns={"gsis_id": "player_id", "name": "player_name"}))

    def league_scores(self, league_id, week, ids):
        from app.config.security import auth_enabled
        from app.services.account_store import accounts
        from app.services.accuracy_scheduler import current_local_config
        from app.services.live_scores import LiveLeagueClient, fetch_fantasy_scores

        config = accounts.config_for_league(league_id, self.season) if auth_enabled() else current_local_config()
        if config and (config.league_id, config.season) != (league_id, self.season):
            config = None
        client = LiveLeagueClient(league_id, self.season, config.espn_s2 if config else None,
                                  config.swid if config else None)
        return fetch_fantasy_scores(client, self.season, week, sorted(ids))


def sync_actuals(history, season, scope, automatic=False, source=None):
    rows = history.rows(season, scope)
    if not rows:
        return {"updated_count": 0, "checked_count": 0}
    source = source or SeasonResults(season)
    schedule = source.schedule
    now = utc_now()
    eligible = []
    for week in {row["week"] for row in rows}:
        games = game_times(schedule, season, week)
        eligible.extend(row for row in rows if row["week"] == week
                        and row["team"] in games
                        and now >= games[row["team"]][1] + timedelta(hours=12)
                        and (not automatic or now >= next_morning(games[row["team"]][1]))
                        and all(pd.notna(games[row["team"]][2].get(key))
                                for key in ("home_score", "away_score", "result")))
    if not eligible:
        return {"updated_count": 0, "checked_count": 0}
    standard = [row for row in eligible if row.get("league_espn_id") is None]
    custom = [row for row in eligible if row.get("league_points") is not None]
    result = {"updated_count": 0, "checked_count": 0}
    for week in sorted({r["week"] for r in custom}):
        games = game_times(schedule, season, week)
        rows = [r for r in custom if r["week"] == week and games[r["team"]][0] == r["opponent_team"]
                and max(datetime.fromisoformat(r[k]) for k in ("recorded_at", "generated_at")) < games[r["team"]][1]]
        if not rows:
            continue
        scores = source.league_scores(int(scope.split(":")[1]), week, {r["league_espn_id"] for r in rows})
        updates = []
        for row in rows:
            score = scores.get(row["league_espn_id"], {})
            points = score.get("points")
            if points is None or score.get("team") != row["team"]:
                continue
            updates.append(((scope, season, week, row["position"], row["player_id"]), points))
            result["updated_count"] += points != row["actual_points"]
        history.update_actuals(updates)
        result["checked_count"] += len(updates)
    if standard:
        positions = {row["position"] for row in standard}
        needs_kicker_ids = any(row["position"] == "K" and row["player_id"].startswith("TEAM:") for row in standard)
        app_result = reconcile(history, season, scope, schedule,
            source.weekly if positions & {"QB", "RB", "WR", "TE"} else None,
            source.special if positions & {"K", "DST"} else {}, now=now, automatic=automatic,
            kicker_ids=source.kicker_ids if needs_kicker_ids else {})
        for key, value in app_result.items():
            result[key] += value
    return result
