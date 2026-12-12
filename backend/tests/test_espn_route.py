from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import pandas as pd

from fastapi.testclient import TestClient

from main import app
from app.routes import espn as espn_route
from app.config.espn_config import ESPNLocalConfig
from espn_api.requests.espn_requests import (
    ESPNAccessDenied,
)
from app.services.projection_types import (
    PlayerProjection,
    ProjectionSlateResult,
)
from app.schemas.espn import ESPNTeamProjectionResponse


@pytest.mark.parametrize("path", ["/api/espn/projections", "/api/espn/local/projections"])
def test_refresh_rebuilds_league_cache_and_updates_timestamp(monkeypatch, path):
    league = make_private_league()
    old = FakeESPNProjectionService()
    old.generation = "old"
    fresh = FakeESPNProjectionService()
    fresh.generation = "fresh"
    current = [old]

    def reload_service(season, refresh=False):
        assert season == 2024 and refresh
        current[0] = fresh
        return fresh

    reload_mock = Mock(side_effect=reload_service)
    monkeypatch.setattr(espn_route.projection_services, "get", reload_mock)
    monkeypatch.setattr(espn_route, "get_espn_projection_service", lambda season: current[0])
    monkeypatch.setattr(espn_route, "get_public_league", lambda **kwargs: league)
    monkeypatch.setattr(espn_route, "get_configured_private_league",
                        lambda request: (SimpleNamespace(league_id=123, season=2024), league))
    espn_route.projection_cache.clear()
    client = TestClient(app)
    body = {"league_id": 123, "season": 2024, "team_id": 1, "week": 1}
    first = client.post(path, json=body)
    refreshed = client.post(path, json={**body, "refresh": True})
    cached = client.post(path, json=body)
    assert first.status_code == refreshed.status_code == cached.status_code == 200
    assert refreshed.json()["cache_hit"] is False
    assert refreshed.json()["generated_at"] != first.json()["generated_at"]
    assert cached.json()["cache_hit"] is True
    assert cached.json()["generated_at"] == refreshed.json()["generated_at"]
    reload_mock.assert_called_once_with(2024, refresh=True)

@pytest.mark.parametrize("path", ["/api/espn/matchup", "/api/espn/local/matchup"])
def test_matchup_refresh_reloads_once_for_both_teams(monkeypatch, path):
    league = make_private_league()
    league.teams.append(SimpleNamespace(team_id=2, team_name="Opponent", roster=[]))
    league.espn_request = SimpleNamespace(league_get=Mock(return_value={"schedule": [{
        "matchupPeriodId": 1, "home": {"teamId": 1, "totalPoints": 0}, "away": {"teamId": 2, "totalPoints": 0}
    }]}))
    fresh = FakeESPNProjectionService()
    fresh.generation = "refreshed_matchup"
    reload_mock = Mock(return_value=fresh)
    monkeypatch.setattr(espn_route.projection_services, "get", reload_mock)
    monkeypatch.setattr(espn_route, "get_public_league", lambda **kwargs: league)
    monkeypatch.setattr(espn_route, "get_configured_private_league",
                        lambda request: (SimpleNamespace(league_id=123, season=2024), league))
    espn_route.projection_cache.clear()
    response = TestClient(app).post(path, json={
        "league_id": 123, "season": 2024, "team_id": 1, "week": 1, "refresh": True,
    })
    assert response.status_code == 200
    body = response.json()
    assert body["home"]["generated_at"] == body["away"]["generated_at"]
    assert body["home"]["cache_hit"] is False
    assert body["away"]["cache_hit"] is True
    reload_mock.assert_called_once_with(2024, refresh=True)


def test_connect_public_league(monkeypatch):
    fake_league = SimpleNamespace(
        current_week=3,
        settings=SimpleNamespace(
            name="Test Fantasy League",
        ),
        teams=[
            SimpleNamespace(
                team_id=1,
                team_name="Toronto Touchdowns",
                team_abbrev="TOR",
                logo_url="https://example.com/logo.png",
            ),
            SimpleNamespace(
                team_id=2,
                team_name="Ottawa Offense",
                team_abbrev="OTT",
                logo_url="",
            ),
        ],
    )

    monkeypatch.setattr(
        espn_route,
        "get_league",
        lambda league_id, year: fake_league,
    )

    client = TestClient(app)

    response = client.post(
        "/api/espn/connect",
        json={
            "league_id": 123456789,
            "season": 2026,
        },
    )

    assert response.status_code == 200

    body = response.json()

    assert body["league_id"] == 123456789
    assert body["season"] == 2026
    assert body["current_week"] == 3
    assert body["league_name"] == "Test Fantasy League"
    assert body["team_count"] == 2
    assert body["teams"][0]["team_name"] == (
        "Toronto Touchdowns"
    )
    assert body["teams"][1]["logo_url"] is None

def test_connect_private_espn_league_returns_403(
    monkeypatch,
):
    def deny_access(league_id, year):
        raise ESPNAccessDenied(
            "espn_s2 and swid are required"
        )

    monkeypatch.setattr(
        espn_route,
        "get_league",
        deny_access,
    )

    client = TestClient(app)

    response = client.post(
        "/api/espn/connect",
        json={
            "league_id": 123456789,
            "season": 2026,
        },
    )

    assert response.status_code == 403
    assert response.json() == {
        "detail": (
            "This league is private or ESPN "
            "denied access."
        )
    }


def test_team_schedule_maps_nfl_weeks_including_multiweek_matchups_and_byes():
    first = SimpleNamespace(team_id=1)
    second = SimpleNamespace(team_id=2)
    first.schedule = [second, first, 2]
    league = SimpleNamespace(teams=[first, second],
                             settings=SimpleNamespace(matchup_periods={"1": [1], "2": [2], "3": [3, 4]}))
    assert espn_route.team_opponents_by_week(league, first) == {1: 2, 2: None, 3: 2, 4: 2}


class FakeNFLData:
    def get_week_roster(self, season, week):
        return pd.DataFrame(
            [
                {
                    "player_id": "nfl-1",
                    "player_name": "T.Player",
                    "position": "RB",
                    "team": "ATL",
                },
                {
                    "player_id": "nfl-2",
                    "player_name": "A.Receiver",
                    "position": "WR",
                    "team": "BUF",
                }
            ]
        )

    def get_week_opponents(self, season, week):
        return {
            "ATL": "TB",
        }

    def get_projection_roster(self, season, week):
        return self.get_week_roster(season, week), week

    def get_player_id_map(self):
        return pd.DataFrame(
            [
                {
                    "espn_id": 501,
                    "player_id": "nfl-1",
                    "position": "RB",
                },
                {
                    "espn_id": 502,
                    "player_id": "nfl-2",
                    "position": "WR",
                }
            ]
        )

    def get_week_depth_chart(self, season, week):
        return pd.DataFrame(
            columns=[
                "player_id",
                "team",
                "position",
                "depth_position",
                "depth_team",
            ]
        )


class FakeESPNProjectionService:
    def __init__(self):
        self.data = FakeNFLData()
        self.player_df = pd.DataFrame(
            [
                {
                    "player_id": "nfl-1",
                    "season": 2023,
                    "week": 1,
                    "target_share": 0.2,
                    "carries": 10.0,
                    "offense_pct": 0.8,
                }
            ]
        )

    def project_requests(self, position, requests):
        return ProjectionSlateResult(
            projections=[
                PlayerProjection(
                    request=requests[0],
                    position=position,
                    predicted_points=17.25,
                )
            ],
            skipped=[],
        )


def test_public_team_projection_endpoint(monkeypatch):
    fake_league = SimpleNamespace(
        settings=SimpleNamespace(
            name="Test Fantasy League",
        ),
        teams=[
            SimpleNamespace(
                team_id=1,
                team_name="Toronto Touchdowns",
                team_abbrev="TOR",
                logo_url="",
                roster=[
                    SimpleNamespace(
                        playerId=501,
                        name="Test Player",
                        position="RB",
                        lineupSlot="RB",
                        stats={1: {"projected_points": 10, "projected_breakdown": {"rushingYards": 100}}},
                    )
                ],
            )
        ],
    )

    monkeypatch.setattr(
        espn_route,
        "get_league",
        lambda league_id, year: fake_league,
    )
    monkeypatch.setattr(
        espn_route,
        "get_espn_projection_service",
        lambda season: FakeESPNProjectionService(),
    )

    client = TestClient(app)
    response = client.post(
        "/api/espn/projections",
        json={
            "league_id": 123456789,
            "season": 2024,
            "team_id": 1,
            "week": 1,
        },
    )

    assert response.status_code == 200

    body = response.json()

    assert body["team_id"] == 1
    assert body["roster_week"] == 1
    assert body["projected_count"] == 1
    assert body["skipped_count"] == 0
    assert body["players"][0] == {
        "injury_type": None,
        "roster_designation": None,
        "game_context": None,
        "floor_points": None,
        "ceiling_points": None,
        "range_note": "Range unavailable: no validated calibration for this projection.",
        "range_revision": None,
        "kickoff_at": None,
        "prediction_saved": False,
        "pregame_predicted_points": None,
        "espn_id": 501,
        "player_id": "nfl-1",
        "player_name": "Test Player",
        "position": "RB",
        "lineup_slot": "RB",
        "team": "ATL",
        "opponent_team": "TB",
        "base_predicted_points": 17.25,
        "predicted_points": 17.25,
        "status": "projected",
        "projection_method": "model",
        "history_games": None,
        "injury_context_used": False,
        "unavailable_teammates": 0,
        "is_on_bye": False,
        "injury_status": None,
        "availability": "healthy",
        "adjustment_reason": None,
        "reason": None,
    }


def test_team_projection_marks_player_on_bye(monkeypatch):
    fake_league = SimpleNamespace(
        settings=SimpleNamespace(name="Test League"),
        teams=[
            SimpleNamespace(
                team_id=1,
                team_name="Toronto Touchdowns",
                team_abbrev="TOR",
                logo_url="",
                roster=[
                    SimpleNamespace(
                        playerId=501,
                        name="Test Player",
                        position="RB",
                        lineupSlot="RB",
                        proTeam="ATL",
                        injuryStatus="ACTIVE",
                    )
                ],
            )
        ],
    )
    service = FakeESPNProjectionService()
    service.data.get_week_opponents = lambda season, week: {
        "BUF": "MIA",
        "MIA": "BUF",
    }

    monkeypatch.setattr(
        espn_route,
        "get_public_league",
        lambda league_id, season: fake_league,
    )
    monkeypatch.setattr(
        espn_route,
        "get_espn_projection_service",
        lambda season: service,
    )
    espn_route.projection_cache.clear()

    client = TestClient(app)
    response = client.post(
        "/api/espn/projections",
        json={
            "league_id": 123,
            "season": 2024,
            "team_id": 1,
            "week": 3,
        },
    )

    assert response.status_code == 200
    player = response.json()["players"][0]
    assert player["is_on_bye"] is True
    assert player["predicted_points"] == 0.0
    assert player["adjustment_reason"] == (
        "ATL is on bye in week 3."
    )


def make_private_league():
    return SimpleNamespace(
        settings=SimpleNamespace(
            name="Private Test League",
        ),
        teams=[
            SimpleNamespace(
                team_id=1,
                team_name="Private Team",
                team_abbrev="PRV",
                logo_url="",
                roster=[
                    SimpleNamespace(
                        playerId=501,
                        name="Test Player",
                        position="RB",
                        lineupSlot="RB",
                        stats={1: {"projected_points": 10, "projected_breakdown": {"rushingYards": 100}}},
                    )
                ],
            )
        ],
    )


def configure_private_route(monkeypatch):
    monkeypatch.setattr(
        espn_route,
        "local_espn_api_enabled",
        lambda: True,
    )
    monkeypatch.setattr(
        espn_route,
        "get_local_espn_config",
        lambda: ESPNLocalConfig(
            league_id=987654321,
            season=2024,
            swid="private-swid",
            espn_s2="private-espn-s2",
        ),
    )

    def fake_get_league(
        league_id,
        year,
        espn_s2,
        swid,
    ):
        assert league_id == 987654321
        assert year == 2024
        assert espn_s2 == "private-espn-s2"
        assert swid == "private-swid"
        return make_private_league()

    monkeypatch.setattr(
        espn_route,
        "get_league",
        fake_get_league,
    )


def test_local_private_league_connection(monkeypatch):
    configure_private_route(monkeypatch)
    client = TestClient(app)

    response = client.post(
        "/api/espn/local/connect"
    )

    assert response.status_code == 200
    assert response.json()["league_name"] == (
        "Private Test League"
    )
    assert "private-swid" not in response.text
    assert "private-espn-s2" not in response.text


def test_local_private_league_projections(monkeypatch):
    configure_private_route(monkeypatch)
    monkeypatch.setattr(
        espn_route,
        "get_espn_projection_service",
        lambda season: FakeESPNProjectionService(),
    )
    client = TestClient(app)

    response = client.post(
        "/api/espn/local/projections",
        json={
            "team_id": 1,
            "week": 1,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["league_id"] == 987654321
    assert body["projected_count"] == 1
    assert body["players"][0]["predicted_points"] == 17.25


def test_local_private_route_is_hidden_when_disabled(
    monkeypatch,
):
    monkeypatch.setattr(
        espn_route,
        "local_espn_api_enabled",
        lambda: False,
    )
    client = TestClient(app)

    response = client.post(
        "/api/espn/local/connect"
    )

    assert response.status_code == 404


def test_projection_keeps_unsupported_roster_players(
    monkeypatch,
):
    fake_league = make_private_league()
    fake_league.teams[0].roster.append(
        SimpleNamespace(
            playerId=999,
            name="Test Punter",
            position="P",
            lineupSlot="P",
        )
    )

    monkeypatch.setattr(
        espn_route,
        "get_public_league",
        lambda league_id, season: fake_league,
    )
    monkeypatch.setattr(
        espn_route,
        "get_espn_projection_service",
        lambda season: FakeESPNProjectionService(),
    )

    client = TestClient(app)
    response = client.post(
        "/api/espn/projections",
        json={
            "league_id": 123,
            "season": 2024,
            "team_id": 1,
            "week": 1,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert len(body["players"]) == 2
    punter = body["players"][1]
    assert punter["player_name"] == "Test Punter"
    assert punter["status"] == "skipped"
    assert punter["reason"] == (
        "AI projections are not supported for P yet."
    )


def test_build_matchup_response_finds_team_opponent(
    monkeypatch,
):
    league = SimpleNamespace(
        teams=[SimpleNamespace(team_id=i, team_name=f"Team {i}") for i in (1, 2, 3)],
        settings=SimpleNamespace(name="Test League", matchup_periods={"3": [4, 3], "4": [5, 6]}),
        espn_request=SimpleNamespace(league_get=Mock(return_value={"schedule": [
            {"matchupPeriodId": 4, "home": {"teamId": 3}, "away": {"teamId": 2}},
            {"matchupPeriodId": 3,
             "home": {"teamId": 1, "totalPoints": 201.5, "pointsByScoringPeriod": {"3": 100, "4": 101.5}},
             "away": {"teamId": 2, "totalPoints": 198.25, "pointsByScoringPeriod": {"3": 100, "4": 98.25}}},
        ]})),
    )

    def fake_projection_response(
        league,
        league_id,
        season,
        team_id,
        week,
        service=None,
    ):
        return ESPNTeamProjectionResponse(
            league_id=league_id,
            league_name="Test League",
            season=season,
            week=week,
            roster_week=week,
            team_id=team_id,
            team_name=f"Team {team_id}",
            generated_at=datetime.now(timezone.utc),
            cache_hit=False,
            projected_count=0,
            skipped_count=0,
            players=[],
        )

    monkeypatch.setattr(
        espn_route,
        "build_team_projection_response",
        fake_projection_response,
    )
    monkeypatch.setattr(espn_route, "get_espn_projection_service",
                        lambda season: FakeESPNProjectionService())

    result = espn_route.build_matchup_response(
        league=league,
        league_id=123,
        season=2026,
        team_id=2,
        week=4,
    )

    assert result.home.team_id == 1
    assert result.away.team_id == 2
    assert result.home_score == 101.5
    assert result.matchup_weeks == [3, 4]
    assert league.espn_request.league_get.call_count == 1
    assert result.away_score == 98.25
    assert result.opponents_by_team == {1: 2, 2: 1}
    assert len(result.scoreboard) == 1
    assert result.scoreboard[0].home_team_name == "Team 1"
    assert result.scoreboard[0].away_team_name == "Team 2"


def test_projection_cache_invalidates_when_injury_changes(
    monkeypatch,
):
    player = SimpleNamespace(
        playerId=501,
        name="Test Player",
        position="RB",
        lineupSlot="RB",
        proTeam="ATL",
        injuryStatus="ACTIVE",
        stats={1: {"projected_points": 10, "projected_breakdown": {"rushingYards": 100}}},
    )
    fake_league = SimpleNamespace(
        settings=SimpleNamespace(name="Test League"),
        teams=[
            SimpleNamespace(
                team_id=1,
                team_name="Test Team",
                roster=[player],
            )
        ],
    )
    service = FakeESPNProjectionService()
    project_calls = 0
    original_project = service.project_requests

    def count_projects(position, requests):
        nonlocal project_calls
        project_calls += 1
        return original_project(position, requests)

    service.project_requests = count_projects
    monkeypatch.setattr(
        espn_route,
        "get_public_league",
        lambda league_id, season: fake_league,
    )
    monkeypatch.setattr(
        espn_route,
        "get_espn_projection_service",
        lambda season: service,
    )
    espn_route.projection_cache.clear()

    client = TestClient(app)
    payload = {
        "league_id": 777,
        "season": 2024,
        "team_id": 1,
        "week": 1,
    }

    first = client.post("/api/espn/projections", json=payload)
    player.injuryStatus = "OUT"
    second = client.post("/api/espn/projections", json=payload)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["cache_hit"] is False
    assert second.json()["cache_hit"] is False
    assert project_calls == 2
    adjusted = second.json()["players"][0]
    assert adjusted["base_predicted_points"] == 17.25
    assert adjusted["predicted_points"] == 0.0
    assert adjusted["injury_status"] == "OUT"
    assert adjusted["availability"] == "unavailable"


def test_league_players_include_rostered_and_available(
    monkeypatch,
):
    rostered_player = SimpleNamespace(
        playerId=501,
        name="Rostered Runner",
        position="RB",
        lineupSlot="RB",
        proTeam="ATL",
        injuryStatus="ACTIVE",
        percent_owned=96.5,
        percent_started=70.0,
        avg_points=14.75,
        stats={3:{'projected_breakdown':{'rushingYards':50,'receivingReceptions':1}}},
    )
    available_player = SimpleNamespace(
        playerId=502,
        name="Available Receiver",
        position="WR",
        lineupSlot="FA",
        proTeam="BUF",
        injuryStatus="QUESTIONABLE",
        percent_owned=12.25,
        percent_started=1.5,
        avg_points=8.5,
    )
    fantasy_team = SimpleNamespace(
        team_id=1,
        team_name="Toronto Touchdowns",
        roster=[rostered_player],
    )
    fake_league = SimpleNamespace(
        teams=[fantasy_team],
        free_agents=lambda week, size: [
            rostered_player,
            available_player,
        ],
    )

    monkeypatch.setattr(
        espn_route,
        "get_public_league",
        lambda league_id, season: fake_league,
    )
    monkeypatch.setattr(
        espn_route,
        "get_espn_projection_service",
        lambda season: FakeESPNProjectionService(),
    )

    archive = Mock(wraps=espn_route.record_predictions)
    monkeypatch.setattr(espn_route, 'record_predictions', archive)

    client = TestClient(app)
    response = client.post(
        "/api/espn/players",
        json={
            "league_id": 123,
            "season": 2024,
            "week": 3,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["player_count"] == 2
    assert body["available_count"] == 1
    assert body["rostered_count"] == 1
    assert body["roster_week"] == 3
    assert archive.call_args.kwargs['samples'][0]['espn_predicted_points'] == 6
    assert archive.call_args.kwargs['samples'][0]['roster_category'] == 'starter'

    players = {
        player["espn_id"]: player
        for player in body["players"]
    }
    assert players[501]["roster_status"] == "rostered"
    assert players[501]["fantasy_team_name"] == (
        "Toronto Touchdowns"
    )
    assert players[501]["is_on_bye"] is False
    assert players[502]["roster_status"] == "available"
    assert players[502]["fantasy_team_name"] is None
    assert players[502]["availability"] == "questionable"
    assert players[502]["season_average"] == 8.5
    assert players[502]["opponent_team"] is None
    assert players[502]["predicted_points"] == 0.0
    assert players[502]["projection_status"] == "skipped"
    assert players[502]["is_on_bye"] is True
    assert players[502]["projection_reason"] == (
        "BUF is on bye in week 3."
    )


def test_background_warmup_populates_caches_used_by_pages(monkeypatch):
    from app.services.accuracy_scheduler import precompute_league

    league = make_private_league()
    league.current_week = 1
    league.free_agents = Mock(return_value=[])
    service = FakeESPNProjectionService()
    service.generation = "warmup"
    service.project_requests = Mock(wraps=service.project_requests)
    monkeypatch.setattr("app.services.accuracy_scheduler.load_target_league", lambda *_: (123, league))
    espn_route.projection_cache.clear()
    result = precompute_league(service, {"scope": "espn:123", "season": 2024}, 2, None, None)
    assert result["week"] == 1  # Follow the same default week as the app.
    assert result["team_count"] == result["player_count"] == 1
    calls = service.project_requests.call_count
    assert calls > 0
    response = espn_route.build_team_projection_response(league, 123, 2024, 1, 1, service)
    assert response.cache_hit
    espn_route.project_league_players(league, 123, 2024, 1, service)
    assert service.project_requests.call_count == calls


def test_warmup_saves_matchup_before_either_team_opens_page(monkeypatch):
    from app.services import accuracy_scheduler, matchup_probability

    league = make_private_league()
    first = league.teams[0]
    first.roster[0].proTeam = "ATL"
    second = SimpleNamespace(team_id=2, team_name="Opponent", schedule=[first], roster=[
        SimpleNamespace(playerId=502, name="A.Receiver", position="WR", lineupSlot="WR", proTeam="BUF",
                        stats={1: {"projected_points": 10, "projected_breakdown": {"receivingYards": 100}}})])
    first.schedule = [second]
    league.teams.append(second)
    league.free_agents = lambda **_: []
    league.espn_request = SimpleNamespace(league_get=Mock(return_value={"schedule": [{
        "matchupPeriodId": 1, "home": {"teamId": 2, "totalPoints": 0}, "away": {"teamId": 1, "totalPoints": 0}
    }]}))
    service = FakeESPNProjectionService()
    service.data.get_week_opponents = lambda **_: {"ATL": "BUF", "BUF": "ATL"}
    service.data.schedule = pd.DataFrame([{"season": 2024, "week": 1, "home_team": "ATL", "away_team": "BUF",
                                           "gameday": "2099-09-10", "gametime": "13:00"}])
    monkeypatch.setattr(accuracy_scheduler, "load_target_league", lambda *_: (123, league))
    espn_route.projection_cache.clear()
    accuracy_scheduler.precompute_league(service, {"scope": "espn:123", "season": 2024}, 1, service.data.schedule, None)
    # First page visit happens after kickoff, with ESPN's home/away in reverse ID order.
    monkeypatch.setattr(matchup_probability, "utc_now", lambda: datetime(2099, 9, 11, tzinfo=timezone.utc))
    response = espn_route.build_matchup_response(league, 123, 2024, 1, 1, service)
    assert response.pregame_snapshot.home_points == response.pregame_snapshot.away_points == 17.25
    assert response.pregame_snapshot.home_win_pct == 50


def test_player_pool_cache_preserves_generation_but_refreshes_ownership_and_espn_observations(monkeypatch):
    league = make_private_league()
    league.free_agents = lambda **_: []
    service = FakeESPNProjectionService()
    archive = Mock(return_value=0)
    monkeypatch.setattr(espn_route, "record_predictions", archive)
    service.project_requests = Mock(wraps=service.project_requests)
    first, _ = espn_route.project_league_players(league, 123, 2024, 1, service)
    generated = archive.call_args.kwargs["generated_at"]
    league.teams[0].team_name = "Renamed team"
    league.teams[0].roster[0].stats = {1: {"projected_points": 10, "projected_breakdown": {"rushingYards": 90}}}
    second, _ = espn_route.project_league_players(league, 123, 2024, 1, service)
    assert service.project_requests.call_count == 1
    assert first.players[0].predicted_points + 1 == second.players[0].predicted_points
    assert second.players[0].fantasy_team_name == "Renamed team"
    assert archive.call_args.kwargs["generated_at"] == generated
    assert archive.call_args.kwargs["samples"][0]["espn_predicted_points"] == 9


@pytest.mark.parametrize("change", ["injury", "generation", "week", "free_agent", "espn_signal"])
def test_player_pool_cache_invalidates_on_model_inputs(change):
    league = make_private_league()
    free_agents = []
    league.free_agents = lambda **_: free_agents
    service = FakeESPNProjectionService()
    service.project_requests = Mock(wraps=service.project_requests)
    espn_route.project_league_players(league, 123, 2024, 1, service)
    week = 1
    if change == "injury":
        league.teams[0].roster[0].injuryStatus = "QUESTIONABLE"
    elif change == "generation":
        service.generation = "new-data-or-model"
    elif change == "week":
        week = 2
    elif change == "free_agent":
        free_agents.append(SimpleNamespace(playerId=502, name="Available Receiver", position="WR",
                                          lineupSlot="FA", proTeam="BUF"))
    else:
        league.teams[0].roster[0].projected_points = 25
    espn_route.project_league_players(league, 123, 2024, week, service)
    assert service.project_requests.call_count == 2


def test_player_pool_cache_survives_restart_without_nfl_decoding(monkeypatch):
    from app.services.espn_projection_cache import ESPNProjectionCache

    league = make_private_league()
    league.free_agents = lambda **_: []
    service = FakeESPNProjectionService()
    first, _ = espn_route.project_league_players(league, 123, 2024, 1, service)
    replacement = ESPNProjectionCache(persistent=True, namespace="espn_player_pool_v1")
    monkeypatch.setattr(espn_route, "player_pool_cache", replacement)
    service.project_requests = Mock(side_effect=AssertionError("Unexpected inference"))
    service.data.get_projection_roster = Mock(side_effect=AssertionError("Unexpected NFL decoding"))
    second, _ = espn_route.project_league_players(league, 123, 2024, 1, service)
    assert second == first


def test_pool_history_distinguishes_owned_bench_from_free_agent(monkeypatch):
    from app.integrations.espn_roster_projection import ESPNRosterProjection

    league = make_private_league()
    league.teams[0].roster[0].lineupSlot = "IR"
    league.free_agents = lambda **_: [SimpleNamespace(
        playerId=502, name="Available Receiver", position="WR", lineupSlot="WR", proTeam="BUF")]
    monkeypatch.setattr(espn_route, "project_espn_roster", lambda **kwargs: [
        ESPNRosterProjection(player.espn_id, f"nfl-{player.espn_id}", player.player_name,
                            player.position, player.lineup_slot, "BUF", "MIA", 10, "projected")
        for player in kwargs["roster_players"]])
    archive = Mock(return_value=0)
    monkeypatch.setattr(espn_route, "record_predictions", archive)
    espn_route.project_league_players(league, 123, 2024, 1, FakeESPNProjectionService())
    saved = archive.call_args.kwargs["samples"]
    assert {row["player_id"]: row["roster_category"] for row in saved} == {
        "nfl-501": "bench", "nfl-502": "free_agent"}
