from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest

from app.services import prediction_actuals
from app.services.accuracy_jobs import accuracy_jobs
from app.services.league_scoring import LEAGUE_SCORING
from app.services.matchup_accuracy import matchup_accuracy
from app.services.matchup_results import sync_matchup_finals
from app.services.matchup_timeline import history, save_points
from app.services.prediction_history import prediction_history


NOW = datetime(2026, 11, 10, 15, tzinfo=timezone.utc)


@pytest.fixture
def source():
    schedule = pd.DataFrame([dict(season=2026, week=10, home_team="BUF", away_team="MIA",
                                  gameday="2026-11-08", gametime="13:00", home_score=24, away_score=21, result=3)])
    board = {
        "status": {"latestScoringPeriod": 11},
        "settings": {"scheduleSettings": {"matchupPeriods": {"5": [11, 10]}}},
        "schedule": [
            {"matchupPeriodId": 5, "winner": "UNDECIDED",
             "home": {"teamId": 7, "totalPoints": 170, "pointsByScoringPeriod": {"10": 110, "11": 60}},
             "away": {"teamId": 2, "totalPoints": 190, "pointsByScoringPeriod": {"10": 100, "11": 90}}},
            {"matchupPeriodId": 5, "home": {"teamId": 3, "pointsByScoringPeriod": {"10": 15}},
             "away": {"teamId": 4, "pointsByScoringPeriod": {"10": 5}}},
        ],
    }
    return SimpleNamespace(schedule=schedule, matchup_scores=Mock(return_value=board))


def save_live():
    save_points(123, 2026, 10, NOW - timedelta(days=2), [(7, 2, (10, 9, 75, 25, False, 120, 99), True)])


def test_sync_recovers_weekly_final_and_regrades_corrections_without_changing_live_forecast(source, monkeypatch):
    save_live()
    assert accuracy_jobs.recent_groups(NOW)[0]["scope"] == "espn:123"
    clock = [NOW]
    monkeypatch.setattr(prediction_actuals, "utc_now", lambda: clock[0])

    def sync(automatic):
        result = prediction_actuals.sync_actuals(prediction_history, 2026, "espn:123",
                                                  automatic=automatic, source=source)
        assert result == {"updated_count": 0, "checked_count": 0}
        clock[0] += timedelta(minutes=10)
        return matchup_accuracy(prediction_history, 123, 2026, 10)[1]

    assert sync(True)["favorite_wins"] == 1
    assert sync(False)["graded"] == 1
    original, final = history(123, 2026, 10, 7, 2)
    assert final["home_score"] == 110 and final["away_score"] == 100 and final["final"]
    assert final["checked_at"] == NOW.isoformat()
    assert not history(123, 2026, 10, 3, 4)
    assert not history(123, 2026, 11, 7, 2)
    scores = source.matchup_scores.return_value["schedule"][0]["away"]["pointsByScoringPeriod"]
    scores["10"] = 111
    corrected = sync(False)
    assert corrected["graded"] == 1 and corrected["favorite_wins"] == 0
    assert history(123, 2026, 10, 7, 2)[0] == original
    scores["10"] = 110
    assert sync(True)["graded"] == 0


def test_recover_pregame_only_with_reversed_team_order_and_real_zero(source):
    with prediction_history.connect() as db:
        db.execute("CREATE TABLE matchup_pregame(league_id,season,week,team1,team2,pct1,observed,cutoff,scoring_basis)")
        db.execute("""INSERT INTO matchup_pregame VALUES(123,2026,10,2,7,80,
                   '2026-11-08T15:00:00+00:00','2026-11-08T18:00:00+00:00',?)""", (LEAGUE_SCORING,))
    assert accuracy_jobs.recent_groups(NOW)[0]["scope"] == "espn:123"
    source.matchup_scores.return_value["schedule"][0]["home"]["pointsByScoringPeriod"]["10"] = 0
    assert sync_matchup_finals(prediction_history, 123, 2026, source, NOW, True) == 1
    pregame, live, *_ = matchup_accuracy(prediction_history, 123, 2026, 10)
    assert pregame["favorite_wins"] == 1 and live["graded"] == 0


def test_skip_unfinished_weeks_incomplete_scores_and_unrelated_leagues(source):
    save_live()
    def attempt():
        assert sync_matchup_finals(prediction_history, 123, 2026, source, NOW, True) == 0

    assert sync_matchup_finals(prediction_history, 456, 2026, source, NOW, False) == 0
    source.schedule.loc[0, "home_score"] = None
    attempt()
    source.schedule.loc[0, "home_score"] = 24
    source.schedule.loc[0, "gameday"] = "2026-11-10"
    attempt()
    source.matchup_scores.assert_not_called()
    source.schedule.loc[0, "gameday"] = "2026-11-08"
    board = source.matchup_scores.return_value
    board["status"]["latestScoringPeriod"] = 10
    attempt()
    board["status"]["latestScoringPeriod"] = 11
    for value in (None, float("nan"), "unknown"):
        board["schedule"][0]["home"]["pointsByScoringPeriod"]["10"] = value
        attempt()
    assert len(history(123, 2026, 10, 7, 2)) == 1
