import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException

from main import app
from app.routes import espn


def league_with_scores():
    request = Mock(return_value={"schedule": [{
        "matchupPeriodId": 10,
        "home": {"teamId": 1, "totalPoints": 0, "totalPointsLive": 125.2},
        "away": {"teamId": 2, "totalPoints": 0, "totalPointsLive": 141.2},
    }]})
    return SimpleNamespace(
        teams=[SimpleNamespace(team_id=1, team_name="Home"),
               SimpleNamespace(team_id=2, team_name="Away")],
        settings=SimpleNamespace(matchup_periods={"10": [10]}),
        espn_request=SimpleNamespace(league_get=request),
    )


def test_scoreboard_uses_live_totals_not_zero_summary():
    league = league_with_scores()
    result = espn.build_scoreboard_response(league, 10)
    assert result.opponents_by_team == {1: 2, 2: 1}
    assert result.scoreboard[0].home_score == 125.2
    assert result.scoreboard[0].away_score == 141.2
    assert league.espn_request.league_get.call_args.kwargs["params"]["scoringPeriodId"] == 10


def test_historical_team_uses_weekly_box_not_current_roster_or_current_injury(monkeypatch):
    league = league_with_scores()
    league.settings.name = "Test"
    league.current_week = 11
    league.teams[0].roster = [SimpleNamespace(playerId=999)]
    entry = {"lineupSlotId": 20, "playerPoolEntry": {"player": {
        "id": 123, "fullName": "Prior QB", "eligibleSlots": [0], "proTeamId": 1, "injuryStatus": "OUT",
        "stats": [{"seasonId": 2026, "statSourceId": 0, "scoringPeriodId": 10, "proTeamId": 2}]}}}
    game = league.espn_request.league_get.return_value["schedule"][0]
    game["home"]["rosterForCurrentScoringPeriod"] = {"entries": [entry]}
    service = SimpleNamespace(data=SimpleNamespace(schedule=None))
    result = espn.build_team_projection_response(league, 123, 2026, 1, 10, service)
    player, = result.players
    assert (player.espn_id, player.lineup_slot, player.team) == (123, "BE", "BUF")
    assert player.injury_status is None and player.predicted_points is None
    assert league.teams[0].roster[0].playerId == 999
    saved = dict(league_espn_id=123, player_id="old", position="QB", team="BUF", opponent_team="MIA",
                 kickoff="2026-11-15T18:00:00Z", predicted_points=13, league_points=13, projection_method="model")
    monkeypatch.setattr(espn.prediction_history, "week_records", lambda *_: {1: saved})
    assert espn.build_team_projection_response(league, 123, 2026, 1, 10, service).players[0].pregame_predicted_points == 13
    with pytest.raises(HTTPException, match="no saved lineup"):
        espn.build_team_projection_response(league, 123, 2026, 2, 10, service)


def test_lineup_version_detects_swaps_on_either_team_only_for_current_week():
    league = league_with_scores()
    league.current_week = 10
    for idx, team in enumerate(league.teams):
        team.roster = [SimpleNamespace(playerId=idx * 10 + n, lineupSlot=slot)
                       for n, slot in enumerate(("WR", "BE"))]

    def version():
        return espn.build_scoreboard_response(league, 10).scoreboard[0].lineup_version

    original = version()
    assert original
    league.teams[0].roster.reverse()
    league.espn_request.league_get.return_value["schedule"][0]["home"]["totalPointsLive"] = 131
    assert version() == original
    first, second = league.teams[1].roster
    first.lineupSlot, second.lineupSlot = second.lineupSlot, first.lineupSlot
    changed = version()
    assert changed != original
    league.teams[0].roster[0].playerId = 39
    assert version() != changed
    league.current_week = 11
    assert version() is None


def test_multiweek_matchups_use_requested_week_and_missing_is_not_zero():
    league = league_with_scores()
    league.settings.matchup_periods = {"5": [10, 11]}
    league.espn_request.league_get.return_value = {"schedule": [{
        "matchupPeriodId": 5,
        "home": {"teamId": 1, "totalPoints": 200, "pointsByScoringPeriod": {"10": 99.5}},
        "away": {"teamId": 2, "totalPoints": 220, "totalPointsLive": 221},
    }, {"matchupPeriodId": 6, "home": {"teamId": 1}, "away": {"teamId": 2}}]}
    result = espn.build_scoreboard_response(league, 10)
    assert len(result.scoreboard) == 1
    assert result.scoreboard[0].home_score == 99.5
    assert result.scoreboard[0].away_score is None
    filters = json.loads(league.espn_request.league_get.call_args.kwargs["headers"]["x-fantasy-filter"])
    assert filters["schedule"]["filterMatchupPeriodIds"]["value"] == [5]


@pytest.mark.parametrize("path", ["/api/espn/scoreboard", "/api/espn/local/scoreboard"])
def test_scoreboard_stays_available_across_refresh_without_model_inference(monkeypatch, path):
    league = league_with_scores()
    monkeypatch.setattr(espn, "get_public_league", lambda *args: league)
    config = SimpleNamespace(league_id=456, season=2026)
    monkeypatch.setattr(espn, "get_configured_private_league", lambda request: (config, league))
    history = Mock(return_value=[])
    monkeypatch.setattr(espn, "matchup_history", history)
    model = Mock(side_effect=AssertionError("Scoreboard must not run inference"))
    monkeypatch.setattr(espn, "get_espn_projection_service", model)
    client = TestClient(app)
    body = {"league_id": 123, "season": 2026, "week": 10}
    for _ in range(2):
        response = client.post(path, json=body)
        assert response.status_code == 200
        assert response.json()["opponents_by_team"] == {"1": 2, "2": 1}
        assert response.json()["scoreboard"][0]["home_score"] == 125.2
    model.assert_not_called()
    history.assert_not_called()
    response = client.post(path + "?timeline_team_id=2", json=body)
    assert response.status_code == 200
    assert response.json()["scoreboard"][0]["timeline"] == []
    history.assert_called_once_with(456 if "/local/" in path else 123, 2026, 10, 1, 2)
