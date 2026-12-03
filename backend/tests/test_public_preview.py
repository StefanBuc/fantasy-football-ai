from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.testclient import TestClient
import pandas as pd
import pytest

from main import app
from app.routes import public
from app.services import public_preview as preview
from app.services import prediction_history as history_module
from app.services.prediction_history import prediction_history
from app.services.projection_types import PlayerProjection, ProjectionSlateResult

UTC = timezone.utc
BEFORE = datetime(2026, 11, 28, 17, tzinfo=UTC)
KICKOFF = datetime(2026, 11, 29, 18, tzinfo=UTC)


@pytest.fixture
def setup(monkeypatch):
    now = [BEFORE]
    monkeypatch.setattr(preview, "utc_now", lambda: now[0])
    monkeypatch.setattr(public, "utc_now", lambda: now[0])
    monkeypatch.setattr(history_module, "utc_now", lambda: now[0])
    monkeypatch.setattr(history_module, "estimate_range", lambda points, *args, **kwargs: {
        "floor_points": points - 5, "ceiling_points": points + 7,
        "range_note": "Test range", "range_revision": "test",
    })
    monkeypatch.setenv("FANTASY_AUTH_ENABLED", "true")
    monkeypatch.setenv("FANTASY_PUBLIC_URL", "https://ffa.stefanb.me")
    public.preview_cache.clear()
    teams = ["CIN", "SF", "LA"]
    roster = pd.DataFrame([{"player_name": name, "position": position, "player_id": f"id-{index}",
        "team": teams[index], "season": 2026, "week": 12}
        for index, (name, position) in enumerate(preview.FEATURED_PLAYERS)])
    schedule = pd.DataFrame([{"season": 2026, "week": 12, "game_type": "REG", "home_team": team,
        "away_team": opponent, "gameday": "2026-11-29", "gametime": "13:00"}
        for team, opponent in zip(teams, ["BAL", "SEA", "ARI"])])
    service = SimpleNamespace(data=SimpleNamespace(
        get_projection_roster=Mock(return_value=(roster, 12)), get_week_depth_chart=Mock(return_value=None)),
        model_revision="selected-model", model_hashes={})
    service.project_requests = Mock(side_effect=lambda position, requests: ProjectionSlateResult(
        projections=[PlayerProjection(request=request, position=position, predicted_points=20 + index)
                     for index, request in enumerate(requests)], skipped=[], generated_at=now[0]))
    return SimpleNamespace(now=now, schedule=schedule, roster=roster, service=service,
        client=TestClient(app, base_url="https://ffa.stefanb.me"),
        prepare=lambda: preview.prepare_public_preview(service, 2026, 12, schedule, clock=lambda: now[0]))


def test_anonymous_read_is_fast_readonly_and_does_not_load_models_or_accounts(setup, monkeypatch):
    from app.services.projection_registry import projection_services
    load = Mock(side_effect=AssertionError("No inference on public requests"))
    monkeypatch.setattr(projection_services, "get", load)
    response = setup.client.get("/api/public/preview")
    assert response.status_code == 200
    assert response.json()["week"] is None
    assert [(p["name"], p["position"]) for p in response.json()["players"]] == list(preview.FEATURED_PLAYERS)
    assert all(p["points"] is None for p in response.json()["players"])
    assert not prediction_history.path.exists()
    load.assert_not_called()
    assert setup.client.get("/api/accuracy?scope=weekly").status_code == 401


def test_forecasts_persist_and_only_publish_fixed_nfl_wide_players(setup):
    assert setup.prepare() == {"saved_count": 3}
    with prediction_history.connect() as db:
        db.execute("""INSERT INTO predictions (scope,season,week,player_id,player_name,position,
            team,opponent_team,predicted_points,projection_method,model_version,model_revision,generated_at,recorded_at,
            kickoff,actual_points,actual_updated_at,floor_points,ceiling_points,range_note,range_revision,
            espn_predicted_points,espn_scoring,espn_recorded_at,roster_category,roster_recorded_at)
            SELECT 'espn:secret',season,week,player_id,player_name,position,
            team,opponent_team,9999,projection_method,model_version,model_revision,generated_at,recorded_at,
            kickoff,actual_points,actual_updated_at,floor_points,ceiling_points,range_note,range_revision,
            espn_predicted_points,espn_scoring,espn_recorded_at,roster_category,roster_recorded_at
            FROM predictions WHERE scope='weekly'""")
    raw_before = prediction_history.path.read_bytes()
    data = setup.client.get("/api/public/preview?player_id=secret&scope=espn:secret").json()
    assert data["week"] == 12 and data["season"] == 2026 and data["scoring"] == "Full PPR"
    assert all(p["points"] == 20 and p["floor"] == 15 and p["ceiling"] == 27 for p in data["players"])
    assert all(p["generated_at"] == BEFORE.isoformat().replace("+00:00", "Z") for p in data["players"])
    assert all(p["status"] == "available" for p in data["players"])
    assert "secret" not in str(data) and "player_id" not in str(data) and "9999" not in str(data)
    assert prediction_history.path.read_bytes() == raw_before
    public.preview_cache.clear()  # Simulate a new process: the data lives on disk.
    assert setup.client.get("/api/public/preview").json() == data
    setup.now[0] += timedelta(hours=2)
    assert preview.read_public_preview(2026).stale


def test_kickoff_freezes_original_points_ranges_and_timestamp_and_never_backfills(setup):
    setup.prepare()
    before = prediction_history.week_records(2026, 12, "weekly")
    setup.service.project_requests.reset_mock()
    setup.now[0] = KICKOFF
    setup.prepare()
    setup.service.project_requests.assert_not_called()
    assert prediction_history.week_records(2026, 12, "weekly") == before
    # A player first encountered after kickoff gets a blank, never a hindsight prediction.
    with prediction_history.connect() as db:
        db.execute("DELETE FROM predictions WHERE position='QB'")
    setup.prepare()
    setup.service.project_requests.assert_not_called()
    data = preview.read_public_preview(2026)
    assert data.players[0].points is None and data.players[0].status == "unavailable"
    assert data.players[1].generated_at == BEFORE


def test_byes_missing_roster_and_unknown_kickoff_do_not_invent_zeroes(setup):
    setup.roster.loc[0, "team"] = "DAL"  # No game on the published schedule.
    setup.roster.loc[1, "player_name"] = "Unrelated player"
    setup.schedule.loc[2, "gametime"] = None
    setup.prepare()
    data = preview.read_public_preview(2026)
    assert [p.status for p in data.players] == ["bye", "unavailable", "unavailable"]
    assert all(p.points is None for p in data.players)
    setup.service.project_requests.assert_not_called()


@pytest.mark.parametrize("code, availability", [("RES", "reserve"), ("OUT", "out"), ("INA", "inactive")])
def test_inactive_featured_players_keep_their_public_roster_status_without_inventing_a_prediction(setup, code, availability):
    setup.service.data.weekly_rosters = setup.roster.assign(status=["ACT", "ACT", code])
    setup.service.data.get_projection_roster.return_value = (setup.roster.iloc[:2], 12)
    setup.prepare()
    player = preview.read_public_preview(2026).players[2]
    assert player.availability == availability
    assert player.team == "LA" and player.opponent == "ARI"
    assert player.points is None and player.status == "unavailable"
    assert setup.service.project_requests.call_count == 2
    assert len(prediction_history.week_records(2026, 12, "weekly")) == 2


def test_becoming_inactive_updates_availability_without_overwriting_saved_pregame_history(setup):
    setup.prepare()
    original = prediction_history.week_records(2026, 12, "weekly")[("WR", "id-2")]
    setup.service.data.weekly_rosters = setup.roster.assign(status=["ACT", "ACT", "RES"])
    setup.service.data.get_projection_roster.return_value = (setup.roster.iloc[:2], 12)
    setup.prepare()
    player = preview.read_public_preview(2026).players[2]
    assert player.availability == "reserve" and player.points == original["predicted_points"]
    assert prediction_history.week_records(2026, 12, "weekly")[("WR", "id-2")] == original


def test_partial_model_failure_keeps_saved_forecasts_and_does_not_expose_exception(setup, caplog):
    setup.prepare()
    setup.now[0] += timedelta(minutes=30)
    setup.service.project_requests.side_effect = RuntimeError("private-cookie-must-not-leak")
    with pytest.raises(RuntimeError, match="Some public forecasts"):
        setup.prepare()
    assert all(p.points == 20 and p.generated_at == BEFORE for p in preview.read_public_preview(2026).players)
    assert "private-cookie" not in caplog.text


def test_existing_history_without_snapshot_stays_readonly_and_corrupt_storage_is_sanitized(setup):
    with prediction_history.connect():
        pass
    before = prediction_history.path.read_bytes()
    assert setup.client.get("/api/public/preview").json()["week"] is None
    assert prediction_history.path.read_bytes() == before
    prediction_history.path.write_bytes(b"corrupt database: secret")
    public.preview_cache.clear()
    response = setup.client.get("/api/public/preview")
    assert response.status_code == 503
    assert "secret" not in response.text
