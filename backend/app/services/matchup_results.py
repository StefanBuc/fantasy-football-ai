"""Reconcile saved league odds against ESPN's published weekly team scores."""

from collections import defaultdict
from datetime import timedelta
from math import isfinite

import pandas as pd

from app.services.league_scoring import LEAGUE_SCORING
from app.services.matchup_timeline import observed_point, save_points
from app.services.nfl_schedule import next_morning
from app.services.prediction_history import game_times


def tracked_matchups(history, league, season):
    pairs = defaultdict(set)
    with history.connect() as db:
        for table, columns, league_column in (
            ("matchup_pregame", "team1,team2", "league_id"),
            ("matchup_timeline", "home,away", "league"),
        ):
            if not any(row[1] == "scoring_basis" for row in db.execute(f"PRAGMA table_info({table})")):
                continue
            rows = db.execute(f"""SELECT DISTINCT week,{columns} FROM {table}
                WHERE {league_column}=? AND season=? AND scoring_basis=?""", (league, season, LEAGUE_SCORING))
            for week, a, b in rows:
                pairs[week].add(tuple(sorted((a, b))))
    return pairs


def week_complete(schedule, season, week, now, automatic):
    games = game_times(schedule, season, week)
    if not games:
        return False
    rows = schedule[(schedule.season == season) & (schedule.week == week)]
    if "game_type" in rows:
        rows = rows[rows.game_type == "REG"]
    # game_times skips malformed or still-undated kickoffs.
    if len(games) != 2 * len(rows):
        return False
    for _, kickoff, game in games.values():
        if now < (next_morning(kickoff) if automatic else kickoff + timedelta(hours=12)):
            return False
        if any(pd.isna(game.get(k)) for k in ("home_score", "away_score", "result")):
            return False
    return True


def weekly_score(side, week):
    # Never infer a result from a missing value or a combined playoff total.
    score = (side.get("pointsByScoringPeriod") or {}).get(str(week))
    if type(score) in (int, float) and isfinite(score):
        return score
    return None


def sync_matchup_finals(history, league, season, source, now, automatic):
    tracked = tracked_matchups(history, league, season)
    completed = {w for w in tracked if week_complete(source.schedule, season, w, now, automatic)}
    if not completed:
        return 0

    data = source.matchup_scores(league)
    if data.get("id", league) != league or data.get("seasonId", season) != season:
        raise ValueError("ESPN returned results for a different league or season.")
    periods = data["settings"]["scheduleSettings"]["matchupPeriods"]
    latest = data.get("status", {}).get("latestScoringPeriod", 0)
    points = defaultdict(list)
    for game in data["schedule"]:
        home, away = game.get("home") or {}, game.get("away") or {}
        a, b = home.get("teamId"), away.get("teamId")
        if not a or not b or a == b:
            continue
        period = str(game["matchupPeriodId"])
        for week in periods.get(period, []):
            if week not in completed or tuple(sorted((a, b))) not in tracked[week]:
                continue
            # The first leg of a multiweek matchup has no overall winner yet.
            if latest and week > latest:
                continue
            if (not latest or week == latest) and game.get("winner") not in {"HOME", "AWAY", "TIE"}:
                continue
            h, v = weekly_score(home, week), weekly_score(away, week)
            if h is None or v is None:
                continue
            point = observed_point((h, h, 0, {"final"}), (v, v, 0, {"final"}))
            points[week].append((a, b, point, False))

    # Use the real sync time. Earlier live odds and original finals stay intact.
    return sum(save_points(league, season, week, now, batch, store=history)
               for week, batch in points.items())
