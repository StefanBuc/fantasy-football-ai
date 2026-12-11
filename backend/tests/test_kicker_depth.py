from types import SimpleNamespace

import pandas as pd
import pytest

from app.integrations.espn_roster_projection import ESPNRosterPlayer, project_espn_roster
from app.services import league_scoring
from app.services.kicker_depth import kicker_chart, kicker_starters, weekly_kicker_requests
from app.services.projection_types import PlayerProjection, ProjectionSlateResult


def test_kicker_chart_selects_last_unambiguous_rank_before_each_kickoff():
    games = pd.DataFrame([dict(season=2025, week=13, game_type="REG", home_team="KC", away_team="LA",
                               gameday="2025-11-27", gametime="20:15")])
    def row(team, date, pid, rank):
        return dict(team=team, dt=date, gsis_id=pid, pos_grp="Special Teams", pos_abb="PK", pos_rank=rank)
    depth = pd.DataFrame([row("KC", "2025-11-23T10:00Z", "old", 1),
                          row("KC", "2025-11-27T18:00Z", "new", 1),
                          row("KC", "2025-11-27T18:00Z", "old", 2),
                          row("KC", "2025-11-28T02:00Z", "late", 1),
                          row("LA", "2025-11-10T14:00Z", "stale", 1)], index=[0, 1, 2, 0, 1])
    chart = kicker_chart(depth, games, 2025, 13)
    assert {team: p.player_id for team, p in kicker_starters(chart).items()} == {"KC": "new"}
    assert not kicker_starters(chart.assign(depth_team=1))


def test_elevated_starter_gets_team_role_and_keeps_own_identity(monkeypatch):
    roster = pd.DataFrame([dict(player_id="old", player_name="Prior K", position="K", team="KC", season=2025, week=13)])
    depth = pd.DataFrame([dict(player_id=pid, player_name=name, espn_id=eid, team="KC", position="K",
                               depth_position="K", depth_team=rank)
                          for pid, name, eid, rank in [("new", "New K", 1, 1), ("old", "Prior K", 2, 2)]])
    ids = depth[["player_id", "espn_id", "position"]]
    players = [ESPNRosterPlayer(p.espn_id, p.player_name, "K", "K", "KC") for p in depth.itertuples()]
    weekly = weekly_kicker_requests(roster, depth, {"KC"}, {"KC": "LA"}, 2025, 13)
    assert [(p.player_id, p.use_team_kicking_history) for p in weekly] == [("new", True)]

    def project(position, requests):
        assert requests == weekly
        return ProjectionSlateResult([PlayerProjection(requests[0], position, 9.6)], [])
    result = project_espn_roster(SimpleNamespace(project_requests=project), players, ids, roster, {"KC": "LA"}, 2025, 13, depth)
    new, old = result
    assert (new.player_id, new.status, new.predicted_points, new.kicking_reference_id) == ("new", "projected", 9.6, 2)
    assert (old.player_id, old.kicker_role, old.predicted_points) == ("old", "backup", 0)
    def scoring_lines(league, sources, season):
        assert set(sources) == {1, 2}  # prior kicker may be absent from this fantasy roster
        return {1: {}, 2: {12: ((None, None), (8, 10)), 13: ((50, 90), (75, 100))}}
    monkeypatch.setattr(league_scoring, "scoring_lines", scoring_lines)
    values = league_scoring.roster_scoring_fields(SimpleNamespace(current_week=13), {1: object()}, 2025, 13,
        {1: new}, [SimpleNamespace(espn_id=1, is_on_bye=False, availability="healthy")])
    assert values[1]["league_points"] == pytest.approx(11.6)
    assert values[1]["league_benchmark"] is None
