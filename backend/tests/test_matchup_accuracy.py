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
    pregame, live = matchup_accuracy(history, 1, 2026, 12)
    assert pregame["brier"] == pytest.approx(.09)
    assert live["brier"] == pytest.approx(.64)
    assert live["graded"] == 1 and live["favorite_wins"] == 0
    assert matchup_accuracy(history, 1, 2026, 13)[0]["graded"] == 0
    with history.connect() as db:
        db.execute("UPDATE matchup_timeline SET away_score=home_score WHERE final=1")
    assert matchup_accuracy(history, 1, 2026, 12)[1]["graded"] == 0
