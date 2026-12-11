from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from app.routes import espn
from app.services import accuracy_scheduler, live_scores, matchup_probability
from app.services.matchup_timeline import capture_timeline, history, observed_point, save_points, team_outlook
from app.services.prediction_history import prediction_history


NOW = datetime(2026, 11, 8, 20, tzinfo=timezone.utc)


def starter(player_id, slot="QB"):
    return SimpleNamespace(espn_id=player_id, position=slot, lineup_slot=slot, is_on_bye=False,
                           kickoff_at=NOW, predicted_points=23, prediction_saved=True, pregame_predicted_points=20)


def test_midgame_uses_frozen_forecast_clock_and_official_score():
    player = starter(1)
    score = {"game_state": "live", "remaining_fraction": 0.5, "live_points": None}
    def outlook(official=None):
        return team_outlook([player], {1: score}, {1: 64}, official, NOW)
    assert outlook() is None
    assert outlook(7) == (7, 17, 32, {"live"})
    score["live_points"] = 16.3
    assert outlook(21.3) == (21.3, 31.3, 32, {"live"})
    score["live_points"] = None
    player.position = "D/ST"
    assert outlook(7) is None
    score["live_points"] = -2
    assert outlook() == (-2, 9, 32, {"live"})
    del score["remaining_fraction"]
    assert outlook() is None
    score["game_state"] = "unknown"
    assert outlook() is None
    player.kickoff_at = NOW + timedelta(hours=1)
    future = outlook()
    assert observed_point(future, future) is None
    score.update(game_state="final", live_points=-2)
    final = outlook()
    assert observed_point(final, final) == (-2, -2, 0, 0, True, -2, -2)


def test_recording_is_scoped_and_idempotent_and_keeps_corrected_finals():
    key = (123, 2026, 10)
    mid = (1, 2, (12, 8, 75, 25, False, 20, 16), True)
    final = (1, 2, (14, 10, 100, 0, True, 14, 10), False)
    correction = (1, 2, (13, 10, 100, 0, True, 13, 10), False)
    for minute, sample, expected in [(0, mid, 1), (1, mid, 0), (5, mid, 1), (10, final, 1),
                                     (15, final, 0), (20, correction, 1)]:
        assert save_points(*key, NOW + timedelta(minutes=minute), [sample]) == expected
    assert [p["home_score"] for p in history(*key, 1, 2)] == [12, 12, 14, 13]
    assert history(*key, 1, 2)[0]["home_projected_final"] == 20
    assert history(456, 2026, 10, 1, 2) == history(123, 2026, 11, 1, 2) == []


def test_team_trailing_now_can_be_favored_to_finish_ahead():
    home = team_outlook([starter(1), starter(2)], {1: {"game_state": "final", "live_points": 5},
        2: {"game_state": "pregame"}}, {2: 64}, None, NOW)
    away = team_outlook([starter(3)], {3: {"game_state": "final", "live_points": 15}}, {}, None, NOW)
    home_score, away_score, home_pct, _, final, home_finish, away_finish = observed_point(home, away)
    assert (home_score, away_score, home_finish, away_finish) == (5, 15, 25, 15)
    assert home_pct > 50 and not final


def test_old_snapshots_keep_recorded_odds_without_inventing_projected_totals():
    with prediction_history.connect() as db:
        db.execute("""CREATE TABLE matchup_timeline (
            league,season,week,home,away,bucket,observed,home_score,away_score,home_pct,away_pct,final,
            PRIMARY KEY (league,season,week,home,away,bucket))""")
        db.execute("INSERT INTO matchup_timeline VALUES (1,2026,10,2,3,0,?,5,6.8,20.4,79.6,0)", (NOW.isoformat(),))
    point, = history(1, 2026, 10, 2, 3)
    assert point["home_pct"] == 20.4 and point["scoring_basis"] == "app"
    assert point["home_projected_final"] is None and point["away_projected_final"] is None


def test_worker_captures_all_matchups_with_one_starter_feed(monkeypatch):
    league = SimpleNamespace(current_week=10, espn_request=SimpleNamespace(cookies={}))
    games = [SimpleNamespace(home_team_id=i, away_team_id=i+1, home_score=None, away_score=None)
             for i in (1, 3)]
    monkeypatch.setattr(accuracy_scheduler, "load_target_league", lambda *_: (123, league))
    monkeypatch.setattr(espn, "build_scoreboard_response", lambda *_: SimpleNamespace(scoreboard=games))
    monkeypatch.setattr(espn, "build_team_projection_response", lambda league, lid, season, team, week, service:
                        SimpleNamespace(players=[starter(team), starter(team+10, "BE")]))
    monkeypatch.setattr(matchup_probability, "estimate_win_chance", lambda *_: {"starter_variances": {}})
    feed = Mock(return_value={"checked_at": NOW, "players": [
        {"espn_id": i, "game_state": "final", "live_points": i} for i in range(1, 5)]})
    monkeypatch.setattr(live_scores, "live_response", feed)
    target = {"scope": "espn:123", "season": 2026}
    service = SimpleNamespace(player_df=None)
    assert capture_timeline(service, target, 10, None) == {"saved_count": 2}
    assert {p.espn_id for p in feed.call_args.args[3]} == {1, 2, 3, 4}
    assert history(123, 2026, 10, 3, 4)[0]["away_pct"] == 100
    assert capture_timeline(service, target, 9, None) == {"saved_count": 0}
    assert feed.call_count == 1
