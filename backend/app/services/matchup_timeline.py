"""Observed matchup odds, recorded by the scheduler in the prediction history database."""

from datetime import datetime, timedelta
import logging
from math import sqrt
import sqlite3
from statistics import NormalDist

from app.services.lineup_optimizer import BENCH_SLOTS
from app.services.prediction_history import prediction_history, ensure_matchup_column, ensure_matchup_scoring_column
from app.services.league_scoring import LEAGUE_SCORING


INTERVAL = timedelta(minutes=5)
logger = logging.getLogger(__name__)


def team_outlook(starters, scores, variances, official_points, checked_at):
    """Use the same remaining-points and variance rules as the live matchup card."""
    if not starters:
        return None
    earned = remaining_points = variance = 0.0
    missing_actual = False
    states = set()
    for player in starters:
        live = scores.get(player.espn_id, {})
        state = live.get("game_state")
        if player.is_on_bye or state == "bye":
            continue
        if state in {None, "unknown"}:
            kickoff = live.get("kickoff_at") or player.kickoff_at
            if isinstance(kickoff, str):
                kickoff = datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
            if kickoff and kickoff.tzinfo and kickoff > checked_at:
                state = "pregame"
        if state not in {"pregame", "live", "final"}:
            return None
        states.add(state)
        actual = live.get("live_points")
        if state != "pregame":
            if actual is None:
                missing_actual = True
            else:
                earned += actual
        if state == "final":
            continue
        remaining = 1 if state == "pregame" else live.get("remaining_fraction")
        if remaining is None:
            return None
        if remaining == 0:
            continue
        prediction = live.get("pregame_predicted_points") if live.get("prediction_saved") else None
        if prediction is None and player.prediction_saved:
            prediction = player.pregame_predicted_points
        if prediction is None and state == "pregame":
            prediction = player.predicted_points
        if (prediction is None and state == "live" and actual in (None, 0)
                and getattr(player, "roster_designation", None) == "Practice squad"):
            prediction = 0
        player_variance = variances.get(player.espn_id)
        if prediction is None or player_variance is None:
            return None
        if state == "live" and player.position in {"DST", "D/ST"}:
            if actual is None:
                return None
            prediction -= actual
        remaining_points += prediction * remaining
        variance += player_variance * remaining
    if official_points is not None and states.intersection({"live", "final"}):
        earned = official_points
    elif missing_actual:
        return None
    return earned, earned + remaining_points, variance, states


def observed_point(home, away):
    if home is None or away is None:
        return None
    home_score, home_finish, home_var, home_states = home
    away_score, away_finish, away_var, away_states = away
    states = home_states | away_states
    if not states.intersection({"live", "final"}):
        return None
    final = states == {"final"}
    margin = home_finish - away_finish
    if final:
        tied = abs(margin) < 1e-8
        home_pct = 0 if tied or margin < 0 else 100
        away_pct = 0 if tied else 100 - home_pct
    else:
        variance = home_var + away_var
        prob = NormalDist().cdf(margin / sqrt(variance)) if variance else (
            0.5 if margin == 0 else float(margin > 0))
        home_pct = max(0.1, min(99.9, round(100 * prob, 1)))
        away_pct = round(100 - home_pct, 1)
    return (home_score, away_score, home_pct, away_pct, final, home_finish, away_finish)


def prepare(db):
    db.execute("""CREATE TABLE IF NOT EXISTS matchup_timeline (
        league INTEGER, season INTEGER, week INTEGER, home INTEGER, away INTEGER,
        bucket INTEGER, observed TEXT NOT NULL, home_score REAL, away_score REAL,
        home_pct REAL, away_pct REAL, final INTEGER,
        PRIMARY KEY(league, season, week, home, away, bucket))""")
    ensure_matchup_scoring_column(db, "matchup_timeline")
    for column in ("home_projected_final", "away_projected_final"):
        ensure_matchup_column(db, "matchup_timeline", column, "REAL")


def save_points(league_id, season, week, checked_at, points, *, store=prediction_history):
    bucket = int(checked_at.timestamp() // INTERVAL.total_seconds())
    saved = 0
    with store.connect() as db:
        prepare(db)
        db.execute("BEGIN IMMEDIATE")
        for home, away, point, playing in points:
            key = (league_id, season, week, home, away)
            if not playing:
                previous = db.execute("""SELECT home_score,away_score,home_pct,away_pct,final,
                    home_projected_final,away_projected_final
                    FROM matchup_timeline WHERE league=? AND season=? AND week=? AND home=? AND away=?
                    AND scoring_basis=? ORDER BY bucket DESC LIMIT 1""", (*key, LEAGUE_SCORING)).fetchone()
                if previous and tuple(previous) == point:
                    continue
            saved += db.execute("""INSERT OR IGNORE INTO matchup_timeline
                (league,season,week,home,away,bucket,observed,home_score,away_score,home_pct,away_pct,
                 final,home_projected_final,away_projected_final,scoring_basis) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                                (*key, bucket, checked_at.isoformat(), *point, LEAGUE_SCORING)).rowcount
    return saved


def history(league_id, season, week, home, away):
    try:
        with prediction_history.connect() as db:
            prepare(db)
            rows = db.execute("""SELECT observed AS checked_at,home_score,away_score,home_pct,away_pct,final,scoring_basis,
                home_projected_final,away_projected_final
                FROM matchup_timeline WHERE league=? AND season=? AND week=? AND home=? AND away=?
                ORDER BY bucket""", (league_id, season, week, home, away))
            return [dict(row) for row in rows]
    except (OSError, sqlite3.Error):
        logger.warning("Matchup timeline history unavailable")
        return None


def capture_timeline(service, target, week, config):
    from app.routes.espn import build_scoreboard_response, build_team_projection_response
    from app.services.accuracy_scheduler import load_target_league
    from app.services.live_scores import LiveLeagueClient, live_response
    from app.services.matchup_probability import estimate_win_chance

    season = target["season"]
    league_id, league = load_target_league(target, config)
    if league.current_week != week:
        return {"saved_count": 0}
    games = build_scoreboard_response(league, week).scoreboard
    teams = {}
    starters = {}
    for team_id in {side for game in games for side in (game.home_team_id, game.away_team_id)}:
        team = build_team_projection_response(league, league_id, season, team_id, week, service)
        teams[team_id] = team
        starters[team_id] = [p for p in team.players if p.lineup_slot not in BENCH_SLOTS]
    batch = [player for lineup in starters.values() for player in lineup]
    if not batch:
        return {"saved_count": 0}
    cookies = league.espn_request.cookies or {}
    client = LiveLeagueClient(league_id, season, cookies.get("espn_s2"), cookies.get("SWID"))
    credentials = (cookies["espn_s2"], cookies["SWID"]) if client.cookies else None
    feed = live_response(client, season, week, batch, target["scope"], credentials=credentials)
    scores = {player["espn_id"]: player for player in feed["players"]}
    points = []
    for game in games:
        home, away = game.home_team_id, game.away_team_id
        variances = estimate_win_chance(teams[home], teams[away], service.player_df)["starter_variances"]
        home_outlook = team_outlook(starters[home], scores, variances, game.home_score, feed["checked_at"])
        away_outlook = team_outlook(starters[away], scores, variances, game.away_score, feed["checked_at"])
        point = observed_point(home_outlook, away_outlook)
        if point is not None:
            playing = "live" in home_outlook[3] or "live" in away_outlook[3]
            points.append((home, away, point, playing))
    return {"saved_count": save_points(league_id, season, week, feed["checked_at"], points)}
