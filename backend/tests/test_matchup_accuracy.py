from datetime import datetime

from app.services.league_scoring import LEAGUE_SCORING
from app.services.matchup_accuracy import matchup_accuracy
from app.services.matchup_timeline import prepare
from app.services.prediction_history import PredictionHistory
import pytest


def test_grades_first_live_odds_once_and_only_with_a_decisive_final(tmp_path):
    history = PredictionHistory(tmp_path / "history.db")
    assert matchup_accuracy(history, 1, 2026, None)[0]["graded"] == 0
    with history.connect() as db:
        prepare(db)
        for bucket, pct, final, home, away in [(1, 80, 0, 5, 0), (2, 98, 0, 8, 0), (3, 0, 1, 9, 10)]:
            db.execute("""INSERT INTO matchup_timeline(league,season,week,home,away,bucket,observed,
                home_score,away_score,home_pct,final,scoring_basis) VALUES(1,2026,12,7,2,?,'t',?,?,?,?,?)""",
                       (bucket, home, away, pct, final, LEAGUE_SCORING))
        db.execute("CREATE TABLE matchup_pregame(league_id,season,week,team1,team2,pct1,observed,cutoff,scoring_basis)")
        db.execute("INSERT INTO matchup_pregame VALUES(1,2026,12,2,7,70,'2026-11-01','2026-11-02',?)", (LEAGUE_SCORING,))
    pregame, live, *_ = matchup_accuracy(history, 1, 2026, 12)
    assert pregame["brier"] == pytest.approx(.09)
    assert live["brier"] == pytest.approx(.64)
    assert live["graded"] == 1 and live["favorite_wins"] == 0
    assert matchup_accuracy(history, 1, 2026, 13)[0]["graded"] == 0
    with history.connect() as db:
        db.execute("UPDATE matchup_timeline SET away_score=home_score WHERE final=1")
    assert matchup_accuracy(history, 1, 2026, 12)[1]["graded"] == 0


@pytest.mark.parametrize(("sunday", "hour"), [("2026-12-06", 21), ("2026-09-20", 20)])
def test_sunday_calibration_uses_latest_known_odds_and_only_decisive_finals(tmp_path, sunday, hour):
    history = PredictionHistory(tmp_path / "history.db")
    with history.connect() as db:
        prepare(db)
        def record(pair, minute, pct, *, final=False, score=(0, 0), league=1):
            at = datetime.fromisoformat(f"{sunday}T{hour}:{minute}+00:00")
            db.execute("""INSERT INTO matchup_timeline(league,season,week,home,away,bucket,observed,
                home_score,away_score,home_pct,final,scoring_basis) VALUES(?,2026,12,?,?,?,?,?,?,?,?,?)""",
                       (league, *pair, int(at.timestamp() // 300), at.isoformat(), *score, pct, final, LEAGUE_SCORING))
        record((2, 7), "15:00", 55)
        record((7, 2), "25:00", 30)  # Team 2 is a 70% favorite.
        record((7, 2), "30:01", 95)  # Already past the checkpoint.
        record((2, 7), "55:00", 100, final=True, score=(10, 9))
        record((3, 4), "30:00", 72)
        record((3, 4), "55:00", 0, final=True, score=(4, 7))
        record((5, 6), "15:00", 50)
        record((5, 6), "55:00", 100, final=True, score=(7, 3))
        for pair, minute, finish, score in [
            ((8, 9), "14:59", "55:00", (7, 3)),  # Too old.
            ((10, 11), "20:00", "25:00", (7, 3)),  # Already final at cutoff.
            ((12, 13), "25:00", "55:00", (7, 7)),
        ]:
            record(pair, minute, 80)
            record(pair, finish, 0, final=True, score=score)
        record((14, 15), "25:00", 80)  # Still pending.
        record((2, 7), "25:00", 98, league=2)
    rows = {row["label"]: row for row in matchup_accuracy(history, 1, 2026, 12)}
    checkpoint = rows["Sunday 4:30 PM ET"]
    assert checkpoint["graded"] == 3
    assert checkpoint["favorites"] == 2
    assert checkpoint["bands"][2] == dict(lower_pct=70, count=2, wins=1, mean_forecast_pct=71)
    assert sum(b["count"] for b in checkpoint["bands"]) == 2
    assert rows["Sunday 1:30 PM ET"]["graded"] == rows["Sunday 8:30 PM ET"]["graded"] == 0
    assert all(row["graded"] == 0 for row in matchup_accuracy(history, 1, 2026, 13))
