from datetime import timedelta
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pandas as pd

from main import app
from app.routes.public import read_public_performance
from app.services import prediction_actuals as actuals
from app.services.prediction_history import prediction_history
from test_prediction_history import KICKOFF, completed, record, sample, weekly


def test_only_exact_inactive_game_qualifies():
    def player(**fields):
        return dict({"season": 2026, "week": 10, "team": "BUF", "gsis_id": "qb-1",
                     "status": "INA", "game_type": "REG"}, **fields)

    rows = [player(), player(season=2025, gsis_id="old"), player(game_type="POST", gsis_id="post"),
            player(gsis_id="mixed"), player(gsis_id="mixed", status="ACT"), player(gsis_id="ir", status="RES")]
    result = actuals.roster_inactivity(pd.DataFrame(rows), 2026)
    assert {key for key, inactive in result.items() if inactive} == {(10, "BUF", "qb-1")}


def test_statuses_across_sync_reports_widget_and_corrections(monkeypatch):
    def forecast(pid):
        return sample(player_id=pid, espn_scoring="nfl_full_ppr_v1", espn_predicted_points=19)

    record(monkeypatch, scope="weekly", samples=[forecast(pid) for pid in ("out", "zero", "unknown")])
    record(monkeypatch, scope="weekly", samples=[forecast("next")], week=11,
           games=completed(week=11, gameday="2026-11-15"))
    source = SimpleNamespace(schedule=completed(), weekly=weekly(player_id="zero", fantasy_points_ppr=0),
        inactivity={(10, "BUF", "out"): True, (9, "BUF", "unknown"): True, (10, "NYJ", "unknown"): True})
    monkeypatch.setattr(actuals, "utc_now", lambda: KICKOFF + timedelta(hours=4))
    actuals.sync_actuals(prediction_history, 2026, "weekly", source=source)
    assert read_public_performance(2026).pending == 4

    monkeypatch.setattr(actuals, "utc_now", lambda: KICKOFF + timedelta(days=1))
    actuals.sync_actuals(prediction_history, 2026, "weekly", automatic=True, source=source)
    public = read_public_performance(2026)
    assert (public.saved, public.compared, public.pending, public.did_not_play, public.unresolved) == (4, 1, 1, 1, 1)
    assert public.homepage["pending"] == public.homepage["did_not_play"] == public.homepage["unresolved"] == "1"
    assert public.mae == 20
    client = TestClient(app)
    report = client.get("/api/accuracy/2026").json()
    assert report["summary"] == dict(saved=4, scored=1, pending=1, did_not_play=1, unresolved=1, mae=20, bias=20)
    assert report["espn_comparison"]["pending"] == 1
    assert report["weekly_trend"][0]["pending"] == 0
    assert report["by_position"][0]["unresolved"] == 1
    for status, pid in [("pending", "next"), ("graded", "zero"), ("unresolved", "unknown"), ("did_not_play", "out")]:
        data = client.get(f"/api/accuracy/2026?result_status={status}&limit=1").json()
        assert data["summary"]["saved"] == 1
        row = data["records"][0]
        assert (row["result_status"], row["player_id"]) == (status, pid)
        if status != "graded":
            assert row["actual_points"] is None and row["range_result"] == status
    assert client.get("/api/accuracy/2026?result_status=invalid").status_code == 422

    source.inactivity = {}
    actuals.sync_actuals(prediction_history, 2026, "weekly", source=source)
    assert read_public_performance(2026).did_not_play == 1
    source.weekly = pd.concat([weekly(player_id="out"), weekly(player_id="unknown")])
    actuals.sync_actuals(prediction_history, 2026, "weekly", source=source)
    public = read_public_performance(2026)
    assert (public.compared, public.pending, public.did_not_play, public.unresolved) == (3, 1, 0, 0)


def test_league_missing_then_explicit_zero(monkeypatch):
    record(monkeypatch, samples=[sample(espn_id=7, league_points=18, league_scale=1)])
    monkeypatch.setattr(actuals, "utc_now", lambda: KICKOFF + timedelta(days=1))
    source = SimpleNamespace(schedule=completed(), inactivity={(10, "BUF", "qb-1"): True},
                             league_scores=lambda *_: {})
    actuals.sync_actuals(prediction_history, 2026, "espn:123", source=source)
    assert prediction_history.report(2026, "espn:123")["summary"]["did_not_play"] == 1
    source.league_scores = lambda *_: {7: {"points": 0, "team": "BUF"}}
    actuals.sync_actuals(prediction_history, 2026, "espn:123", source=source)
    assert prediction_history.report(2026, "espn:123")["summary"]["mae"] == 18
